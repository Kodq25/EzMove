import unittest
from unittest.mock import Mock, patch
from urllib.error import URLError
from navapp.follow_client import FollowClient, FollowError

class TransportTests(unittest.TestCase):
    def response(self, content):
        response=Mock(); response.read.return_value=content
        response.__enter__=Mock(return_value=response); response.__exit__=Mock(return_value=False)
        return response
    @patch('navapp.follow_client.urlopen')
    def test_wake_before_create_without_retrying_mutation(self, open_url):
        open_url.side_effect=[self.response(b'{"status":"ok"}'),URLError('timeout')]
        client=FollowClient('https://example.com',Mock(token='test'))
        with self.assertRaises(FollowError):client.call('POST','/sessions',{'consent':True})
        self.assertEqual(open_url.call_count,2)
        self.assertEqual(open_url.call_args_list[0].kwargs['timeout'],90)
        self.assertEqual(open_url.call_args_list[1].kwargs['timeout'],8)
    @patch('navapp.follow_client.urlopen')
    def test_failed_wake_does_not_create_session(self, open_url):
        open_url.side_effect=URLError('offline')
        auth=Mock(); client=FollowClient('https://example.com',auth)
        with self.assertRaises(FollowError):client.call('POST','/sessions',{})
        auth.authenticate.assert_not_called(); self.assertEqual(open_url.call_count,1)
    @patch('navapp.follow_client.urlopen')
    def test_poll_remains_short(self, open_url):
        open_url.return_value=self.response(b'{}')
        client=FollowClient('https://example.com',Mock(token='test'))
        client.call('GET','/sessions/test')
        self.assertEqual(open_url.call_count,1)
        self.assertEqual(open_url.call_args.kwargs['timeout'],8)
