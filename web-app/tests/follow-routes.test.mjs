import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { webcrypto } from 'node:crypto';
import { validJourney, validRoute } from '../follow-routes.mjs';
const journey={revision:'a'.repeat(64),points:[[5,-1],[5.01,-1.01]],destination:{latitude:5.01,longitude:-1.01},distance:1000,duration:120};
const route={distance:500,duration:60,geometry:{type:'LineString',coordinates:[[-1,5],[-1.01,5.01]]}};
function harness(fetch) {
 const elements=new Map(), lines=[], urls=[];
 const element=id=>{if(!elements.has(id))elements.set(id,{textContent:'',value:'',hidden:false,addEventListener(){}});return elements.get(id);};
 const bounds={extend(){return this;}};
 const layer=(type,data,opts)=>({type,data,opts,setLatLng(){return this;},setRadius(){return this;},bindTooltip(){return this;},addTo(){lines.push(this);return this;},getBounds(){return bounds;}});
 const map={setView(){},removeLayer(){},fitBounds(){},remove(){},distance(a,b){return Math.hypot(a[0]-b[0],a[1]-b[1])*100000;}};
 let now=100000;
 const context=vm.createContext({crypto:webcrypto,TextEncoder,window:{EZMOVE_FIREBASE_CONFIG:{}},location:{hash:'',pathname:'/join',origin:'https://ezmove-web.vercel.app'},history:{replaceState(){}},document:{querySelector:element},URL,URLSearchParams,AbortController,setTimeout,clearTimeout,clearInterval,navigator:{geolocation:{clearWatch(){}}},Date:{now:()=>now},validJourney,validRoute,
 L:{marker:(p,o)=>layer('marker',p,o),circle:(p,o)=>layer('circle',p,o),polyline:(p,o)=>layer('host',p,o),geoJSON:(p,o)=>layer('viewer',p,o),divIcon:o=>o},
 fetch:async(url,options)=>{urls.push(url);return fetch(url,options);},testMap:map});
 let source=fs.readFileSync(new URL('../join.js',import.meta.url),'utf8').replace(/^\uFEFF?import [^\r\n]*\r?\n/,'');
 vm.runInContext(source+`\nmap=testMap;joined=true;destination={latitude:5.01,longitude:-1.01};
 globalThis.check={mode:value=>sharingMode=value,onPosition,locationError,authenticate,setAuth:x=>authState=x,auth:()=>authState,joined:()=>joined,applyHostJourney,updateLocations,requestRoute,endViewing,refreshState,pending:()=>pendingViewerJourney,extractPrivateKey,setDatabase:fn=>databaseRequest=fn};`,context);
 return {api:context.check,lines,urls,elements,advance:()=>now+=11000};
}
test('host route renders without viewer GPS; reroute replaces geometry',()=>{
 const h=harness(()=>{throw Error('routing should not run');});
 h.api.applyHostJourney(journey);h.api.applyHostJourney(journey);
 assert.equal(h.lines.length,1);assert.equal(h.lines[0].opts.color,'#9333ea');
 h.api.applyHostJourney({...journey,revision:'b'.repeat(64),points:[[5,-1],[5.005,-1.02],[5.01,-1.01]]});
 assert.equal(h.lines.length,2);assert.equal(h.lines[1].data.length,3);assert.equal(h.urls.length,0);
});
test('viewer routes to shared destination and draws distinct blue line',async()=>{
 const h=harness(async()=>({ok:true,json:async()=>({code:'Ok',routes:[route]})}));
 await h.api.requestRoute(4.9,-1.1);
 assert.match(h.urls[0],/-1.1,4.9;-1.01,5.01/);
 assert.equal(h.lines[0].type,'viewer');assert.equal(h.lines[0].opts.style.color,'#2563eb');
});
test('failed route retries from the same stationary position',async()=>{
 let calls=0;const h=harness(async()=>{if(++calls===1)throw Error('offline');return {ok:true,json:async()=>({code:'Ok',routes:[route]})};});
 await h.api.requestRoute(5,-1);assert.match(h.elements.get('#summary').textContent,/Retrying/);
 h.advance();await h.api.requestRoute(5,-1);assert.equal(calls,2);assert.equal(h.lines.length,1);
});
test('old route response cannot redraw after destination changes',async()=>{
 let finish;const h=harness(()=>new Promise(r=>finish=r));
 const pending=h.api.requestRoute(5,-1);
 h.api.updateLocations({destination:{latitude:6,longitude:-2},journey:null,participants:{}});
 finish({ok:true,json:async()=>({code:'Ok',routes:[route]})});await pending;
 assert.equal(h.lines.length,0);
});
test('stop prevents late route results from drawing',async()=>{
 let finish;const h=harness(()=>new Promise(r=>finish=r));const pending=h.api.requestRoute(5,-1);
 h.api.endViewing();finish({ok:true,json:async()=>({code:'Ok',routes:[route]})});await pending;
 assert.equal(h.lines.length,0);
});
test('invalid shared geometry is rejected',()=>{
 assert.equal(validJourney(journey),true);
 assert.equal(validJourney({...journey,points:[[999,0],[5,0]]}),false);
 assert.equal(validRoute({...route,duration:NaN}),false);
});

