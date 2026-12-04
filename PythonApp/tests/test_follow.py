import time
import unittest
from unittest.mock import Mock
from concurrent.futures import Future
from navapp.follow import FollowController
from navapp.follow_errors import FollowError
from navapp.models import Point,Fix,Route
from navapp.viewmodel import MapViewModel
from navapp.shared_journey import snapshot

class FollowControllerTests(unittest.TestCase):
    def setUp(self):
        self.now=1000;self.queue=[];self.vm=Mock();self.client=Mock()
        self.vm.route=None;self.vm.loading=False;self.vm.dynamic=False
        self.c=FollowController(self.client,self.vm,self.queue.append,lambda:None,clock=lambda:self.now)
        self.addCleanup(self.cleanup)
    def cleanup(self):
        self.c.closed=True;self.c.worker.shutdown(wait=True)
    def drain(self):
        end=time.monotonic()+2
        while self.c.busy and time.monotonic()<end:
            if self.queue: self.queue.pop(0)()
            else: time.sleep(.005)
        self.assertFalse(self.c.busy)
    def following(self):
        self.c.role='follower';self.c.session='session';self.c.expires=2000
        self.c.on_fix(Fix(Point(5,-1),accuracy=5));self.vm.dynamic=True
    def response(self,lat=5.001):
        self.client.call.return_value={'location':{'latitude':lat,'longitude':-1,'accuracy':5,'updated':self.now},'followers':[], 'destination':{'latitude':5.01,'longitude':-1}}
    def test_moves_throttled(self):
        self.following();self.response();self.c.tick();self.drain()
        self.vm.request_route.assert_called_once_with(Point(5,-1),Point(5.01,-1))
        self.vm.route=object();self.now+=5;self.response(5.002)
        self.c.tick();self.drain();self.assertEqual(self.vm.request_route.call_count,1)
        self.now+=20;self.c.on_fix(Fix(Point(5.0002,-1),accuracy=5));self.response(5.002)
        self.c.tick();self.drain()
        self.assertEqual(self.vm.request_route.call_count,1) # host movement does not change the meeting point
    def test_disconnect_clears_stale_target(self):
        self.following();self.response();self.c.tick();self.drain()
        self.vm.route=object();self.now+=21;self.client.call.side_effect=FollowError('Offline')
        self.c.tick();self.drain();self.assertIsNone(self.c.target);self.vm.end_navigation.assert_not_called() # keep viewer route when host GPS is stale
    def test_stop(self):
        self.following();self.c.target=Point(5,-1);self.client.call.return_value={}
        self.c.stop();self.drain();self.assertIsNone(self.c.role);self.assertIsNone(self.c.target)
        self.client.call.assert_called_with('DELETE','/sessions/session/membership')
    def test_inaccurate_fix_not_shared(self):
        self.c.role='host';self.c.session='session';self.c.expires=2000
        self.c.on_fix(Fix(Point(5,-1),accuracy=100));self.client.call.return_value={}
        self.c.tick();self.drain()
        self.assertEqual(self.client.call.call_args_list[0].args,('DELETE','/sessions/session/location'))
    def test_pause(self):
        self.following();self.c.pause();self.c.tick();self.client.call.assert_not_called()
    def test_revoke_during_poll_is_queued(self):
        self.c.role='host';self.c.session='session';self.c.expires=2000;self.c.busy=True
        self.c.revoke('follower')
        self.assertEqual(self.c.pending_revoke,'follower')
        self.c.busy=False;self.client.call.return_value={'key':'replacement'}
        self.c.tick();self.drain()
        self.client.call.assert_called_with('DELETE','/sessions/session/followers/follower')
        self.assertEqual(self.c.key,'replacement')

    def test_stop_during_creation(self):
        import threading
        started=threading.Event();release=threading.Event()
        def call(method,path,body=None):
            if method=='POST':
                started.set();release.wait(2);return {'id':'new','key':'secret','expires_at':2000}
            return {}
        self.client.call.side_effect=call
        self.c.generate();self.assertTrue(started.wait(1));self.c.stop();release.set();self.drain()
        self.assertIsNone(self.c.role);self.client.call.assert_called_with('DELETE','/sessions/new')

    def test_private_link_join_extracts_secret(self):
        self.client.call.return_value={'id':'host','expires_at':2000}
        self.c.join('https://ezmove-web.vercel.app/join#'+'a'*22);self.drain()
        self.client.call.assert_called_once_with('POST','/join',{'key':'a'*22})
        self.assertEqual(self.c.role,'follower')

    def test_legacy_link_still_accepted(self):
        self.client.call.return_value={'id':'host','expires_at':2000}
        self.c.join('https://ezmovegh.vercel.app/join#'+'a'*22);self.drain()
        self.client.call.assert_called_once_with('POST','/join',{'key':'a'*22})

    def test_follow_me_host_needs_location_but_not_route(self):
        self.c.link_client=Mock();self.c.link_client.call.return_value={
            'session_id':'host','key':'k','link':'https://example.com','expires_at':2000}
        self.vm.route=None;self.vm.destination=None;self.vm.session_id=None
        self.c.generate_link(15,'follow_me');self.c.link_client.call.assert_not_called()
        self.c.on_fix(Fix(Point(5,-1),5));self.c.generate_link(15,'follow_me');self.drain()
        args=self.c.link_client.call.call_args_list[0].args
        self.assertEqual(args[2]['mode'],'follow_me');self.assertNotIn('journey',args[2])
        self.assertIsNotNone(self.c.link_session)

    def test_follow_me_moves_target_and_throttles_routing(self):
        self.following();self.vm.destination=None
        def update(lat):
            self.client.call.return_value={'mode':'follow_me','location':{'latitude':lat,'longitude':-1,'updated':self.now,'accuracy':5}}
            self.c.tick();self.drain()
        update(5.001);self.vm.request_route.assert_called_once_with(Point(5,-1),Point(5.001,-1))
        self.vm.route=object();self.now+=5;update(5.002)
        self.assertEqual(self.vm.request_route.call_count,1)
        self.now+=6;update(5.002)
        self.vm.request_route.assert_called_with(Point(5,-1),Point(5.002,-1))
        self.now+=5;self.client.call.return_value={'mode':'follow_me','location':None}
        self.c.tick();self.drain();self.vm.end_navigation.assert_called_once()
        self.assertIsNone(self.vm.dynamic_target);self.assertEqual(self.c.session,'session')

    def test_reject_pin(self):
        self.c.join('0123')
        self.client.call.assert_not_called()
        self.assertIn('private sharing link',self.c.status)

    def test_link_upload_clears_waiting_status(self):
        self.c.link_client=Mock();self.c.link_client.call.return_value={}
        self.vm.route=Route((Point(5,-1),Point(5.01,-1)),1000,120);self.vm.session_id='route';self.vm.destination=Point(5,-1)
        self.c.shared_route_object=self.vm.route
        self.c.link_session={'session_id':'abc','expires_at':2000,'destination':{'latitude':5,'longitude':-1}}
        self.c.on_fix(Fix(Point(5,-1),accuracy=100));self.c.tick()
        self.assertIn('accuracy',self.c.status)
        self.drain()
        self.c.link_client.call.assert_called_with('GET','/sessions/abc')
        self.c.on_fix(Fix(Point(5,-1),accuracy=5));self.c.tick();self.drain()
        self.assertIn('Sharing live location',self.c.status)
        self.now+=16;self.c.tick()
        self.assertIn('out of date',self.c.status)


    def test_generate_without_route_explains_next_step(self):
        self.c.link_client=Mock()
        self.c.generate_link(30)
        self.assertIn('Start route',self.c.status)
        self.c.link_client.call.assert_not_called()

    def test_generate_during_pending_stop_explains_wait(self):
        self.c.link_client=Mock();self.c.pending_link_stop='previous'
        self.c.generate_link(30)
        self.assertIn('previous session',self.c.status)
        self.c.link_client.call.assert_not_called()


    def test_host_route_without_viewer_gps(self):
        self.following();self.c.fix=None
        host_route=Route((Point(5,-1),Point(5.01,-1)),1000,120)
        self.client.call.return_value={'location':None,'journey':snapshot(host_route,Point(5.01,-1))}
        self.c.tick();self.drain()
        self.assertEqual(self.c.host_route,host_route.points)
        self.vm.request_route.assert_not_called()
        self.assertIn('waiting for your location',self.c.status)

    def test_destination_change_updates_viewer_route(self):
        self.following();self.response();self.c.tick();self.drain()
        self.vm.route=object();self.now+=5
        self.client.call.return_value={'location':None,'destination':{'latitude':5.02,'longitude':-1}}
        self.c.tick();self.drain()
        self.vm.request_route.assert_called_with(Point(5,-1),Point(5.02,-1))
        self.assertEqual(self.vm.dynamic_target,Point(5.02,-1))

    def test_host_reroute_uploads_geometry_without_movement(self):
        self.c.link_client=Mock();self.c.link_client.call.return_value={}
        self.vm.route=Route((Point(5,-1),Point(5.001,-1.001),Point(5.01,-1)),1500,180)
        self.vm.session_id='route';self.vm.destination=Point(5.01,-1)
        self.c.link_session={'session_id':'host','expires_at':2000,'destination':{'latitude':5.01,'longitude':-1}}
        self.c.tick();self.drain()
        args=self.c.link_client.call.call_args_list[0].args
        self.assertEqual(args[:2],('PUT','/session/host/journey'))
        self.assertEqual(args[2]['points'][1],[5.001,-1.001])
        self.c.link_client.call.reset_mock();self.c.tick();self.c.link_client.call.assert_not_called()


    def test_viewer_publishes_route_once(self):
        self.following();self.response()
        self.vm.destination=Point(5.01,-1);self.c.last_destination=self.vm.destination
        self.vm.route=Route((Point(5,-1),self.vm.destination),1000,120)
        self.c.tick();self.drain()
        self.assertEqual(self.client.call.call_args.args[:2],('PUT','/sessions/session/viewer-route'))
        self.client.call.reset_mock();self.now+=5;self.c.tick();self.drain()
        self.client.call.assert_called_once_with('GET','/sessions/session')

    def test_automatic_arrival_keeps_sharing_until_selected_expiry(self):
        self.c.link_client=Mock();self.c.link_client.call.return_value={'followers':[]}
        self.vm.route=None;self.vm.destination=None;self.vm.session_id=None
        self.vm.last_end_status='completed'
        self.c.link_session={'session_id':'host','expires_at':2000,'destination':{'latitude':5.01,'longitude':-1}}
        self.c.tick();self.drain()
        self.assertIsNotNone(self.c.link_session)
        self.c.link_client.call.assert_called_with('GET','/sessions/host')
        self.now=2001;self.c.tick();self.drain()
        self.assertIsNone(self.c.link_session)
        self.c.link_client.call.assert_called_with('DELETE','/session/host')

    def test_follow_me_stale_target_pauses_even_during_network_request(self):
        self.following();self.c.mode='follow_me'
        self.c.target=Point(5.01,-1);self.c.target_seen=self.now-21
        self.vm.route=object();self.c.busy=True
        self.c.tick()
        self.vm.end_navigation.assert_called_once()
        self.assertIsNone(self.vm.dynamic_target)
        self.assertIsNone(self.c.target)
        self.assertEqual(self.c.role,'follower')
        self.c.busy=False

    def test_host_filters_disconnected_and_old_destination_routes(self):
        self.vm.destination=Point(5.01,-1)
        route=Route((Point(5,-1),self.vm.destination),1000,120)
        journey=snapshot(route,self.vm.destination)
        self.c.receive_viewer_routes([{'id':'viewer','connected':True,'journey':journey},
            {'id':'stale','connected':False,'journey':journey},
            {'id':'wrong','connected':True,'journey':snapshot(route,Point(6,-1))}])
        self.assertEqual(self.c.viewer_routes,{'viewer':route.points})
        cached=self.c.viewer_routes['viewer']
        self.c.receive_viewer_routes([{'id':'viewer','connected':True,'journey':journey}])
        self.assertIs(self.c.viewer_routes['viewer'],cached)
        self.c.receive_viewer_routes([]);self.assertEqual(self.c.viewer_routes,{})


class DynamicRouteTests(unittest.TestCase):
    def test_dynamic_route_not_persisted(self):
        store=Mock();store.device={};vm=MapViewModel(store,Mock(),Mock(),lambda fn:fn());self.addCleanup(vm.close)
        vm.dynamic=True;future=Future();future.set_result((Point(5.001,-1),Route((Point(5,-1),Point(5.001,-1)),100,20)))
        vm._complete(0,Point(5,-1),None,False,future)
        self.assertIsNotNone(vm.route);store.save_route.assert_not_called()
        vm.update_location(Fix(Point(5,-1),accuracy=5))
        store.record_fix.assert_not_called();store.record_query.assert_not_called()
