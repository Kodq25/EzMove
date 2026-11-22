import sys
import types
import unittest
from unittest.mock import patch

from navapp.android_location import create_backend


class LocationAdapterTests(unittest.TestCase):
    def test_batched_fixes_and_missing_sensor_fields(self):
        class BaseListener:
            def __init__(self, root):
                self.root = root

        class BaseGPS:
            def _configure(self):
                pass

        class Location:
            def getLatitude(self): return 4.9
            def getLongitude(self): return -1.75
            def hasAccuracy(self): return False
            def hasBearing(self): return False
            def hasSpeed(self): return False

        class Batch:
            def size(self): return 2
            def get(self, index): return Location()

        modules = {
            'jnius': types.SimpleNamespace(java_method=lambda *a, **k: lambda f: f),
            'plyer.platforms.android.gps': types.SimpleNamespace(
                AndroidGPS=BaseGPS, _LocationListener=BaseListener),
        }
        with patch.dict(sys.modules, modules):
            backend = create_backend()
            fixes = []
            backend.on_location = lambda **values: fixes.append(values)
            backend._configure()
            backend._location_listener.onLocationBatch(Batch())
        self.assertEqual(len(fixes), 2)
        self.assertEqual(fixes[0]['lat'], 4.9)
        self.assertEqual(fixes[0]['accuracy'], 10000)
        self.assertNotIn('bearing', fixes[0])
        self.assertNotIn('speed', fixes[0])


if __name__ == '__main__':
    unittest.main()
