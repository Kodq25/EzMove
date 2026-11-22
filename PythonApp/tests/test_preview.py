import unittest
from concurrent.futures import Future
from unittest.mock import Mock
from navapp.models import Point, Fix, Route
from navapp.storage import Store
from navapp.viewmodel import MapViewModel

class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(':memory:')
        self.vm = MapViewModel(self.store,Mock(),Mock(),lambda f:f())
        self.vm.location = Fix(Point(0,0),5)
    def tearDown(self):
        self.vm.close()
        self.store.close()
    def preview(self):
        result=Future()
        result.set_result((Point(0,.01),Route((Point(0,0),Point(0,.01)),1100,120)))
        self.vm._complete(0,Point(0,0),'Destination',False,result,True)
    def test_preview_does_not_start_or_upload_session(self):
        self.preview()
        self.assertTrue(self.vm.preview)
        self.assertIsNone(self.store.device['activeSessionId'])
        self.assertFalse(any(p.startswith('routes/') for p,_,_ in self.store.pending()))
        self.vm.start_navigation()
        self.assertFalse(self.vm.preview)
        self.assertEqual(self.store.device['activeSessionId'],self.vm.session_id)
        self.vm.start_navigation()
        self.assertEqual(self.store.device['activeSessionId'],self.vm.session_id)
    def test_cancel_preview_has_no_active_session(self):
        self.preview()
        self.vm.end_navigation()
        self.assertIsNone(self.vm.route)
        self.assertFalse(self.vm.preview)
        self.assertIsNone(self.store.device['activeSessionId'])
