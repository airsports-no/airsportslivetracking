"""
The corridor warnings when a task is made from a route: only for a route that has a corridor. A task without one (the
precision tasks 2.A1 to 2.A7, poker, landing) draws no corridor, so its sharp turns and curve points warn of nothing.
"""

from django.test import TestCase

from display.calculators.tests.flight_simulator import precision_route_geojson
from display.models import EditableRoute, Route

# A turn of 175 degrees at TP1 onto a 1000 m leg: the miter of a 1 NM corridor is longer than both legs around TP1
SHARP_TURN = precision_route_geojson(legs=((90.0, 6000.0), (265.0, 1000.0), (90.0, 6000.0)))


class TestCorridorWarnings(TestCase):
    def test_a_route_with_a_corridor_is_warned_of_its_sharp_turns(self):
        editable_route = EditableRoute(name="Sharp", route=SHARP_TURN)
        route = Route(name="Sharp", corridor_polygon=[{"lat": 60.0, "lng": 11.0}])
        warnings = editable_route.get_corridor_warnings(route, corridor_width=1.0)
        self.assertTrue(warnings)
        self.assertTrue(all("sharp turn" in warning for warning in warnings), warnings)
        self.assertEqual(warnings, editable_route.get_validation_errors(corridor_width=1.0))

    def test_a_route_without_a_corridor_is_not_warned(self):
        editable_route = EditableRoute(name="Sharp", route=SHARP_TURN)
        self.assertEqual(editable_route.get_corridor_warnings(Route(name="Sharp", corridor_polygon=[]), 1.0), [])
        self.assertEqual(editable_route.get_corridor_warnings(Route(name="Sharp"), None), [])
