import unittest
from unittest.mock import Mock, patch
from navapp.realtime_follow import RealtimeFollowClient
from navapp.follow_client import FollowError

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
        client.request=Mock(side_effect=[meta,None,FollowError('stale',403),meta])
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
