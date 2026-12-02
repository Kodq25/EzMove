const crypto = require('node:crypto');
const { initializeApp } = require('firebase-admin/app');
const { getDatabase } = require('firebase-admin/database');
const { onCall, HttpsError } = require('firebase-functions/v2/https');
const { defineString } = require('firebase-functions/params');

initializeApp({ databaseURL: 'https://ezmove-b6da2-default-rtdb.firebaseio.com' });
const database = getDatabase();
const linkOrigin = defineString('FOLLOW_LINK_ORIGIN', {
  default: 'https://ezmovegh.vercel.app',
  description: 'Public origin of the Vercel site that serves /join/<sessionId>',
});
const REGION = 'us-central1';
const MAX_MINUTES = 120;
const MAX_ATTEMPTS = 10;

function requireAuth(request) {
  if (!request.auth?.uid) throw new HttpsError('unauthenticated', 'Sign in is required.');
  return request.auth.uid;
}

function cleanOrigin() {
  let origin;
  try { origin = new URL(linkOrigin.value()); }
  catch (_) { throw new HttpsError('failed-precondition', 'FOLLOW_LINK_ORIGIN must be a valid HTTPS origin.'); }
  if (origin.protocol !== 'https:' || origin.pathname !== '/' || origin.search || origin.hash)
    throw new HttpsError('failed-precondition', 'FOLLOW_LINK_ORIGIN must be an HTTPS origin without a path.');
  return origin.origin;
}

function validCoordinates(value) {
  return value && Number.isFinite(value.latitude) && value.latitude >= -90 && value.latitude <= 90 &&
    Number.isFinite(value.longitude) && value.longitude >= -180 && value.longitude <= 180;
}

exports.createFollowLink = onCall({ region: REGION, maxInstances: 20 }, async (request) => {
  const uid = requireAuth(request);
  const origin = cleanOrigin();
  const { consent, minutes = 30, destination } = request.data || {};
  if (consent !== true || !Number.isInteger(minutes) || minutes < 5 || minutes > MAX_MINUTES || !validCoordinates(destination))
    throw new HttpsError('invalid-argument', 'Consent, a valid destination, and a duration from 5 to 120 minutes are required.');

  const rateRef = database.ref(`followV1/linkCreateLimits/${uid}`);
  const rate = await rateRef.transaction((old) => {
    const now = Date.now();
    const current = old && old.windowStart > now - 3600000 ? old : { windowStart: now, count: 0 };
    return { windowStart: current.windowStart, count: current.count + 1 };
  });
  if (!rate.committed || rate.snapshot.val().count > 10)
    throw new HttpsError('resource-exhausted', 'Too many links created. Try again later.');

  const sid = crypto.randomBytes(18).toString('hex');
  const pin = String(crypto.randomInt(1000, 10000));
  const salt = crypto.randomBytes(16).toString('hex');
  const hash = crypto.scryptSync(pin, salt, 32).toString('hex');
  const created = Date.now();
  const expires = created + minutes * 60000;
  await database.ref(`followV1/links/${sid}`).set({
    hostUid: uid,
    pinSalt: salt,
    pinHash: hash,
    destination: { latitude: destination.latitude, longitude: destination.longitude },
    meta: { created, expires },
    members: { [uid]: true },
    participants: { [uid]: { role: 'host' } },
    attempts: 0,
  });
  const link = `${origin}/join/${sid}`;
  return { session_id: sid, pin, link, expires_at: expires / 1000, destination };
});

exports.verifyFollowLink = onCall({ region: REGION, maxInstances: 40 }, async (request) => {
  const uid = requireAuth(request);
  const sid = String(request.data?.session_id || '');
  const pin = String(request.data?.pin || '');
  if (!/^[a-f0-9]{36}$/.test(sid) || !/^\d{4}$/.test(pin))
    throw new HttpsError('invalid-argument', 'Check the link and enter a 4-digit PIN.');
  const ref = database.ref(`followV1/links/${sid}`);
  const snapshot = await ref.get();
  const link = snapshot.val();
  if (!link || !link.meta || link.meta.expires <= Date.now())
    throw new HttpsError('not-found', 'This sharing session has ended.');
  if (uid === link.hostUid) throw new HttpsError('failed-precondition', 'The host cannot join their own link.');

  const attemptsRef = ref.child('attempts');
  const attempts = await attemptsRef.transaction((value) => (Number(value) || 0) + 1);
  if (!attempts.committed || attempts.snapshot.val() > MAX_ATTEMPTS)
    throw new HttpsError('resource-exhausted', 'Too many PIN attempts. Ask the host to create a new link.');
  const actual = crypto.scryptSync(pin, link.pinSalt, 32);
  const expected = Buffer.from(link.pinHash, 'hex');
  if (expected.length !== actual.length || !crypto.timingSafeEqual(actual, expected))
    throw new HttpsError('permission-denied', 'Invalid PIN.');

  const member = await ref.transaction((current) => {
    if (!current || !current.meta || current.meta.expires <= Date.now() || current.pinHash !== link.pinHash) return;
    if (uid === current.hostUid) return;
    const members = current.members || {};
    if (members[uid]) return current;
    if (Object.keys(members).length >= 21) return;
    return { ...current, members: { ...members, [uid]: true } };
  });
  if (!member.committed) throw new HttpsError('resource-exhausted', 'This session is full.');
  return { session_id: sid, destination: link.destination, expires_at: link.meta.expires / 1000 };
});

exports.deleteFollowLink = onCall({ region: REGION, maxInstances: 20 }, async (request) => {
  const uid = requireAuth(request);
  const sid = String(request.data?.session_id || '');
  if (!/^[a-f0-9]{36}$/.test(sid)) throw new HttpsError('invalid-argument', 'Invalid session.');
  const ref = database.ref(`followV1/links/${sid}`);
  const snapshot = await ref.get();
  if (!snapshot.exists()) return { status: 'ended' };
  if (snapshot.child('hostUid').val() !== uid)
    throw new HttpsError('permission-denied', 'Only the host can stop this link.');
  await ref.remove();
  return { status: 'ended' };
});
