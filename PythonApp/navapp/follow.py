"""UI-thread controller for foreground-only sharing and dynamic routing."""
import time
from concurrent.futures import ThreadPoolExecutor
from .follow_client import FollowError
from .models import Point
from .geometry import distance


class FollowController:
    def __init__(self, client, vm, dispatch, changed, clock=time.time, store=None, pending_key='follow_pending_stop'):
        self.client,self.vm,self.dispatch,self.changed,self.clock=client,vm,dispatch,changed,clock
        self.store=store
        self.pending_key=pending_key
        self.worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix='follow')
        self.role=self.session=self.key=None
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
                    if isinstance(value,dict) and value.get('id') and terminal:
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
        if self.role or self.busy or self.pending_stop: return
        key=key.strip()
        if len(key)!=22:
            self.status='Enter the full 22-character key.';self.notify();return
        self.status='Connecting…'
        def complete(data):
            self.vm.end_navigation()
            self.vm.dynamic=True
            self.role='follower';self.session=data['id'];self.expires=data['expires_at']
            if self.store: self.store.set(self.pending_key,[self.session,self.role])
            self.status='Connected; waiting for a fresh location';self.notify()
        self.job(lambda:self.client.call('POST','/join',{'key':key}),complete,True)
        self.notify()

    def on_fix(self,fix):
        self.fix,self.fix_time=fix,self.clock()

    def clear_target(self):
        self.target=None
        if self.role=='follower' and (self.vm.route or self.vm.loading):
            self.vm.end_navigation()
            self.vm.dynamic=True
        self.last_destination=None

    def clear_local(self):
        self.clear_target()
        self.vm.dynamic=False
        self.vm.dynamic_target=None
        self.role=self.session=self.key=None
        self.followers=[]
        self.pending_revoke=None

    def stop(self):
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
        if self.role and now>=self.expires:
            self.stop();return
        if self.role=='follower' and self.target and now-self.target_seen>20:
            self.clear_target();self.status='Target location is stale; waiting…';self.notify()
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
        if self.pending_revoke and self.role=='host':
            uid=self.pending_revoke;self.pending_revoke=None
            self.revoke(uid);return
        if self.paused or not self.session: return
        sid,role=self.session,self.role
        fix=self.fix
        captured=self.fix_time
        def work():
            if self.session!=sid or self.paused:
                raise FollowError('Sharing paused')
            if role=='host':
                if fix and fix.accuracy<=50 and now-captured<=15:
                    self.client.call('PUT',f'/sessions/{sid}/location',{
                        'latitude':fix.point.latitude,'longitude':fix.point.longitude,
                        'accuracy':fix.accuracy,'captured_at':captured})
                else:
                    self.client.call('DELETE',f'/sessions/{sid}/location')
            return self.client.call('GET',f'/sessions/{sid}')
        def complete(data):
            if self.paused: return
            self.followers=data.get('followers',[])
            location=data.get('location')
            if role=='host':
                if data.get('key'): self.key=data['key']
                self.status='Sharing · '+str(sum(f['connected'] for f in self.followers))+' connected' if location else 'Waiting for accurate GPS'
            elif location and 0<=self.clock()-location['updated']<=20 and location['accuracy']<=50:
                self.target=Point(location['latitude'],location['longitude'])
                self.target_seen=location['updated']
                self.vm.dynamic_target=self.target
                self.status='Following · connected'
                if self.fix and self.fix.accuracy<=50 and self.clock()-self.fix_time<=20:
                    moved=self.last_destination is None or distance(self.last_destination,self.target)>=max(30,location['accuracy'])
                    if not self.vm.loading and (not self.vm.route or moved) and self.clock()-self.last_route>=20:
                        self.last_route=self.clock();self.last_destination=self.target
                        self.vm.request_route(self.fix.point,self.target)
                else:
                    self.status='Connected · waiting for your GPS'
            else:
                self.clear_target();self.status='Waiting for host location'
            self.notify()
        self.job(work,complete)

    def close(self):
        self.stop()
        self.closed=True
        self.worker.shutdown(wait=False,cancel_futures=False)
