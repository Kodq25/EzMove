// The static site runs on Vercel; the stateful FastAPI service remains on Render.
const API_BASE = 'https://ezmove-api.onrender.com';
const pathParts=location.pathname.split('/').filter(Boolean);
const sessionId = decodeURIComponent((pathParts.length>1 ? pathParts.at(-1) : '') || new URLSearchParams(location.search).get('session') || '');
const pinForm = document.querySelector('#pin-form');
const pinError = document.querySelector('#pin-error');
const joinCard = document.querySelector('#join-card');
const mapScreen = document.querySelector('#map-screen');
const summary = document.querySelector('#summary');
const connection = document.querySelector('#connection');
let map, ws, watchId, destination, destinationMarker, selfMarker, accuracyRing, routeLine;
let lastRouteOrigin, lastSent = 0, participantId, accessToken;
const otherMarkers = new Map();
let routeSummary='', currentAccuracy=null, connectedCount=0;

function api(path, options = {}) {
  return fetch(`${API_BASE}/v1/follow${path}`, { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } });
}
function participantKey() {
  const key = `ezmove-participant:${sessionId}`;
  let value = sessionStorage.getItem(key);
  if (!value) { value = `web_${crypto.randomUUID().replaceAll('-', '')}`; sessionStorage.setItem(key, value); }
  return value;
}
function markerIcon(kind) { return L.divIcon({className:'',html:`<div class="marker ${kind}"></div>`,iconSize:[18,18],iconAnchor:[9,9]}); }
function setMessage(text) { connection.textContent = text; }

pinForm.addEventListener('submit', async event => {
  event.preventDefault(); pinError.textContent = '';
  const pin = document.querySelector('#pin').value;
  if (!/^[0-9]{4}$/.test(pin) || !sessionId) { pinError.textContent = 'Check the link and enter a 4-digit PIN.'; return; }
  pinError.textContent = 'Connecting to EzMove…';
  try { await fetch(`${API_BASE}/health`, {mode:'no-cors',cache:'no-store',signal:AbortSignal.timeout(90000)}); } catch (_) {}
  const response = await api('/verify-pin', {method:'POST',body:JSON.stringify({session_id:sessionId,pin})}).catch(() => null);
  if (!response) { pinError.textContent = 'Could not connect. Check your internet and try again.'; return; }
  if (response.status === 403) { pinError.textContent = 'Invalid PIN.'; return; }
  if (response.status === 404) { pinError.textContent = 'This session expired or was not found.'; return; }
  if (!response.ok) { pinError.textContent = 'Unable to join right now. Please try again.'; return; }
  const state = await response.json();
  destination = state.destination; accessToken=state.access_token; participantId = participantKey();
  joinCard.hidden = true; mapScreen.hidden = false;
  startMap();
});

