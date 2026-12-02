const crypto = require('crypto');

const COOKIE = 'ezmove_admin_session';
const SESSION_MS = 4 * 60 * 60 * 1000;
const attempts = new Map();

function json(res, status, body) {
  res.statusCode = status;
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.setHeader('Cache-Control', 'no-store, private');
  res.setHeader('X-Content-Type-Options', 'nosniff');
  res.end(JSON.stringify(body));
}

function safeEqual(left, right) {
  if (typeof left !== 'string' || typeof right !== 'string') return false;
  const a = Buffer.from(left);
  const b = Buffer.from(right);
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}

function signature(value, secret) {
  return crypto.createHmac('sha256', secret).update(value).digest('base64url');
}

function cookieValue(req) {
  const header = req.headers.cookie || '';
  const item = header.split(';').map(part => part.trim()).find(part => part.startsWith(`${COOKIE}=`));
  return item ? decodeURIComponent(item.slice(COOKIE.length + 1)) : '';
}

function validSession(req, secret) {
  const value = cookieValue(req);
  const [payload, supplied, extra] = value.split('.');
  if (!payload || !supplied || extra) return false;
  if (!safeEqual(supplied, signature(payload, secret))) return false;
  try {
    const session = JSON.parse(Buffer.from(payload, 'base64url').toString('utf8'));
    return Number.isFinite(session.exp) && session.exp > Date.now();
  } catch (_) { return false; }
}

function sameOrigin(req) {
  const origin = req.headers.origin;
  if (!origin) return false;
  try {
    const parsed = new URL(origin);
    const host = req.headers['x-forwarded-host'] || req.headers.host;
    return parsed.host === host && (parsed.protocol === 'https:' || host.startsWith('localhost:'));
  } catch (_) { return false; }
}

function secureCookie(req) {
  const host = req.headers['x-forwarded-host'] || req.headers.host || '';
  return !host.startsWith('localhost:') && !host.startsWith('127.0.0.1:');
}

function rateLimited(req) {
  const now = Date.now();
  for (const [ip, record] of attempts) if (now - record.start > 15 * 60 * 1000) attempts.delete(ip);
  const ip = req.headers['x-forwarded-for']?.split(',')[0]?.trim() || 'unknown';
  const record = attempts.get(ip);
  if (!record || now - record.start > 15 * 60 * 1000) {
    attempts.set(ip, { start: now, count: 1 });
    return false;
  }
  record.count += 1;
  return record.count > 8;
}

module.exports = async function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store, private');
  res.setHeader('X-Content-Type-Options', 'nosniff');
  if (req.method !== 'POST') return json(res, 405, { detail: 'Method not allowed' });
  if (!sameOrigin(req)) return json(res, 403, { detail: 'Request origin rejected' });

  const pin = process.env.ADMIN_PORTAL_PIN;
  const sessionSecret = process.env.ADMIN_PORTAL_SESSION_SECRET;
  const adminKey = process.env.EZMOVE_ADMIN_API_KEY;
  const apiBase = (process.env.EZMOVE_API_BASE_URL || '').replace(/\/$/, '');
  if (!pin || !sessionSecret || sessionSecret.length < 32 || !adminKey || !apiBase) {
    return json(res, 503, { detail: 'Admin portal is not configured in Vercel' });
  }

  const body = req.body && typeof req.body === 'object' ? req.body : {};
  if (body.action === 'login') {
    if (rateLimited(req)) return json(res, 429, { detail: 'Too many PIN attempts. Try again later.' });
    if (!safeEqual(body.pin, pin)) return json(res, 401, { detail: 'Incorrect admin PIN' });
    const payload = Buffer.from(JSON.stringify({ exp: Date.now() + SESSION_MS })).toString('base64url');
    const token = `${payload}.${signature(payload, sessionSecret)}`;
    const secure = secureCookie(req) ? ' Secure;' : '';
    res.setHeader('Set-Cookie', `${COOKIE}=${encodeURIComponent(token)}; Path=/; HttpOnly;${secure} SameSite=Strict; Max-Age=${Math.floor(SESSION_MS / 1000)}`);
    return json(res, 200, { ok: true });
  }
  if (body.action === 'logout') {
    const secure = secureCookie(req) ? ' Secure;' : '';
    res.setHeader('Set-Cookie', `${COOKIE}=; Path=/; HttpOnly;${secure} SameSite=Strict; Max-Age=0`);
    return json(res, 200, { ok: true });
  }
  if (!validSession(req, sessionSecret)) return json(res, 401, { detail: 'Admin session expired. Enter the PIN again.' });

  let path;
  let method;
  let payload;
  if (body.action === 'list') {
    path = '/v1/admin/customers'; method = 'GET';
  } else if (body.action === 'create') {
    path = '/v1/admin/customers'; method = 'POST'; payload = body.customer;
  } else if (body.action === 'update' && typeof body.customer_id === 'string' && /^[0-9a-f-]{36}$/i.test(body.customer_id)) {
    path = `/v1/admin/customers/${body.customer_id}`; method = 'PUT'; payload = body.customer;
  } else {
    return json(res, 400, { detail: 'Unknown admin action' });
  }

  try {
    const upstream = await fetch(`${apiBase}${path}`, {
      method,
      headers: { 'X-Admin-API-Key': adminKey, ...(payload ? { 'Content-Type': 'application/json' } : {}) },
      body: payload ? JSON.stringify(payload) : undefined,
      cache: 'no-store'
    });
    const result = await upstream.json().catch(() => ({ detail: 'API returned an invalid response' }));
    return json(res, upstream.status, result);
  } catch (_) {
    return json(res, 502, { detail: 'Could not reach the EzMove API' });
  }
};
