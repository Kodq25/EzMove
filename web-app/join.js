import { validJourney, validRoute } from './follow-routes.mjs';
const config = window.EZMOVE_FIREBASE_CONFIG;
const FOLLOW_ORIGINS = new Set(['https://ezmove-web.vercel.app','https://ezmovegh.vercel.app']);
const initialKey = location.hash.slice(1);
if (initialKey) history.replaceState(null, '', location.pathname);
let sessionId = '';
let sharingMode='meet_up', lastRoutedTarget=null;
const pinForm = document.querySelector('#link-form');
const pinError = document.querySelector('#link-error');
const joinCard = document.querySelector('#join-card');
const mapScreen = document.querySelector('#map-screen');
const summary = document.querySelector('#summary');
const connection = document.querySelector('#connection');
let map, watchId, refreshTimer, destination, destinationMarker, selfMarker, accuracyRing, routeLine;
let lastRouteOrigin, lastSent = 0, participantId, authState;
const otherMarkers = new Map();
let hostRouteLine, hostRevision, currentFix, hostSummary = '';
let pendingViewerJourney=null;
let routeGeneration = 0, routeAbort, routePending = false, lastRouteAttempt = 0, joined = false, refreshBusy = false, viewGeneration = 0;
let locationMessage='Allow location access to calculate your route.', currentFixTime=0;
const VIEWER_ACCURACY_LIMIT=1000;
function usableViewerFix(){return currentFix && Date.now()-currentFixTime<=30000 && currentAccuracy<=VIEWER_ACCURACY_LIMIT;}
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
let authenticationJob=null;
function saveAuth(state) {
  authState=state;
  try { sessionStorage.setItem('ezmove-follow-auth',JSON.stringify(state)); } catch (_) {}
  return state;
}
async function authenticate() {
  if(authenticationJob) return authenticationJob;
  authenticationJob=(async()=>{
    let old=authState;
    if(!old) { try { old=JSON.parse(sessionStorage.getItem('ezmove-follow-auth')||'null'); } catch (_) {} }
    if(old?.refreshToken) {
      if(Date.now()<old.expiresAt-60000) return saveAuth(old);
      // A failed refresh must not silently create a different anonymous user.
      const refreshed=await authRequest(endpoint('https://securetoken.googleapis.com/v1/token',{key:config.apiKey}),
        {grant_type:'refresh_token',refresh_token:old.refreshToken},true);
      if(refreshed.user_id!==old.uid) throw new Error('Sign-in identity changed. Reopen your private link.');
      return saveAuth({uid:refreshed.user_id,idToken:refreshed.id_token,refreshToken:refreshed.refresh_token,
        expiresAt:Date.now()+Number(refreshed.expires_in)*1000});
    }
    const created=await authRequest(endpoint('https://identitytoolkit.googleapis.com/v1/accounts:signUp',{key:config.apiKey}),{returnSecureToken:true});
    return saveAuth({uid:created.localId,idToken:created.idToken,refreshToken:created.refreshToken,
      expiresAt:Date.now()+Number(created.expiresIn)*1000});
  })();
  try { return await authenticationJob; } finally { authenticationJob=null; }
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
  if (!response.ok) {
    const error=new Error('Firebase connection interrupted. Retrying...');
    error.status=response.status;throw error;
  }
  return result;
}
function markerIcon(kind) { return L.divIcon({ className: '', html: `<div class="marker ${kind}"></div>`, iconSize: [18, 18], iconAnchor: [9, 9] }); }

