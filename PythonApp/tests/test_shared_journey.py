import unittest
from navapp.models import Point, Route
from navapp.shared_journey import snapshot, parse

class SharedJourneyTests(unittest.TestCase):
    def test_geometry_and_destination_round_trip(self):
        route=Route((Point(5,-1),Point(5.01,-1.01)),1000,120)
        value=snapshot(route,Point(5.01,-1.01))
        self.assertEqual(parse(value),(Point(5.01,-1.01),route))
        changed=Route((Point(5,-1),Point(5.005,-1.02),Point(5.01,-1.01)),1400,180)
        self.assertNotEqual(value['revision'],snapshot(changed,Point(5.01,-1.01))['revision'])
    def test_invalid_route_rejected(self):
        value=snapshot(Route((Point(5,-1),Point(5.01,-1)),1000,120),Point(5.01,-1))
        value['points'][0]=[100,0]
        with self.assertRaises(ValueError):parse(value)
