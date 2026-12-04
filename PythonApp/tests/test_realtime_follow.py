import unittest
from unittest.mock import Mock, patch
from navapp.realtime_follow import RealtimeFollowClient
from navapp.follow_errors import FollowError

class RealtimeTransportTests(unittest.TestCase):
    def client(self):
        return RealtimeFollowClient('https://test.firebaseio.com', Mock(uid='host', token='token'), clock=lambda:1000)
    def test_rejects_nonfirebase_urls(self):
        for url in ('http://test.firebaseio.com','https://test.firebaseio.com.evil.test','https://user@test.firebaseio.com','https://test.firebaseio.com/path'):
            with self.assertRaises(ValueError): RealtimeFollowClient(url, Mock())
    def test_consent_and_key_validation(self):
        client=self.client(); client.request=Mock()
        with self.assertRaises(FollowError):client.call('POST','/sessions',{'consent':False})
        with self.assertRaises(FollowError):client.call('POST','/join',{'key':'../bad'})
        client.request.assert_not_called()
    def test_create_failure_rolls_back(self):
        client=self.client(); client.request=Mock(side_effect=[None,None,FollowError('offline'),None])
        with self.assertRaises(FollowError):client.call('POST','/sessions',{'consent':True,'minutes':30})
        self.assertEqual(client.request.call_args.args,('DELETE','sessions/host'))
    def test_stale_denial_keeps_membership(self):
        client=self.client(); client.auth.uid='guest'
        meta={'expires':1100000}
        client.request=Mock(side_effect=[meta,None,FollowError('stale',403),meta,None,None])
        result=client.call('GET','/sessions/host')
        self.assertIsNone(result['location'])
    def test_revoke_between_reads_is_terminal(self):
        client=self.client(); client.auth.uid='guest'
        client.request=Mock(side_effect=[{'expires':1100000},None,FollowError('denied',403),FollowError('revoked',403)])
        with self.assertRaises(FollowError):client.call('GET','/sessions/host')
    def test_stale_fix_not_sent(self):
        client=self.client(); client.request=Mock()
        with self.assertRaises(FollowError):client.call('PUT','/sessions/host/location',{'captured_at':900})
        client.request.assert_not_called()

    def test_private_link_creation_uses_database(self):
        client=self.client();client.request=Mock(return_value=None)
        result=client.call('POST','/link',{'minutes':30,'destination':{'latitude':5,'longitude':-1}})
        self.assertRegex(result['key'],r'^[A-Za-z0-9_-]{22}$')
        self.assertEqual(result['link'],'https://ezmove-web.vercel.app/join#'+result['key'])
        saved=client.request.call_args_list[1].args[2]
        self.assertEqual(saved['destination'],{'latitude':5,'longitude':-1})

    def test_private_link_join_uses_invitation(self):
        client=self.client();client.auth.uid='guest'
        client.request=Mock(side_effect=[{'host':'host','expires':2000000},None])
        result=client.call('POST','/join',{'key':'a'*22})
        self.assertEqual(result['id'],'host')
        self.assertEqual(client.request.call_args.args[1],'sessions/host/members/guest')

    def test_follow_me_creation_initial_location_and_mode(self):
        client=self.client();client.request=Mock(return_value=None)
        client.call('POST','/link',{'mode':'follow_me','minutes':15,'location':{'latitude':5,'longitude':-1,'accuracy':5,'captured_at':1000}})
        saved=client.request.call_args_list[1].args[2]
        self.assertEqual(saved['meta']['mode'],'follow_me');self.assertEqual(saved['location']['updated'],1000000)
        self.assertNotIn('destination',saved)

    def test_follow_me_rejects_missing_location(self):
        client=self.client();client.request=Mock()
        with self.assertRaises(FollowError):client.call('POST','/link',{'mode':'follow_me','minutes':15})
        client.request.assert_not_called()
