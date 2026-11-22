import json
import unittest
from math import sqrt
from navapp.heading import smooth_heading, vector_heading, magnetic_heading, bearing
from navapp.models import Point
from navapp.migration import import_legacy
from navapp.storage import Store
from navapp.compass import Compass
from unittest.mock import Mock


class RemainingTests(unittest.TestCase):
    def test_compass_pause_unregisters_each_sensor_and_invalidates_callbacks(self):
        compass = Compass(lambda fn: fn(), Mock())
        manager, listener, thread = Mock(), object(), Mock()
        sources = [object(), object()]
        compass.manager, compass.listener, compass.thread = manager, listener, thread
        compass.sources, compass.running = sources, True
        generation = compass.generation
        compass.stop()
        self.assertFalse(compass.running)
        self.assertGreater(compass.generation, generation)
        self.assertEqual(manager.unregisterListener.call_args_list,
                         [((listener, source),) for source in sources])
        thread.quitSafely.assert_called_once()
        compass.stop()
        self.assertEqual(manager.unregisterListener.call_count, 2)
        self.assertIsNone(compass.listener)

    def test_heading_wrap_and_sensor_axes(self):
        self.assertAlmostEqual(smooth_heading(359, 1, .5), 0)
        self.assertAlmostEqual(vector_heading([0, 0, 0, 1]), 0)
        self.assertAlmostEqual(vector_heading([0, 0, -sqrt(.5), sqrt(.5)]), 90)
        self.assertAlmostEqual(magnetic_heading([0, 0, 9.8], [0, 1, 0]), 0)
        self.assertIsNone(magnetic_heading([0, 0, 0], [0, 0, 0]))
        self.assertAlmostEqual(bearing(Point(0, 0), Point(0, 1)), 90)

    def test_import_idempotence_and_atomic_validation(self):
        store = Store(':memory:')
        self.addCleanup(store.close)
        data = {'format': 'navapp-java-v1', 'settings': {'auto_reroute': False},
                'history': [{'query': 'Takoradi', 'timestampMs': 1700000000000}]}
        for _ in range(2):
            import_legacy(store, json.dumps(data))
        self.assertEqual(store.history(), ['Takoradi'])
        self.assertFalse(store.get('auto_reroute'))
        store.set('auto_reroute', True)
        import_legacy(store, json.dumps(data))
        self.assertTrue(store.get('auto_reroute'))
        data['history'] += [{'query': 'New', 'timestampMs': 1700000000001}, {'query': '', 'timestampMs': 0}]
        with self.assertRaises(ValueError):
            import_legacy(store, json.dumps(data))
        self.assertEqual(store.history(), ['Takoradi'])
