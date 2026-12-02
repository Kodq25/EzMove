const CIRCLE_API = 'https://ezmove-api.onrender.com';
const parts = location.pathname.split('/').filter(Boolean);
const circleId = decodeURIComponent(parts.length > 1 ? parts[parts.length - 1] : new URLSearchParams(location.search).get('circle') || '');
const deviceKey = 'ezmove-circle-device-id';
let deviceId = localStorage.getItem(deviceKey);
if (!deviceId) { deviceId = crypto.randomUUID().replaceAll('-', ''); localStorage.setItem(deviceKey, deviceId); }
let circleName = 'Your circle';
let ws;
const errorBox = document.getElementById('circle-error');

async function api(path, options = {}) {
  const response = await fetch(`${CIRCLE_API}${path}`, { ...options, headers: {
    'Content-Type':'application/json','X-Device-ID':deviceId,...(options.headers || {})
  }});
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.detail || `Request failed (${response.status})`);
  return result;
}

function showError(message) { errorBox.textContent=message;errorBox.hidden=false; }

function drawList(id, items, emptyText) {
  const box=document.getElementById(id);box.replaceChildren();
  if (!items.length) { const empty=document.createElement('article');empty.textContent=emptyText;box.append(empty);return; }
  items.forEach(item=>box.append(item));
}

async function refreshCircle() {
  const [members,trips,sos]=await Promise.all([
    api(`/v1/circles/${encodeURIComponent(circleId)}/members`),
    api(`/v1/circles/${encodeURIComponent(circleId)}/trips`),
    api(`/v1/circles/${encodeURIComponent(circleId)}/sos/active`)
  ]);
  drawList('circle-members',members.members.map(member=>{
    const card=document.createElement('article');const name=document.createElement('strong');
    name.textContent=member.device_name;const detail=document.createElement('p');
    detail.textContent=`${member.sms_opt_in?'SMS alerts on':'In-app alerts'}${member.phone_number?' · '+member.phone_number:''}`;
    card.append(name,detail);return card;
  }),'No members found.');
  drawList('circle-trips',trips.trips.map(trip=>{
    const card=document.createElement('article');const name=document.createElement('strong');
    name.textContent=trip.device_name;const detail=document.createElement('p');
    detail.textContent=`${trip.destination.label} · ${trip.status}`;card.append(name,detail);return card;
  }),'No active trips.');
  renderSos(sos.events);
}

function renderSos(events) {
  drawList('circle-sos',events.map(event=>{
    const card=document.createElement('article');card.className='circle-alert';
    const name=document.createElement('strong');name.textContent=`SOS from ${event.device_name}`;
    const detail=document.createElement('p');detail.textContent=`${event.message} · ${new Date(event.timestamp*1000).toLocaleTimeString()}`;
    card.append(name,detail);
    if(event.device_id!==deviceId){
      const ack=document.createElement('button');ack.textContent='Acknowledge';
      ack.addEventListener('click',async()=>{try{await api(`/v1/circles/${encodeURIComponent(circleId)}/sos/${encodeURIComponent(event.id)}/ack`,{method:'POST',body:'{}'});await refreshCircle();}catch(error){showError(error.message);}});
      card.append(ack);
    }
    if(event.latitude!=null&&event.longitude!=null){
      const map=document.createElement('a');map.href=`https://maps.google.com/?q=${event.latitude},${event.longitude}`;map.target='_blank';map.rel='noopener';map.textContent='Open last location';map.style.display='block';map.style.marginTop='8px';card.append(map);
    }
    return card;
  }),'No active SOS alerts.');
}

function connectSocket() {
  const origin=new URL(CIRCLE_API);origin.protocol=origin.protocol==='https:'?'wss:':'ws:';
  ws=new WebSocket(`${origin.origin}/v1/circles/ws/${encodeURIComponent(circleId)}`);
  ws.onopen=()=>{document.getElementById('circle-connection').textContent='Live alerts connected';};
  ws.onclose=()=>{document.getElementById('circle-connection').textContent='Disconnected · reconnecting';setTimeout(connectSocket,4000);};
  ws.onerror=()=>{document.getElementById('circle-connection').textContent='Connection issue';};
  ws.onmessage=event=>{
    try{const data=JSON.parse(event.data);if(data.type!=='ping'&&data.type!=='connected')refreshCircle().catch(error=>showError(error.message));}
    catch(_){ }
  };
}

document.getElementById('circle-join-form').addEventListener('submit',async event=>{
  event.preventDefault();errorBox.hidden=true;
  const pin=document.getElementById('circle-pin').value.trim();
  const smsOptIn=document.getElementById('circle-sms-opt-in').checked;
  const phone=document.getElementById('circle-phone').value.trim();
  if(!/^circ_[A-Za-z0-9_-]{27,}$/.test(circleId)){showError('This circle link is not valid. Ask the creator to share the full link and PIN.');return;}
  if(!/^\d{4}$/.test(pin)){showError('Enter the 4-digit circle PIN.');return;}
  if(smsOptIn&&!/^\+[1-9]\d{6,14}$/.test(phone)){showError('Enter a valid international phone number or leave SMS unchecked.');return;}
  const button=event.currentTarget.querySelector('button');button.disabled=true;
  try{
    await api('/v1/circles/join',{method:'POST',body:JSON.stringify({circle_id:circleId,pin,device_id:deviceId,
      device_name:document.getElementById('circle-name').value.trim()||'Web circle member',
      phone_number:smsOptIn?phone:null,sms_opt_in:smsOptIn})});
    document.getElementById('circle-join').hidden=true;document.getElementById('circle-dashboard').hidden=false;
    document.getElementById('circle-title').textContent=circleName;
    document.getElementById('circle-id-text').textContent=`Circle ID: ${circleId}`;
    await refreshCircle();connectSocket();setInterval(()=>refreshCircle().catch(()=>{}),30000);
  }catch(error){showError(error.message);button.disabled=false;}
});

if(!/^circ_[A-Za-z0-9_-]{27,}$/.test(circleId))showError('This circle link is not valid. Ask the creator to share the full link and PIN.');
