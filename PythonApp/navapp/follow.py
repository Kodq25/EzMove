"""UI-thread controller for foreground-only sharing and dynamic routing."""
import time
import re
from urllib.parse import urlsplit
from concurrent.futures import ThreadPoolExecutor
from .follow_errors import FollowError
from .models import Point, Route
from .geometry import distance
from .shared_journey import snapshot, parse as parse_journey


class FollowController:
    def __init__(self, client, vm, dispatch, changed, clock=time.time, store=None, pending_key='follow_pending_stop', link_client=None):
        self.client,self.vm,self.dispatch,self.changed,self.clock=client,vm,dispatch,changed,clock
        self.store=store
        self.link_client=link_client
        self.pending_key=pending_key
        self.worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix='follow')
        self.role=self.session=self.key=None
        self.mode='meet_up'
        self.expires=0
        self.status='Not sharing'
        self.followers=[]
        self.target=None
        self.target_seen=0
        self.fix_time=0
        self.fix=None
        self.busy=False
        self.paused=False
        self.closed=False
        self.generation=0
        self.pending_stop=store.get(self.pending_key) if store else None
        self.pending_revoke=None
        self.last_route=0
        self.last_destination=None
        self.link_session=None
        self.viewer_routes={}
        self._viewer_route_cache={}
        self.published_viewer_route=None
        self.last_viewer_poll=0
        self.host_route=()
        self.host_journey_revision=None
        self.shared_route_object=None
        self.last_link_upload=0
        self.pending_link_stop=None

    def notify(self):
        if not self.closed: self.changed()

    def job(self, work, complete, terminal=False):
        if self.busy or self.closed: return
        self.busy=True
        generation=self.generation
        future=self.worker.submit(work)
        def done():
            self.busy=False
            if self.closed: return
            if generation!=self.generation:
                # A create/join may finish after Stop was pressed. Clean it up.
                try:
                    value=future.result()
                    if isinstance(value,dict) and value.get('session_id'):
                        self.pending_link_stop=value['session_id']
                    elif isinstance(value,dict) and value.get('id') and terminal:
                        self.pending_stop=(value['id'], 'host' if 'key' in value else 'follower')
                except Exception: pass
                self.tick()
                return
            try:
                complete(future.result())
            except Exception as error:
                self.status=str(error)
                if isinstance(error,FollowError) and error.status in (403,404):
                    self.clear_local()
                self.notify()
        future.add_done_callback(lambda _:self.dispatch(done))

    def generate(self, minutes=30):
        if self.role or self.busy or self.pending_stop: return
        self.status='Creating sharing session…'
        def complete(data):
            self.role='host';self.session=data['id'];self.key=data['key'];self.expires=data['expires_at']
            if self.store: self.store.set(self.pending_key,[self.session,self.role])
            self.status='Sharing while this app is open';self.notify()
        self.job(lambda:self.client.call('POST','/sessions',{'consent':True,'minutes':minutes}),complete,True)
        self.notify()

    def join(self,key):
        if self.role or self.link_session or self.busy or self.pending_stop: return
        key=key.strip()
        if key.startswith('https://'):
            parsed=urlsplit(key)
            key=parsed.fragment if parsed.netloc in ('ezmove-web.vercel.app','ezmovegh.vercel.app') and parsed.path == '/join' and not parsed.query else ''
        if not re.fullmatch(r'[A-Za-z0-9_-]{22}',key):
            self.status='Paste the complete private sharing link.';self.notify();return
        self.status='Connecting…'
        def complete(data):
            self.vm.end_navigation()
            self.vm.dynamic=True
            self.role='follower';self.session=data['id'];self.expires=data['expires_at']
            if self.store: self.store.set(self.pending_key,[self.session,self.role])
            self.status='Connected; waiting for a fresh location';self.notify()
        self.job(lambda:self.client.call('POST','/join',{'key':key}),complete,True)
        self.notify()

    @property
    def can_generate_link(self):
        return bool(self.link_client and self.vm.route and self.vm.destination and
                    self.vm.session_id and not self.vm.preview and not self.vm.dynamic)

    @property
    def can_generate_follow(self):
        return bool(self.link_client and not self.location_wait_reason())

    def generate_link(self,minutes=30,mode="meet_up"):
        if self.busy or self.link_session: return
        if not self.link_client:
            self.status='Sharing is not configured on this build.';self.notify();return
        if self.pending_link_stop or self.pending_stop:
            self.status='Finishing the previous session. Please try again shortly.';self.notify();return
        if mode not in ('meet_up','follow_me'): return
        if mode=='follow_me' and not self.can_generate_follow:
            self.status=self.location_wait_reason() or 'Location sharing unavailable';self.notify();return
        if mode=='meet_up' and not self.can_generate_link:
            self.status='Choose a destination on Home and tap Start route, then generate your private link.';self.notify();return
        destination=self.vm.destination
        route=self.vm.route
        try: journey=snapshot(route,destination) if mode=="meet_up" else None
        except (ValueError,TypeError) as error:
            self.status=str(error);self.notify();return
        self.status='Creating private link...';self.notify()
        body={'minutes':minutes,'mode':mode}
        if mode=='meet_up':
            body.update(destination=journey['destination'],journey=journey)
        else:
            body['location']={'latitude':self.fix.point.latitude,'longitude':self.fix.point.longitude,
                              'accuracy':self.fix.accuracy,'captured_at':self.fix_time}
        def complete(data):
            self.link_session={'session_id':data['session_id'],'key':data['key'],
                               'link':data['link'],'expires_at':data['expires_at'],
                               'destination':data.get('destination'), 'journey':journey,'mode':mode}
            self.mode=mode
            self.shared_route_object=route
            self.status='Private link ready';self.notify()
            self.tick()
        self.job(lambda:self.link_client.call('POST','/link',body),complete)

    def stop_link(self,defer=False):
        if not self.link_session: return
        sid=self.link_session['session_id']
        self.link_session=None
        self.viewer_routes={}
        self.pending_link_stop=sid
        self.status='Stopping link sharing…';self.notify()
        if not defer and not self.busy: self.tick()

    def location_wait_reason(self):
        if not self.fix:
            return 'Waiting for a fresh device location'
        if not 0 <= self.clock()-self.fix_time <= 15:
            return 'Location is out of date; waiting for an update'
        if self.fix.accuracy > 50:
            return f'Improving location accuracy ({self.fix.accuracy:.0f} m; needs 50 m or better)'
        return None

    def on_fix(self,fix):
        ready=self.can_generate_follow
        self.fix,self.fix_time=fix,self.clock()
        if ready!=self.can_generate_follow:self.notify()

    def clear_target(self):
        self.target=None

    def receive_viewer_routes(self, followers):
        routes={}
        moving=bool(self.link_session and self.link_session.get('mode')=='follow_me')
        meeting=self.vm.destination or (Point(**self.link_session['destination']) if self.link_session and self.link_session.get('destination') else None)
        for follower in followers:
            if not follower.get("connected") or not follower.get("journey"): continue
            try:
                uid=follower['id']; revision=follower['journey'].get('revision')
                cached=self._viewer_route_cache.get(uid)
                if cached and cached[0]==revision:
                    destination,points=cached[1:]
                else:
                    destination, route=parse_journey(follower['journey'])
                    points=route.points
                    self._viewer_route_cache[uid]=(revision,destination,points)
                if moving or destination == meeting: routes[uid]=points
            except (ValueError,TypeError,KeyError): continue
        self._viewer_route_cache={uid:self._viewer_route_cache[uid] for uid in routes}
        self.viewer_routes=routes

    def clear_local(self):
        self.viewer_routes={}
        self._viewer_route_cache={}
        self.published_viewer_route=None
        if self.role == 'follower': self.vm.end_navigation()
        self.host_route=()
        self.host_journey_revision=None
        self.last_destination=None
        self.clear_target()
        self.vm.dynamic=False
        self.vm.dynamic_target=None
        self.role=self.session=self.key=None
        self.followers=[]
        self.pending_revoke=None

    def stop(self):
        if self.link_session:
            self.stop_link(defer=True)
        self.generation+=1
        if self.session: self.pending_stop=(self.session,self.role)
        self.clear_local()
        self.status='Stopping session…' if self.pending_stop or self.busy else 'Stopped'
        self.notify();self.tick()

    def revoke(self,uid):
        if self.role!='host': return
        if self.busy:
            self.pending_revoke=uid
            self.status='Revocation queued?';self.notify();return
        from urllib.parse import quote
        sid=self.session
        def complete(data):
            self.key=data['key']
            self.followers=[f for f in self.followers if f['id']!=uid]
            self.status='Follower revoked; sharing key replaced';self.notify()
        self.job(lambda:self.client.call('DELETE',f'/sessions/{sid}/followers/{quote(uid,safe="")}'),complete)

    def pause(self):
        self.paused=True
        self.fix=None
        self.clear_target()
        self.status='Paused in background';self.notify()
        if self.role=='host' and not self.busy:
            sid=self.session
            self.job(lambda:self.client.call('DELETE',f'/sessions/{sid}/location'),lambda _:None)

    def resume(self):
        self.paused=False
        self.fix=None
        self.tick()

    def tick(self,*_):
        if self.closed: return
        now=self.clock()
        if self.link_session and self.link_session.get("mode","meet_up")=="meet_up" and (not self.vm.session_id or not self.vm.route or not self.vm.destination) and getattr(self.vm,"last_end_status",None) != "completed":
            self.stop_link()
        if self.link_session and now>=self.link_session['expires_at']:
            self.stop_link()
        if self.role and now>=self.expires:
            self.stop();return
        if self.role=='follower' and self.target and now-self.target_seen>20:
            self.clear_target()
            if self.mode=='follow_me':
                if self.vm.route or self.vm.loading: self.vm.end_navigation()
                self.vm.dynamic=True;self.vm.dynamic_target=None;self.last_destination=None
            self.status='Target location is stale; waiting';self.notify()
        if self.busy: return
        if self.pending_stop:
            sid,role=self.pending_stop
            path=f'/sessions/{sid}'+('' if role=='host' else '/membership')
            def end():
                try: return self.client.call('DELETE',path)
                except FollowError as error:
                    if error.status in (403,404): return {}
                    raise
            def ended(_):
                self.pending_stop=None
                if self.store: self.store.set(self.pending_key,None)
                self.status='Stopped';self.notify()
            self.job(end,ended);return
        if self.pending_link_stop:
            sid=self.pending_link_stop
            def delete_link():
                try: return self.link_client.call('DELETE',f'/session/{sid}')
                except FollowError as error:
                    if error.status==404: return {}
                    raise
            def ended_link(_):
                self.pending_link_stop=None;self.status='Link sharing stopped';self.notify()
            self.job(delete_link,ended_link);return
        if self.pending_revoke and self.role=='host':
            uid=self.pending_revoke;self.pending_revoke=None
            self.revoke(uid);return
        if self.link_session and not self.paused and not self.session:
            link=self.link_session;fix=self.fix;captured=self.fix_time;destination=self.vm.destination
            route=self.vm.route
            needs_journey=bool(link.get("mode","meet_up")=="meet_up" and route and destination and (route is not self.shared_route_object or destination != Point(**link['destination'])))
            try: journey=snapshot(route,destination) if needs_journey else None
            except (ValueError,TypeError) as error:
                self.status=str(error);self.notify();return
            wait_reason=self.location_wait_reason()
            if wait_reason:
                self.status=wait_reason;self.notify()
            has_fix=bool(not wait_reason and now-self.last_link_upload>=5)
            if needs_journey or has_fix or now-self.last_viewer_poll>=5:
                def upload():
                    if self.link_session is not link or self.paused: return {}
                    updated={}
                    if needs_journey:
                        self.link_client.call('PUT',f"/session/{link['session_id']}/journey",journey)
                        updated['_journey']=journey
                    if has_fix:
                        self.link_client.call('POST','/internal/host-location',{
                            'session_id':link['session_id'],'latitude':fix.point.latitude,
                            'longitude':fix.point.longitude,'accuracy':fix.accuracy,'timestamp':captured})
                    updated['_followers']=self.link_client.call('GET',f"/sessions/{link['session_id']}").get('followers',[])
                    return updated
                def uploaded(data):
                    if self.link_session is not link: return
                    self.last_viewer_poll=now
                    self.receive_viewer_routes(data.get("_followers",[]))
                    if has_fix and self.link_session is link and not self.paused:
                        self.last_link_upload=now
                        self.status=f'Sharing live location - {len(self.viewer_routes)} viewer routes in orange'
                    if data.get('_journey') and self.link_session is link:
                        link['journey']=data['_journey']
                        link['destination']=journey['destination']
                        self.shared_route_object=route
                    self.notify()
                self.job(upload,uploaded)
                return
        if self.paused or not self.session: return
        sid,role=self.session,self.role
        fix=self.fix
        captured=self.fix_time
        viewer_route=self.vm.route if role=="follower" else None
        viewer_journey=None
        if isinstance(viewer_route, Route) and viewer_route is not self.published_viewer_route and not self.vm.loading and self.last_destination == self.vm.destination:
            try: viewer_journey=snapshot(viewer_route,self.vm.destination)
            except (ValueError,TypeError):
                self.status="Your route is too large to share with the host"
                self.notify()
        def work():
            if self.session!=sid or self.paused:
                raise FollowError('Sharing paused')
            link_destination=None
            if role=='host':
                if self.link_client and self.link_session and self.vm.destination:
                    link=self.link_session;destination=self.vm.destination
                    changed=(destination.latitude!=link['destination']['latitude'] or
                             destination.longitude!=link['destination']['longitude'])
                    if changed:
                        try:
                            self.link_client.call('PUT',f"/session/{link['session_id']}/destination",{
                                'latitude':destination.latitude,'longitude':destination.longitude})
                            link_destination={'latitude':destination.latitude,'longitude':destination.longitude}
                        except FollowError:
                            pass
                if fix and fix.accuracy<=50 and now-captured<=15:
                    self.client.call('PUT',f'/sessions/{sid}/location',{
                        'latitude':fix.point.latitude,'longitude':fix.point.longitude,
                        'accuracy':fix.accuracy,'captured_at':captured})
                    if self.link_client and self.link_session:
                        link=self.link_session
                        try:
                            self.link_client.call('POST','/internal/host-location',{
                                'session_id':link['session_id'],'latitude':fix.point.latitude,
                                'longitude':fix.point.longitude,'accuracy':fix.accuracy,'timestamp':captured})
                        except FollowError:
                            pass  # Retry the host mirror on the next GPS tick.
                else:
                    self.client.call('DELETE',f'/sessions/{sid}/location')
            data=self.client.call('GET',f'/sessions/{sid}')
            if viewer_journey and ((data.get('mode')=='follow_me' and data.get('location')) or data.get('destination') == viewer_journey['destination']):
                self.client.call('PUT',f'/sessions/{sid}/viewer-route',viewer_journey)
                data['_viewer_uploaded']=True
            if link_destination: data['_link_destination']=link_destination
            return data
        def complete(data):
            if self.paused: return
            if data.pop("_viewer_uploaded",False): self.published_viewer_route=viewer_route
            updated_destination=data.pop('_link_destination',None)
            if self.link_session and updated_destination:
                self.link_session['destination']=updated_destination
            self.followers=data.get('followers',[])
            self.mode=data.get("mode","meet_up")
            location=data.get('location')
            if role=='host':
                if data.get('key'): self.key=data['key']
                self.status='Sharing · '+str(sum(f['connected'] for f in self.followers))+' connected' if location else self.location_wait_reason() or 'Waiting for location upload'
            else:
                if location and 0<=self.clock()-location['updated']<=20 and location['accuracy']<=50:
                    self.target=Point(location['latitude'],location['longitude'])
                    self.target_seen=location['updated']
                else:
                    self.clear_target()
                if self.mode=='follow_me':
                    self.host_route=()
                    if not self.target:
                        if self.vm.route or self.vm.loading: self.vm.end_navigation()
                        self.vm.dynamic=True;self.vm.dynamic_target=None
                        self.last_destination=None
                        self.status='Host location is unavailable or stale; waiting for a fresh update'
                        self.notify();return
                    destination=self.target
                    self.vm.dynamic_target=destination
                    moved=self.last_destination is None or distance(self.last_destination,destination)>=30
                    fresh=self.fix and self.fix.accuracy<=50 and 0<=self.clock()-self.fix_time<=20
                    if fresh and not self.vm.loading and (not self.vm.route or moved) and self.clock()-self.last_route>=10:
                        self.last_route=self.clock();self.last_destination=destination
                        self.vm.request_route(self.fix.point,destination)
                    self.status='Following the host live location' if fresh else 'Waiting for your location to route to the host'
                    self.notify();return
                journey=data.get('journey')
                if journey:
                    if journey.get('revision') != self.host_journey_revision:
                        destination, host_route=parse_journey(journey)
                        self.host_route=host_route.points
                        self.host_journey_revision=journey.get('revision')
                    else:
                        destination=Point(**journey['destination'])
                elif data.get('destination'):
                    destination=Point(**data['destination'])
                    self.host_route=()
                else:
                    self.status='Waiting for the shared destination';self.notify();return
                self.vm.dynamic_target=destination
                if not self.vm.route and not self.vm.loading: self.vm.destination=destination
                changed=self.last_destination != destination
                if changed and (self.vm.route or self.vm.loading):
                    self.vm.end_navigation();self.vm.dynamic=True;self.vm.dynamic_target=destination
                self.status='Host route: purple. Your route: blue. Same destination.' if self.host_route else 'Shared destination connected; host route unavailable'
                if self.fix and self.fix.accuracy<=50 and 0<=self.clock()-self.fix_time<=20:
                    if not self.vm.loading and (changed or not self.vm.route) and (changed or self.clock()-self.last_route>=20):
                        self.last_route=self.clock();self.last_destination=destination
                        self.vm.request_route(self.fix.point,destination)
                else:
                    self.status='Host route available; waiting for your location to plan your route' if self.host_route else 'Waiting for your location'
            self.notify()
        self.job(work,complete)

    def close(self):
        self.stop()
        self.closed=True
        self.worker.shutdown(wait=False,cancel_futures=False)