test('viewer route upload retries and preserves latitude longitude order',async()=>{
 const h=harness(async()=>({ok:true,json:async()=>({code:'Ok',routes:[route]})}));
 await h.api.requestRoute(5,-1);
 assert.equal(h.api.pending().points[0][0],5);
 assert.equal(h.api.pending().points[0][1],-1);
 let attempts=0;
 h.api.setDatabase(async(method,path,body)=>{
   if(method==='PUT'){if(++attempts===1)throw Error('offline');assert.equal(body.destination.latitude,5.01);return null;}
   if(path.endsWith('/meta'))return {expires:999999};
   if(path.endsWith('/journey'))return journey;
   return null;
 });
 await h.api.refreshState();assert.ok(h.api.pending());
 await h.api.refreshState();assert.equal(h.api.pending(),null);assert.equal(attempts,2);
});

test('new and legacy sharing domains accepted; unrelated domains rejected',()=>{
 const h=harness(()=>{}), key='a'.repeat(22);
 for(const domain of ['ezmove-web.vercel.app','ezmovegh.vercel.app']) assert.equal(h.api.extractPrivateKey(`https://${domain}/join#${key}`),key);
 assert.equal(h.api.extractPrivateKey(`https://example.com/join#${key}`),'');
});

test('a 150 metre viewer fix calculates and queues an approximate route',async()=>{
 const h=harness(async()=>({ok:true,json:async()=>({code:'Ok',routes:[route]})}));
 await h.api.onPosition({timestamp:100000,coords:{latitude:5,longitude:-1,accuracy:150}});
 assert.ok(h.api.pending());assert.match(h.elements.get('#summary').textContent,/Approximate start/);
});
test('denied browser location stays visible after a Firebase refresh',()=>{
 const h=harness(()=>{});h.api.locationError({code:1});
 h.api.updateLocations({journey,destination:journey.destination,participants:{}});
 assert.match(h.elements.get('#summary').textContent,/Safari or Chrome/);
});
test('failed heartbeat does not expire a readable session',async()=>{
 const h=harness(()=>{});
 h.api.setDatabase(async(method)=>{if(method==='PATCH')throw Object.assign(Error('Denied'),{status:403});return {expires:999999};});
 await h.api.refreshState();assert.equal(h.api.joined(),true);
});
test('failed token refresh keeps anonymous identity and shares one request',async()=>{
 const h=harness(async()=>{throw Error('offline');});
 h.api.setAuth({uid:'viewer',refreshToken:'refresh',expiresAt:0});
 const results=await Promise.allSettled([h.api.authenticate(),h.api.authenticate()]);
 assert.equal(results[0].status,'rejected');assert.equal(results[1].status,'rejected');
 assert.equal(h.api.auth().uid,'viewer');assert.equal(h.urls.length,1);
 assert.match(h.urls[0].toString(),/securetoken/);
});

test('Follow Me routes to moving host with rate limit and pauses on stale host',async()=>{
 const h=harness(async()=>({ok:true,json:async()=>({code:'Ok',routes:[route]})}));h.api.mode('follow_me');
 const update=lat=>h.api.updateLocations({destination:lat===null?null:{latitude:lat,longitude:-1},participants:{}});
 update(5.01);await h.api.requestRoute(5,-1);assert.equal(h.urls.length,1);
 update(5.02);await h.api.requestRoute(5,-1);assert.equal(h.urls.length,1);
 h.advance();await h.api.requestRoute(5,-1);assert.equal(h.urls.length,2);
 assert.match(h.urls[1],/;-1,5.02/);
 update(null);h.advance();await h.api.requestRoute(5,-1);assert.equal(h.urls.length,2);
 assert.equal(h.api.pending(),null);assert.equal(h.api.joined(),true);
});
