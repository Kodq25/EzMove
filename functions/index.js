const crypto = require('node:crypto');
const { initializeApp } = require('firebase-admin/app');
const { getDatabase } = require('firebase-admin/database');
const { onCall, HttpsError } = require('firebase-functions/v2/https');
const { defineString } = require('firebase-functions/params');

initializeApp({ databaseURL: 'https://ezmove-b6da2-default-rtdb.firebaseio.com' });
const database = getDatabase();
const linkOrigin = defineString('FOLLOW_LINK_ORIGIN', {
  default: 'https://ezmovegh.vercel.app',
  description: 'Public origin of the Vercel site that serves /join',
});
const REGION = 'us-central1';
const MAX_MINUTES = 120;
const PIN_ATTEMPTS_PER_WINDOW = 5;
const PIN_ATTEMPT_WINDOW_MS = 10 * 60 * 1000;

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

async function rateLimit(path, limit, windowMs, message) {
  const result = await database.ref(path).transaction((old) => {
    const now = Date.now();
    const current = old && old.windowStart > now - windowMs ? old : { windowStart: now, count: 0 };
    return { windowStart: current.windowStart, count: current.count + 1 };
  });
  if (!result.committed || result.snapshot.val().count > limit)
    throw new HttpsError('resource-exhausted', message);
}

exports.createFollowLink = onCall({ region: REGION, maxInstances: 20 }, async (request) => {
  const uid = requireAuth(request);
  const origin = cleanOrigin();
  const { consent, minutes = 30, destination } = request.data || {};
  if (consent !== true || !Number.isInteger(minutes) || minutes < 5 || minutes > MAX_MINUTES || !validCoordinates(destination))
    throw new HttpsError('invalid-argument', 'Consent, a valid destination, and a duration from 5 to 120 minutes are required.');

  await rateLimit(`followV1/linkCreateLimits/${uid}`, 10, 3600000,
    'Too many links created. Try again later.');

  const sid = crypto.randomBytes(18).toString('hex');
  let pin;
  for (let attempt = 0; attempt < 100; attempt += 1) {
    const candidate = String(crypto.randomInt(0, 10000)).padStart(4, '0');
    const pinRef = database.ref(`followV1/linkPins/${candidate}`);
    const allocation = await pinRef.transaction((current) => {
      if (current && current.expires > Date.now()) return;
      return { sessionId: sid, expires: Date.now() + minutes * 60000 };
    });
    if (allocation.committed && allocation.snapshot.val()?.sessionId === sid) {
      pin = candidate;
      break;
    }
  }
  if (!pin) throw new HttpsError('resource-exhausted', 'Could not reserve a sharing code. Try again.');
  const salt = crypto.randomBytes(16).toString('hex');
  const hash = crypto.scryptSync(pin, salt, 32).toString('hex');
  const created = Date.now();
  const expires = created + minutes * 60000;
  try {
    await database.ref(`followV1/links/${sid}`).set({
      hostUid: uid,
      pinCode: pin,
      pinSalt: salt,
      pinHash: hash,
      destination: { latitude: destination.latitude, longitude: destination.longitude },
      meta: { created, expires },
      members: { [uid]: true },
      participants: { [uid]: { role: 'host' } },
    });
  } catch (error) {
    await database.ref(`followV1/linkPins/${pin}`).transaction((current) =>
      current?.sessionId === sid ? null : current);
    throw error;
  }
  const link = `${origin}/join`;
  return { session_id: sid, pin, link, expires_at: expires / 1000, destination };
});

exports.verifyFollowLink = onCall({ region: REGION, maxInstances: 40 }, async (request) => {
  const uid = requireAuth(request);
  const pin = String(request.data?.pin || '');
  const requestedSid = String(request.data?.session_id || '');
  if (!/^\d{4}$/.test(pin) || (requestedSid && !/^[a-f0-9]{36}$/.test(requestedSid)))
    throw new HttpsError('invalid-argument', 'Enter the 4-digit sharing code.');
  const ip = request.rawRequest?.ip || uid;
  const ipKey = crypto.createHash('sha256').update(ip).digest('hex');
  await rateLimit(`followV1/pinAttemptLimits/ip_${ipKey}`, PIN_ATTEMPTS_PER_WINDOW,
    PIN_ATTEMPT_WINDOW_MS, 'Too many code attempts. Wait 10 minutes before trying again.');
  await rateLimit(`followV1/pinAttemptLimits/user_${uid}`, PIN_ATTEMPTS_PER_WINDOW,
    PIN_ATTEMPT_WINDOW_MS, 'Too many code attempts. Wait 10 minutes before trying again.');
  let sid = requestedSid;
  if (!sid) {
    const entry = (await database.ref(`followV1/linkPins/${pin}`).get()).val();
    if (!entry || entry.expires <= Date.now())
      throw new HttpsError('not-found', 'Invalid or expired sharing code.');
    sid = entry.sessionId;
  }
  const ref = database.ref(`followV1/links/${sid}`);
  const snapshot = await ref.get();
  const link = snapshot.val();
  if (!link || !link.meta || link.meta.expires <= Date.now())
    throw new HttpsError('not-found', 'This sharing session has ended.');
  if (uid === link.hostUid) throw new HttpsError('failed-precondition', 'The host cannot join their own link.');
  if (link.pinCode && link.pinCode !== pin) throw new HttpsError('permission-denied', 'Invalid code.');

  const actual = crypto.scryptSync(pin, link.pinSalt, 32);
  const expected = Buffer.from(link.pinHash, 'hex');
  if (expected.length !== actual.length || !crypto.timingSafeEqual(actual, expected))
    throw new HttpsError('permission-denied', 'Invalid code.');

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
  const pin = snapshot.child('pinCode').val();
  await ref.remove();
  if (pin) await database.ref(`followV1/linkPins/${pin}`).transaction((current) =>
    current?.sessionId === sid ? null : current);
  return { status: 'ended' };
});
