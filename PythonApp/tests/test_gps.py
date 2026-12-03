import sys
import types
import unittest
from unittest.mock import Mock, patch

from navapp.gps import AndroidGPS


class GPSCase(unittest.TestCase):
    def setUp(self):
        self.callbacks = []
        self.location, self.status = Mock(), Mock()
        self.adapter = AndroidGPS(self.callbacks.append, self.location, self.status)
        self.gps = Mock()
        self.permissions = types.ModuleType("android.permissions")
        self.permissions.Permission = types.SimpleNamespace(ACCESS_FINE_LOCATION="fine", ACCESS_COARSE_LOCATION="coarse")
        self.permissions.check_permission = Mock(return_value=False)
        self.permissions.request_permissions = Mock()
        self.modules = patch.dict(sys.modules, {
            "kivy": types.ModuleType("kivy"),
            "kivy.utils": types.SimpleNamespace(platform="android"),
            "android": types.ModuleType("android"),
            "android.permissions": self.permissions,
            "navapp.android_location": types.SimpleNamespace(create_backend=lambda: self.gps),
        })
        self.modules.start()

    def tearDown(self):
        self.modules.stop()

    def test_permission_denial_does_not_start_gps(self):
        self.adapter.start()
        callback = self.permissions.request_permissions.call_args.args[1]
        callback(["fine", "coarse"], [False, True])
        self.callbacks.pop()()
        self.gps.start.assert_not_called()
        self.assertIn("Precise", self.status.call_args.args[0])

    def test_permission_grant_after_pause_does_not_start_gps(self):
        self.adapter.start()
        callback = self.permissions.request_permissions.call_args.args[1]
        self.adapter.stop()
        callback(["fine", "coarse"], [True, True])
        self.callbacks.pop()()
        self.gps.start.assert_not_called()

    def test_start_is_idempotent_and_callbacks_are_dispatched(self):
        self.permissions.check_permission.return_value = True
        self.adapter.start()
        self.adapter.start()
        self.gps.start.assert_called_once_with(minTime=2000, minDistance=0)
        self.adapter._location(lat=5, lon=-1, accuracy=10)
        self.location.assert_not_called()
        self.callbacks.pop()()
        self.location.assert_called_once()
        self.adapter._location(lat=5, lon=-1, accuracy=10)
        self.adapter.stop()
        self.callbacks.pop()()
        self.location.assert_called_once()
        self.gps.stop.assert_called_once()

    def test_invalid_fix_is_discarded(self):
        self.adapter._location(lat="nan", lon=0)
        self.assertEqual([], self.callbacks)


if __name__ == "__main__":
    unittest.main()
