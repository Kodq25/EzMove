const config = window.EZMOVE_FIREBASE_CONFIG;
const pathParts = location.pathname.split('/').filter(Boolean);
const requestedSessionId = decodeURIComponent((pathParts.length > 1 ? pathParts.at(-1) : '') || new URLSearchParams(location.search).get('session') || '');
let sessionId = '';
const pinForm = document.querySelector('#pin-form');
const pinError = document.querySelector('#pin-error');
const joinCard = document.querySelector('#join-card');
const mapScreen = document.querySelector('#map-screen');
const summary = document.querySelector('#summary');
const connection = document.querySelector('#connection');
let map, watchId, refreshTimer, destination, destinationMarker, selfMarker, accuracyRing, routeLine;
let lastRouteOrigin, lastSent = 0, participantId, authState;
const otherMarkers = new Map();
let routeSummary = '', currentAccuracy = null, connectedCount = 0;

function firebaseReady() {
  return config && config.apiKey && !config.apiKey.startsWith('REPLACE_') && config.projectId &&
    config.appId && config.databaseURL && !config.databaseURL.includes('REPLACE_');
}
function setMessage(text) { connection.textContent = text; }
function endpoint(base, params = {}) {
  const url = new URL(base);
  for (const [key, value] of Object.entries(params)) url.searchParams.set(key, value);
  return url;
}
async function authRequest(url, body, form = false) {
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': form ? 'application/x-www-form-urlencoded' : 'application/json' },
    body: form ? new URLSearchParams(body) : JSON.stringify(body),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error?.message || 'Firebase sign-in failed.');
  return result;
}
async function authenticate() {
  const saved = sessionStorage.getItem('ezmove-follow-auth');
  if (saved) {
    try {
      const old = JSON.parse(saved);
      if (old.refreshToken && Date.now() < old.expiresAt - 60000) return old;
      if (old.refreshToken) {
        const refreshed = await authRequest(endpoint('https://securetoken.googleapis.com/v1/token', { key: config.apiKey }), {
          grant_type: 'refresh_token', refresh_token: old.refreshToken,
        }, true);
        const next = { uid: refreshed.user_id, idToken: refreshed.id_token,
          refreshToken: refreshed.refresh_token, expiresAt: Date.now() + Number(refreshed.expires_in) * 1000 };
        sessionStorage.setItem('ezmove-follow-auth', JSON.stringify(next));
        return next;
      }
    } catch (_) { sessionStorage.removeItem('ezmove-follow-auth'); }
  }
  const created = await authRequest(endpoint('https://identitytoolkit.googleapis.com/v1/accounts:signUp', { key: config.apiKey }), { returnSecureToken: true });
  const state = { uid: created.localId, idToken: created.idToken, refreshToken: created.refreshToken,
    expiresAt: Date.now() + Number(created.expiresIn) * 1000 };
  sessionStorage.setItem('ezmove-follow-auth', JSON.stringify(state));
  return state;
}
async function callFunction(name, data) {
  authState = await authenticate();
  const url = `https://${config.functionsRegion || 'us-central1'}-${config.projectId}.cloudfunctions.net/${name}`;
  const response = await fetch(url, { method: 'POST', headers: {
    Authorization: `Bearer ${authState.idToken}`, 'Content-Type': 'application/json',
  }, body: JSON.stringify({ data }) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const code = body.error?.status;
    if (code === 'PERMISSION_DENIED') throw new Error('Invalid code.');
    if (code === 'NOT_FOUND') throw new Error('That code is invalid or has expired. Check it and try again.');
    if (code === 'RESOURCE_EXHAUSTED') throw new Error(body.error?.message || 'Too many attempts. Ask the host to create a new link.');
    throw new Error(body.error?.message || 'Unable to join right now. Please try again.');
  }
  return body.result ?? body.data;
}
function databaseUrl(path) {
  const base = config.databaseURL.replace(/\/$/, '');
  return endpoint(`${base}/${path}.json`, { auth: authState.idToken });
}
async function databaseRequest(method, path, value) {
  authState = await authenticate();
  const response = await fetch(databaseUrl(path), {
    method, headers: { 'Content-Type': 'application/json' },
    ...(value === undefined ? {} : { body: JSON.stringify(value) }),
  });
  const result = await response.json().catch(() => null);
  if (!response.ok) throw new Error(response.status === 401 || response.status === 403 ? 'Session ended or access was revoked.' : 'Firebase connection interrupted.');
  return result;
}
function markerIcon(kind) { return L.divIcon({ className: '', html: `<div class="marker ${kind}"></div>`, iconSize: [18, 18], iconAnchor: [9, 9] }); }

pinForm.addEventListener('submit', async event => {
  event.preventDefault(); pinError.textContent = '';
  const pin = document.querySelector('#pin').value;
  if (!/^[0-9]{4}$/.test(pin) || (requestedSessionId && !/^[a-f0-9]{36}$/.test(requestedSessionId))) {
    pinError.textContent = 'Enter the 4-digit sharing code.'; return;
  }
  if (!firebaseReady()) {
    pinError.textContent = 'The Firebase web app is not configured yet. Ask the site owner to add its Firebase web config.'; return;
  }
  pinError.textContent = 'Connecting to EzMove…';
  try {
    authState = await authenticate();
    const state = await callFunction('verifyFollowLink', {
      ...(requestedSessionId ? { session_id: requestedSessionId } : {}), pin,
    });
    sessionId = state.session_id;
    destination = state.destination;
    participantId = authState.uid;
    joinCard.hidden = true; mapScreen.hidden = false;
    startMap();
  } catch (error) { pinError.textContent = error.message; }
});

function startMap() {
  map = L.map('map').setView([destination.latitude, destination.longitude], 14);
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '© OpenStreetMap contributors' }).addTo(map);
  destinationMarker = L.marker([destination.latitude, destination.longitude]).addTo(map)
    .bindTooltip('Shared destination', { permanent: true, direction: 'top', className: 'destination-label' });
  refreshState();
  refreshTimer = setInterval(refreshState, 2500);
  if ('geolocation' in navigator) {
    watchId = navigator.geolocation.watchPosition(onPosition,
      error => setMessage(error.code === 1 ? 'Location permission is needed to show your position and route.' : 'Waiting for an accurate GPS fix…'),
      { enableHighAccuracy: true, maximumAge: 3000, timeout: 15000 });
  } else setMessage('This browser does not support location sharing.');
}
async function refreshState() {
  try {
    const [meta, nextDestination, participants] = await Promise.all([
      databaseRequest('GET', `followV1/links/${sessionId}/meta`),
      databaseRequest('GET', `followV1/links/${sessionId}/destination`),
      databaseRequest('GET', `followV1/links/${sessionId}/participants`),
    ]);
    const state = { meta, destination: nextDestination, participants };
    if (!meta || meta.expires <= Date.now()) { setMessage('This sharing session has ended.'); return; }
    updateLocations(state);
  } catch (error) { setMessage(error.message); }
}
function updateLocations(state) {
  if (state.destination && (state.destination.latitude !== destination.latitude || state.destination.longitude !== destination.longitude)) {
    destination = state.destination;
    if (destinationMarker) destinationMarker.setLatLng([destination.latitude, destination.longitude]);
    if (selfMarker) requestRoute(selfMarker.getLatLng().lat, selfMarker.getLatLng().lng);
  }
  const visible = new Set();
  for (const [id, person] of Object.entries(state.participants || {})) {
    if (id === participantId || person.latitude == null || person.longitude == null || Date.now() - person.updated > 30000) continue;
    visible.add(id);
    const point = [person.latitude, person.longitude];
    if (!otherMarkers.has(id)) otherMarkers.set(id, L.marker(point, { icon: markerIcon('other') }).addTo(map));
    otherMarkers.get(id).setLatLng(point).bindTooltip(person.role === 'host' ? 'Host' : 'Follower');
  }
  for (const [id, marker] of otherMarkers) if (!visible.has(id)) { map.removeLayer(marker); otherMarkers.delete(id); }
  connectedCount = visible.size;
  renderSummary();
  setMessage('Live updates connected through Firebase.');
}
function renderSummary() {
  const others = `${connectedCount} other participant${connectedCount === 1 ? '' : 's'}`;
  const accuracy = currentAccuracy == null ? '' : ` · ${Math.round(currentAccuracy)} m GPS accuracy`;
  summary.textContent = `${routeSummary || 'Route details appear when your GPS is ready.'}${accuracy} · ${others}`;
}
async function onPosition(position) {
  const { latitude, longitude, accuracy } = position.coords;
  const here = [latitude, longitude], firstFix = !selfMarker;
  if (firstFix) selfMarker = L.marker(here, { icon: markerIcon('self') }).addTo(map).bindTooltip('Your location');
  selfMarker.setLatLng(here);
  if (firstFix) map.fitBounds([here, [destination.latitude, destination.longitude]], { padding: [36, 36], maxZoom: 15 });
  if (!accuracyRing) accuracyRing = L.circle(here, { radius: accuracy, color: '#1478e8', fillOpacity: .1, weight: 1 }).addTo(map);
  accuracyRing.setLatLng(here).setRadius(accuracy);
  currentAccuracy = accuracy;
  setMessage(accuracy <= 50 ? `Your GPS accuracy is about ${Math.round(accuracy)} m.` : `GPS accuracy is ${Math.round(accuracy)} m; waiting for a better fix.`);
  if (accuracy <= 50) {
    const now = Date.now();
    if (now - lastSent >= 5000) {
      lastSent = now;
      databaseRequest('PUT', `followV1/links/${sessionId}/participants/${participantId}`, {
        role: 'follower', latitude, longitude, accuracy, updated: { '.sv': 'timestamp' },
      }).catch(error => setMessage(error.message));
    }
    if (!lastRouteOrigin || map.distance(here, lastRouteOrigin) >= 20) { lastRouteOrigin = here; requestRoute(latitude, longitude); }
  }
}
async function requestRoute(lat, lon) {
  const url = `https://router.project-osrm.org/route/v1/driving/${lon},${lat};${destination.longitude},${destination.latitude}?overview=full&geometries=geojson`;
  try {
    const response = await fetch(url), data = await response.json();
    if (!response.ok || data.code !== 'Ok' || !data.routes?.length) return;
    const route = data.routes[0];
    if (routeLine) map.removeLayer(routeLine);
    routeLine = L.geoJSON(route.geometry, { style: { color: '#126a91', weight: 5, opacity: .82 } }).addTo(map);
    routeSummary = `${(route.distance / 1000).toFixed(1)} km to destination · about ${Math.max(1, Math.round(route.duration / 60))} min`;
    renderSummary();
  } catch (_) { /* Routing can recover on the next GPS update. */ }
}
document.querySelector('#stop').addEventListener('click', async () => {
  if (refreshTimer) clearInterval(refreshTimer);
  if (watchId !== undefined) navigator.geolocation.clearWatch(watchId);
  try { if (participantId) await databaseRequest('DELETE', `followV1/links/${sessionId}/participants/${participantId}`); } catch (_) {}
  if (map) map.remove();
  mapScreen.hidden = true; joinCard.hidden = false;
  pinForm.reset(); setMessage('');
});
