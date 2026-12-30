import datetime
from collections import deque
from types import SimpleNamespace
from unittest import TestCase

from display.calculators.positions_and_gates import Gate


def _pos(lat, lon):
    return SimpleNamespace(latitude=lat, longitude=lon)


def _make_gate(gate_heading: float) -> Gate:
    # Bypasses Gate.__init__ (which needs a full Waypoint) - is_passed_in_correct_direction_track
    # and its helper only ever read self.gate_heading.
    gate = Gate.__new__(Gate)
    gate.gate_heading = gate_heading
    return gate


class TestGateDirectionFromTrack(TestCase):
    """
    Regression tests for issue #801: is_passed_in_correct_direction_track used to compute a
    naive bearing_between(track[-2], track[-1]) - unreliable when those two positions are
    near-duplicates, which could wrongly accept or reject a genuine gate crossing. It now goes
    through travel_bearing_from_track, which walks back for a real baseline.

    Tracks are built as collections.deque, not list: the live orchestrator's own track
    (Orchestrator.track) is a bounded deque, which supports negative indexing but NOT slicing.
    """

    def test_insufficient_track_is_not_confirmed(self):
        gate = _make_gate(gate_heading=90.0)
        self.assertFalse(gate.is_passed_in_correct_direction_track(deque([_pos(60.0, 11.0)])))
        self.assertFalse(gate.is_passed_in_correct_direction_track(deque()))

    def test_normal_well_separated_track_confirms_correct_direction(self):
        gate = _make_gate(gate_heading=90.0)  # expects an eastward crossing
        track = deque([_pos(60.0, 11.00), _pos(60.0, 11.01)])
        self.assertTrue(gate.is_passed_in_correct_direction_track(track))

    def test_normal_well_separated_track_rejects_wrong_direction(self):
        gate = _make_gate(gate_heading=90.0)  # expects an eastward crossing
        track = deque([_pos(60.0, 11.01), _pos(60.0, 11.00)])  # travelling west
        self.assertFalse(gate.is_passed_in_correct_direction_track(track))

    def test_near_duplicate_final_position_does_not_flip_the_direction_verdict(self):
        # The final position is a near-duplicate of the one before it (~1m away) whose own
        # point-to-point bearing would be unreliable. Walking back to the real point[0]->point[1]
        # baseline (~1.1km, genuinely eastward) preserves the correct "passed eastward" verdict.
        gate = _make_gate(gate_heading=90.0)
        track = deque(
            [
                _pos(60.0, 11.00),
                _pos(60.0, 11.01),
                _pos(60.0, 11.0100001),
            ]
        )
        self.assertTrue(gate.is_passed_in_correct_direction_track(track))

    def test_entirely_bunched_track_is_not_confirmed(self):
        # No pair in the track is separated by a real baseline (e.g. the aircraft is
        # essentially stationary right at the gate) - direction can't be reliably determined.
        gate = _make_gate(gate_heading=90.0)
        track = deque([_pos(60.0, 11.00), _pos(60.0000001, 11.0000001)])
        self.assertFalse(gate.is_passed_in_correct_direction_track(track))


def _fix(x, y, second):
    return SimpleNamespace(
        projected_x=x, projected_y=y, time=datetime.datetime(2026, 1, 1, 10, 0, second, tzinfo=datetime.timezone.utc)
    )


def _overflight_gate(radius: float = 926.0) -> Gate:
    # Bypasses Gate.__init__: get_overflight_time only reads the projected centre and the half width.
    gate = Gate.__new__(Gate)
    gate.name = "TP 1"
    gate.center_x, gate.center_y, gate.gate_radius = 0.0, 0.0, radius
    return gate


class TestGateOverflight(TestCase):
    """2.B2: a gate is flown when the track passes within its half width, at the closest approach, from any direction.
    The track is a deque, as Orchestrator.track is."""

    def first_overflight(self, gate, fixes):
        track = deque()
        for fix in fixes:
            track.append(fix)
            if (passing_time := gate.get_overflight_time(track)) is not None:
                return passing_time
        return None

    def test_a_straight_pass_is_timed_at_the_foot_of_the_perpendicular(self):
        fixes = [_fix(-150, 500, 0), _fix(-50, 500, 1), _fix(50, 500, 2), _fix(150, 500, 3)]
        self.assertEqual(self.first_overflight(_overflight_gate(), fixes), fixes[1].time.replace(second=2))

    def test_a_pass_outside_the_half_width_does_not_count(self):
        fixes = [_fix(-150, 1000, 0), _fix(-50, 1000, 1), _fix(50, 1000, 2), _fix(150, 1000, 3)]
        self.assertIsNone(self.first_overflight(_overflight_gate(), fixes))

    def test_a_foot_on_a_position_waits_for_the_track_to_go_away(self):
        """The foot on the segment to (0, 850) is that position itself, but the track then turns towards the centre:
        the closest approach is later, at (0, 750), where it turns away."""
        fixes = [_fix(-100, 850, 0), _fix(-50, 850, 1), _fix(0, 850, 2), _fix(0, 800, 3)]
        self.assertIsNone(self.first_overflight(_overflight_gate(), fixes))
        fixes += [_fix(0, 750, 4), _fix(50, 750, 5)]
        self.assertEqual(self.first_overflight(_overflight_gate(), fixes), fixes[4].time)

    def test_a_sharp_turn_at_the_point_is_timed_at_the_turn(self):
        fixes = [_fix(-200, 0, 0), _fix(-100, 0, 1), _fix(0, 0, 2), _fix(-100, 10, 3)]
        self.assertEqual(self.first_overflight(_overflight_gate(), fixes), fixes[2].time)