function extractPrivateKey(value) {
  const text = String(value || '').trim();
  const candidates = text.match(/https:\/\/[^\s<>"']+/g) || [];
  if (candidates.length !== 1) return '';
  const candidate = candidates[0].replace(/[),.!?]+$/, '');
  try {
    const url = new URL(candidate);
    if (!FOLLOW_ORIGINS.has(url.origin) || url.pathname !== '/join' || url.search) return '';
    const key = url.hash.slice(1);
    return /^[A-Za-z0-9_-]{22}$/.test(key) ? key : '';
  } catch (_) { return ''; }
}

pinForm.addEventListener('submit', async event => {
  event.preventDefault(); pinError.textContent = '';
  const key = extractPrivateKey(document.querySelector('#private-link').value);
  if (!key) {
    pinError.textContent = 'Paste the complete EzMove private link, including the code after #.'; return;
  }
  if (!firebaseReady()) {
    pinError.textContent = 'The Firebase web app is not configured yet. Ask the site owner to add its Firebase web config.'; return;
  }
  pinError.textContent = 'Connecting to EzMove…';
  try {
    authState = await authenticate();
    let invite;
    try { invite = await databaseRequest('GET', `followV1/invites/${key}`); }
    catch (_) { throw new Error('This private link is invalid, expired, or no longer shared. Ask the host for a new link.'); }
    if (!invite) throw new Error('This private link has expired.');
    sessionId = invite.host;
    if (sessionId === authState.uid) throw new Error('You cannot follow yourself.');
    participantId = authState.uid;
    await databaseRequest('PUT', `followV1/sessions/${sessionId}/members/${participantId}`, {key, seen:{'.sv':'timestamp'}});
    const meta=await databaseRequest('GET',`followV1/sessions/${sessionId}/meta`);
    sharingMode=meta?.mode || 'meet_up';
    destination=sharingMode==='follow_me' ? null : await databaseRequest('GET', `followV1/sessions/${sessionId}/destination`);
    if (sharingMode==='meet_up' && !destination) throw new Error('This session has no meeting destination.');
    joinCard.hidden = true; mapScreen.hidden = false;
    joined = true; viewGeneration += 1; startMap();
  } catch (error) { pinError.textContent = error.message; }
});

document.querySelector('#private-link').value = initialKey ? location.origin+'/join#'+initialKey : '';

function startMap() {
  hostRouteLine = null; hostRevision = null; currentFix = null; hostSummary = ''; lastRouteAttempt = 0;lastRoutedTarget=null;
  selfMarker = null; destinationMarker = null; accuracyRing = null; routeLine = null; lastRouteOrigin = null; otherMarkers.clear(); routeSummary = '';
  map = L.map('map').setView(destination ? [destination.latitude,destination.longitude] : [0,0],destination ? 14 : 2);
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '© OpenStreetMap contributors' }).addTo(map);
  if(destination) destinationMarker=L.marker([destination.latitude,destination.longitude]).addTo(map)
    .bindTooltip('Meeting point',{permanent:true,direction:'top',className:'destination-label'});
  refreshState();
  refreshTimer = setInterval(refreshState, 2500);
  requestLocation();
}
function locationError(error){
  locationMessage=error.code===1 ? 'Location access denied. Open this link in Safari or Chrome and allow location.' : 'Location unavailable. Open in Safari or Chrome, or tap Use my location to retry.';
  renderSummary();
}
function requestLocation(){
  if(!joined)return;
  if ('geolocation' in navigator) {
    if(watchId!==undefined)navigator.geolocation.clearWatch(watchId);
    watchId = navigator.geolocation.watchPosition(onPosition,
      error => setMessage(error.code === 1 ? 'Location permission is needed to show your position and route.' : 'Waiting for an accurate GPS fix…'),
      { enableHighAccuracy: true, maximumAge: 3000, timeout: 15000 });
  } else locationError({code:1});
}
async function refreshState() {
  if (!joined || refreshBusy) return;
  refreshBusy = true;
  const view = viewGeneration;
  try {
    await databaseRequest('PATCH', `followV1/sessions/${sessionId}/members/${participantId}`, {seen:{'.sv':'timestamp'}});
    const [meta, journey] = await Promise.all([
      databaseRequest('GET', `followV1/sessions/${sessionId}/meta`),
      databaseRequest('GET', `followV1/sessions/${sessionId}/journey`),
    ]);
    if (!joined || view !== viewGeneration) return;
    if (!meta) { endViewing('This sharing session has ended.'); return; }
    sharingMode=meta.mode || 'meet_up';
    let nextDestination = sharingMode==='follow_me' ? null : journey?.destination || await databaseRequest('GET', `followV1/sessions/${sessionId}/destination`);
    let host = null;
    try { host = await databaseRequest('GET', `followV1/sessions/${sessionId}/location`); }
    catch (_) { await databaseRequest('GET', `followV1/sessions/${sessionId}/meta`); }
    if (!joined || view !== viewGeneration) return;
    if(host && (Date.now()-host.updated>20000 || host.accuracy>50))host=null;
    if(sharingMode==='follow_me' && host)nextDestination={latitude:host.latitude,longitude:host.longitude};
    updateLocations({meta, destination:nextDestination, journey, participants:host ? {host:{...host,role:'host'}} : {}});
    const pending=pendingViewerJourney;
    if (pending && nextDestination && (sharingMode==='follow_me' || (pending.destination.latitude===nextDestination.latitude && pending.destination.longitude===nextDestination.longitude))) {
      try {
        await databaseRequest('PUT',`followV1/sessions/${sessionId}/members/${participantId}/journey`,pending);
        if(pendingViewerJourney===pending) pendingViewerJourney=null;
      } catch (_) { setMessage('Your route is visible here; sharing with the host will retry.'); }
    }
    if (usableViewerFix()) requestRoute(currentFix[0],currentFix[1]);
  } catch (error) {
    if (!joined || view !== viewGeneration) return;
    for (const marker of otherMarkers.values()) map.removeLayer(marker);
    otherMarkers.clear();
    if (error.status===401 || error.status===403) {
      try {
        const meta=await databaseRequest('GET',`followV1/sessions/${sessionId}/meta`);
        if(!joined || view!==viewGeneration)return;
        if(!meta)endViewing('The host ended sharing or the selected duration has elapsed.');
        else setMessage('Sharing is still active. Reconnecting...');
      } catch(checkError) {
        if(!joined || view!==viewGeneration)return;
        if(checkError.status===401 || checkError.status===403)endViewing('Sharing ended, expired, or your access was removed. Ask the host to check their sharing session.');
        else setMessage('Connection interrupted. Reconnecting...');
      }
    } else setMessage(error.message);
  } finally { refreshBusy = false; }
}
function applyHostJourney(journey) {
  if (!journey) { hostSummary = 'Host route not shared yet. Ask the host to create a new link.'; return; }
  if (!validJourney(journey)) { hostSummary = 'The shared host route is invalid.'; return; }
  if (journey.revision === hostRevision) return;
  const first = !hostRouteLine;
  if (hostRouteLine) map.removeLayer(hostRouteLine);
  hostRouteLine = L.polyline(journey.points,{color:'#9333ea',weight:7,opacity:.8,dashArray:'10 5'}).addTo(map);
  hostRevision = journey.revision;
  hostSummary = `Host planned route: ${(journey.distance/1000).toFixed(1)} km - about ${Math.max(1,Math.round(journey.duration/60))} min`;
  if (first && !selfMarker) map.fitBounds(hostRouteLine.getBounds(),{paddingTopLeft:[36,36],paddingBottomRight:[36,220],maxZoom:16});
}
function updateLocations(state) {
  document.querySelector('#session-title').textContent=sharingMode==='follow_me' ? 'Follow Me' : 'Meet Up';
  document.querySelector('.host-route-key').hidden=sharingMode==='follow_me';
  if(sharingMode==='follow_me') {
    if(hostRouteLine){map.removeLayer(hostRouteLine);hostRouteLine=null;}
    hostSummary=state.destination ? 'Your destination is the host live location.' : 'Host location is stale or unavailable. Guidance is paused.';
    if(!state.destination){
      destination=null;pendingViewerJourney=null;lastRouteOrigin=null;lastRoutedTarget=null;
      routeGeneration++;routeAbort?.abort();routePending=false;routeSummary='';
      if(routeLine){map.removeLayer(routeLine);routeLine=null;}
      if(destinationMarker){map.removeLayer(destinationMarker);destinationMarker=null;}
    } else {
      const first=!destination;
      destination=state.destination;
      if(!destinationMarker)destinationMarker=L.marker([destination.latitude,destination.longitude]).addTo(map)
        .bindTooltip('Host live location',{permanent:true,direction:'top',className:'destination-label'});
      else destinationMarker.setLatLng([destination.latitude,destination.longitude]);
      if(first && !selfMarker)map.setView([destination.latitude,destination.longitude],15);
    }
  } else applyHostJourney(state.journey);
  if (sharingMode==='meet_up' && state.destination && (!destination || state.destination.latitude !== destination.latitude || state.destination.longitude !== destination.longitude)) {
    destination = state.destination;
    pendingViewerJourney=null;
    routeGeneration += 1; routeAbort?.abort(); routePending = false; lastRouteOrigin = null; lastRouteAttempt = 0;
    if (routeLine) { map.removeLayer(routeLine); routeLine = null; }
    routeSummary = '';
    if (destinationMarker) destinationMarker.setLatLng([destination.latitude, destination.longitude]);
    if (usableViewerFix()) requestRoute(currentFix[0],currentFix[1]);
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
  document.querySelector('#host-summary').textContent = hostSummary;
  summary.textContent = `${routeSummary || locationMessage}${accuracy} · ${others}`;
}
async function onPosition(position) {
  if (!joined) return;
  const { latitude, longitude, accuracy } = position.coords;
  if(!Number.isFinite(latitude)||!Number.isFinite(longitude)||!Number.isFinite(accuracy)||accuracy<0||Math.abs(latitude)>90||Math.abs(longitude)>180)return;
  if(position.timestamp && Date.now()-position.timestamp>30000)return;
  const here = [latitude, longitude], firstFix = !selfMarker;
  if (firstFix) selfMarker = L.marker(here, { icon: markerIcon('self') }).addTo(map).bindTooltip('Your location');
  selfMarker.setLatLng(here);
  if (firstFix) map.fitBounds(hostRouteLine ? hostRouteLine.getBounds().extend(here) : destination ? [here,[destination.latitude,destination.longitude]] : [here], {paddingTopLeft:[36,36],paddingBottomRight:[36,220],maxZoom:15});
  if (!accuracyRing) accuracyRing = L.circle(here, { radius: accuracy, color: '#1478e8', fillOpacity: .1, weight: 1 }).addTo(map);
  accuracyRing.setLatLng(here).setRadius(accuracy);
  currentAccuracy = accuracy; currentFix = here;currentFixTime=Date.now();
  locationMessage=accuracy<=VIEWER_ACCURACY_LIMIT ? "Calculating a route from your approximate position..." : "Location is too imprecise. Open in Safari or Chrome and enable precise location.";
  renderSummary();
  setMessage(accuracy <= VIEWER_ACCURACY_LIMIT ? `Your GPS accuracy is about ${Math.round(accuracy)} m.` : `GPS accuracy is ${Math.round(accuracy)} m; waiting for a better fix.`);
  if (accuracy <= VIEWER_ACCURACY_LIMIT) {
    return requestRoute(latitude, longitude);
  }
}
async function requestRoute(lat, lon) {
  if (!joined || !destination || routePending) return;
  const origin=[lat,lon], now=Date.now();
  const hostMoved=sharingMode==='follow_me' && lastRoutedTarget && map.distance([destination.latitude,destination.longitude],[lastRoutedTarget.latitude,lastRoutedTarget.longitude])>=30;
  if (lastRouteOrigin && map.distance(origin,lastRouteOrigin)<20 && !hostMoved) return;
  if (now-lastRouteAttempt<10000) return;
  lastRouteAttempt=now; routePending=true;
  const generation=++routeGeneration, target={...destination};
  routeAbort=new AbortController();
  const controller=routeAbort, timer=setTimeout(()=>controller.abort(),15000);
  routeSummary=sharingMode==='follow_me' ? 'Calculating your route to the host...' : 'Calculating your route to the meeting point...';renderSummary();
  const url=`https://router.project-osrm.org/route/v1/driving/${lon},${lat};${target.longitude},${target.latitude}?overview=full&geometries=geojson`;
  try {
    const response=await fetch(url,{signal:controller.signal}), data=await response.json();
    if (!joined || generation!==routeGeneration) return;
    if (!response.ok || data.code!=='Ok' || !validRoute(data.routes?.[0])) throw new Error('No driving route is available right now.');
    const route=data.routes[0];
    const shared={points:route.geometry.coordinates.map(([lon,lat])=>[lat,lon]),destination:target,distance:route.distance,duration:route.duration};
    const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(shared)));
    if (!joined || generation!==routeGeneration) return;
    shared.revision=Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,'0')).join('');
    pendingViewerJourney=validJourney(shared) ? shared : null;
    if (!pendingViewerJourney) setMessage('This route is too large to share with the host.');
    if (routeLine) map.removeLayer(routeLine);
    routeLine=L.geoJSON(route.geometry,{style:{color:'#2563eb',weight:4,opacity:.95}}).addTo(map);
    lastRouteOrigin=origin;lastRoutedTarget=target;
    routeSummary=`${currentAccuracy>50?'Approximate start - ':''}Your route: ${(route.distance/1000).toFixed(1)} km - about ${Math.max(1,Math.round(route.duration/60))} min`;
    renderSummary();
  } catch (error) {
    if (!joined || generation!==routeGeneration) return;
    routeSummary='Your route could not be loaded. Retrying when connected.';renderSummary();
  } finally {
    clearTimeout(timer);
    if (generation===routeGeneration) routePending=false;
  }
}
function endViewing(message='') {
  pendingViewerJourney=null;
  joined=false;viewGeneration+=1;routeGeneration+=1;routeAbort?.abort();routePending=false;
  if (refreshTimer) clearInterval(refreshTimer);
  if (watchId!==undefined) navigator.geolocation.clearWatch(watchId);
  if (map) { map.remove();map=null; }
  mapScreen.hidden=true;joinCard.hidden=false;pinError.textContent=message;
}
document.querySelector('#stop').addEventListener('click',async()=>{
  const leaving=sessionId, uid=participantId;
  endViewing();
  try { if (uid) await databaseRequest('DELETE',`followV1/sessions/${leaving}/members/${uid}`); } catch (_) {}
});

document.querySelector('#locate').addEventListener('click',requestLocation);