function startMap() {
  map = L.map('map').setView([destination.latitude,destination.longitude],14);
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {maxZoom:19,attribution:'© OpenStreetMap contributors'}).addTo(map);
  destinationMarker = L.marker([destination.latitude,destination.longitude]).addTo(map)
    .bindTooltip('Shared destination',{permanent:true,direction:'top',className:'destination-label'});
  loadState(); connectSocket();
  if ('geolocation' in navigator) {
    watchId = navigator.geolocation.watchPosition(onPosition, error => setMessage(error.code === 1 ? 'Location permission is needed to show your position and route.' : 'Waiting for an accurate GPS fix…'), {enableHighAccuracy:true,maximumAge:3000,timeout:15000});
  } else setMessage('This browser does not support location sharing.');
}
async function loadState() {
  const response = await api(`/session/${encodeURIComponent(sessionId)}?access_token=${encodeURIComponent(accessToken)}`).catch(() => null);
  if (response?.ok) updateLocations(await response.json());
  else if (response?.status === 404) setMessage('This sharing session has ended.');
}
function connectSocket() {
  const wsBase = API_BASE.replace(/^https:/,'wss:').replace(/^http:/,'ws:');
  ws = new WebSocket(`${wsBase}/v1/follow/ws/${encodeURIComponent(sessionId)}?access_token=${encodeURIComponent(accessToken)}`);
  ws.onopen = () => setMessage('Live updates connected.');
  ws.onmessage = event => {
    const data = JSON.parse(event.data);
    if (data.type === 'ping') { ws.send('pong'); return; }
    if (data.type === 'locations') updateLocations(data);
  };
  ws.onclose = () => { if (!mapScreen.hidden) setMessage('Live connection closed. Refresh to reconnect.'); };
  ws.onerror = () => setMessage('Live connection interrupted.');
}
function updateLocations(state) {
  if (state.status === 'ended') { setMessage('This sharing session has ended.'); return; }
  if (state.destination && (state.destination.latitude!==destination.latitude || state.destination.longitude!==destination.longitude)) {
    destination=state.destination;
    if (destinationMarker) destinationMarker.setLatLng([destination.latitude,destination.longitude]);
    if (selfMarker) requestRoute(selfMarker.getLatLng().lat,selfMarker.getLatLng().lng);
  }
  const visible=new Set();
  for (const person of (state.participants || [])) {
    if (person.id === participantId || person.latitude == null || person.longitude == null || Date.now()/1000-person.updated > 30) continue;
    visible.add(person.id);
    const point = [person.latitude,person.longitude];
    if (!otherMarkers.has(person.id)) otherMarkers.set(person.id,L.marker(point,{icon:markerIcon('other')}).addTo(map));
    otherMarkers.get(person.id).setLatLng(point).bindTooltip(person.role === 'host' ? 'Host' : 'Follower');
  }
  for (const [id,marker] of otherMarkers) if (!visible.has(id)) { map.removeLayer(marker); otherMarkers.delete(id); }
  connectedCount=visible.size;
  renderSummary();
}
function renderSummary() {
  const others=`${connectedCount} other participant${connectedCount === 1 ? '' : 's'}`;
  const accuracy=currentAccuracy==null?'':` · ${Math.round(currentAccuracy)} m GPS accuracy`;
  summary.textContent=`${routeSummary || 'Route details appear when your GPS is ready.'}${accuracy} · ${others}`;
}
async function onPosition(position) {
  const {latitude,longitude,accuracy}=position.coords;
  const here=[latitude,longitude];
  const firstFix=!selfMarker;
  if (firstFix) selfMarker=L.marker(here,{icon:markerIcon('self')}).addTo(map).bindTooltip('Your location');
  selfMarker.setLatLng(here);
  if (firstFix) map.fitBounds([here,[destination.latitude,destination.longitude]],{padding:[36,36],maxZoom:15});
  if (!accuracyRing) accuracyRing=L.circle(here,{radius:accuracy,color:'#1478e8',fillOpacity:.1,weight:1}).addTo(map);
  accuracyRing.setLatLng(here).setRadius(accuracy);
  currentAccuracy=accuracy;
  setMessage(accuracy<=50 ? `Your GPS accuracy is about ${Math.round(accuracy)} m.` : `GPS accuracy is ${Math.round(accuracy)} m; waiting for a better fix.`);
  if (accuracy<=50) {
    const now=Date.now()/1000;
    if (now-lastSent>=5) {
      lastSent=now;
      api('/web/location',{method:'POST',body:JSON.stringify({session_id:sessionId,access_token:accessToken,participant_id:participantId,latitude,longitude,accuracy,timestamp:now})})
        .then(r=>{if(r.status===404)setMessage('This sharing session has ended.');}).catch(()=>{});
    }
    const moved=!lastRouteOrigin || map.distance(here,lastRouteOrigin)>=20;
    if (moved) { lastRouteOrigin=here; requestRoute(latitude,longitude); }
  }
}
async function requestRoute(lat,lon) {
  const url=`https://router.project-osrm.org/route/v1/driving/${lon},${lat};${destination.longitude},${destination.latitude}?overview=full&geometries=geojson`;
  try {
    const response=await fetch(url); const data=await response.json();
    if (!response.ok || data.code!=='Ok' || !data.routes?.length) return;
    const route=data.routes[0];
    if (routeLine) map.removeLayer(routeLine);
    routeLine=L.geoJSON(route.geometry,{style:{color:'#126a91',weight:5,opacity:.82}}).addTo(map);
    const km=(route.distance/1000).toFixed(1), minutes=Math.max(1,Math.round(route.duration/60));
    routeSummary=`${km} km to destination · about ${minutes} min`;
    renderSummary();
  } catch (_) { /* Routing can recover on the next GPS update. */ }
}
document.querySelector('#stop').addEventListener('click',()=>{
  if (ws) ws.close();
  if (watchId !== undefined) navigator.geolocation.clearWatch(watchId);
  sessionStorage.removeItem(`ezmove-participant:${sessionId}`);
  if (map) map.remove();
  mapScreen.hidden=true; joinCard.hidden=false;
  pinForm.reset();
  setMessage('');
});
