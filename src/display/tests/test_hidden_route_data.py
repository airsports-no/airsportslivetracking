"""
Hidden route data (secret and unknown-leg gates of a task that keeps them hidden) stays on the server: the public
payloads leave it out for everybody alike, organisers included (they are cached by the CDN), and organisers get it from
the same endpoints with ?organiser_view=true. Tracker device ids are only in the organiser's view.
"""

import datetime
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from guardian.shortcuts import assign_perm
from rest_framework.test import APIClient

import websocket_channels
from display.default_scorecards.create_scorecards import create_scorecards
from display.models import (
    Aeroplane,
    Contest,
    Contestant,
    ContestTeam,
    Crew,
    EditableRoute,
    NavigationTask,
    Person,
    Scorecard,
    Team,
)
from display.serialisers import CONTESTANT_FIELDS, ContestantSerialiser
from display.services.hidden_route_data import (
    organiser_view_requested,
    public_catalogue_targets,
    public_playing_cards,
    public_compiled_payload,
    public_track_fields,
    public_waypoints,
    visible_route_waypoints,
)
from display.utilities.coordinate_utilities import calculate_bearing, calculate_distance_lat_lon, extend_line
from display.utilities.route_building_utilities import build_waypoint, calculate_and_update_legs
from utilities.mock_utilities import TraccarMock
from websocket_channels import serialize_contestant

START = datetime.datetime(2026, 8, 1, 9, 0, tzinfo=datetime.timezone.utc)
DEVICE_ID = "device-id-not-for-the-public"
# The secret gates of display/tests/NM.csv
SECRETS = ("SC 1/1", "SC 2/1", "SC 3/1")


def task(display_secrets=False):
    return SimpleNamespace(display_secrets=display_secrets)


class PublicProjectionTest(SimpleTestCase):
    def test_a_hidden_gates_card_loses_its_gate_and_time_in_either_shape(self):
        cards = [
            {"waypoint": "SC 1/1", "suit": "h", "rank": "K", "time": "2026-08-01T09:40:00+00:00"},
            {"gate": "SP", "card": "As", "time": "2026-08-01T09:30:00+00:00"},
        ]
        public = public_playing_cards(cards, {"SC 1/1"})
        self.assertEqual(public[0], {"waypoint": None, "suit": "h", "rank": "K", "time": None})
        self.assertEqual(public[1], cards[1])
        self.assertIs(public_playing_cards(cards, set()), cards)

    def test_a_visible_waypoint_next_to_a_hidden_one_gets_the_leg_to_its_visible_neighbour(self):
        waypoints = [
            {
                "name": "SP",
                "type": "sp",
                "latitude": 60.0,
                "longitude": 11.0,
                "distance_next": 1.0,
                "bearing_next": 1.0,
            },
            {"name": "SC1", "type": "secret", "latitude": 60.01, "longitude": 11.0},
            {"name": "TP1", "type": "tp", "latitude": 60.02, "longitude": 11.0, "distance_previous": 1.0},
        ]
        visible = public_waypoints(waypoints, {"SC1"})
        self.assertEqual([item["name"] for item in visible], ["SP", "TP1"])
        self.assertAlmostEqual(visible[0]["distance_next"], visible[1]["distance_previous"])
        self.assertGreater(visible[0]["distance_next"], 2000)
        self.assertAlmostEqual(visible[0]["bearing_next"], 0, places=3)
        self.assertEqual(waypoints[0]["distance_next"], 1.0, "the input is not changed")

    def test_the_compiled_route_loses_hidden_gates_wherever_they_are(self):
        payload = {
            "waypoint_names": ["SP", "SC1", "FP"],
            "effective_waypoints": [
                {"name": "SP", "type": "sp"},
                {"name": "X", "type": "ul"},
                {"name": "FP", "type": "fp"},
            ],
            "actual_route": {
                "waypoints": [{"name": "SP", "type": "sp", "coordinates": [1, 2]}, {"name": "SC1", "type": "secret"}],
                "unknown_leg_connectors": [{"from": "TP1", "to": "TP2"}],
            },
            "segments": [{"actual_coordinates_by_name": {"SP": [1, 2], "SC1": [3, 4]}}],
            "known_time_gate_predictions": {"SC1": "12:00", "FP": "12:30"},
            "hidden_gate_names": ["SC1"],
            "unknown_legs_hidden_gates": [{"name": "SC1"}],
            "compiled_auxiliary_paths": {"x": []},
        }
        with patch("display.services.photo_management.get_public_photo_names", return_value=set()):
            public = public_compiled_payload(payload, {"SC1"}, task())
        text = json.dumps(public)
        self.assertNotIn("SC1", text)
        self.assertNotIn('"X"', text)
        for key in ("hidden_gate_names", "unknown_legs_hidden_gates", "compiled_auxiliary_paths"):
            self.assertNotIn(key, public)
        self.assertNotIn("unknown_leg_connectors", public["actual_route"])
        self.assertEqual(public["waypoint_names"], ["SP", "FP"])
        self.assertEqual(public["known_time_gate_predictions"], {"FP": "12:30"})
        self.assertIn("SC1", json.dumps(payload), "the input is not changed")

    def test_everything_stays_when_the_task_shows_secrets_except_private_photos(self):
        payload = {
            "waypoint_names": ["SP", "SC1"],
            "hidden_gate_names": ["SC1"],
            "observation_photos": [{"name": "Photo A"}, {"name": "Photo B"}],
        }
        with patch("display.services.photo_management.get_public_photo_names", return_value={"Photo A"}):
            public = public_compiled_payload(payload, set(), task(display_secrets=True))
        self.assertEqual(public["waypoint_names"], ["SP", "SC1"])
        self.assertEqual(public["hidden_gate_names"], ["SC1"])
        self.assertEqual(public["observation_photos"], [{"name": "Photo A"}])

    def test_catalogue_targets_that_only_draw_hidden_things_are_left_out(self):
        targets = [
            {"name": "TP1", "kind": "catalogue_turnpoint", "segment_name": "segment_1", "is_unknown_leg_trigger": True},
            {"name": "SC1", "kind": "catalogue_turnpoint", "segment_name": "segment_1"},
            {"name": "D1", "kind": "catalogue_turnpoint", "trigger_point_id": "TP1"},
            {"name": "H1", "kind": "hidden_gate"},
            {"name": "TP1", "kind": "unknown_leg_trigger"},
            {"name": "TP1→TP2", "kind": "unknown_leg_connector_end"},
        ]
        public = public_catalogue_targets(targets, {"SC1"}, task())
        self.assertEqual(
            [(t["name"], t["kind"]) for t in public], [("TP1", "catalogue_turnpoint"), ("D1", "catalogue_turnpoint")]
        )
        self.assertEqual(public_catalogue_targets(targets, set(), task(display_secrets=True)), targets)

    def test_a_curve_from_a_hidden_gate_is_left_out_and_curves_between_visible_points_kept(self):
        curve = {"curve_control": [11.1, 60.1], "curve_start": [11.0, 60.0]}
        targets = [
            {"name": "TP1", "kind": "catalogue_turnpoint", "curve_from": "SP", **curve},
            {"name": "EXT1", "kind": "catalogue_turnpoint", "curve_from": "UL1", **curve},
        ]
        public = {t["name"]: t for t in public_catalogue_targets(targets, {"UL1"}, task())}
        self.assertEqual(public["TP1"], targets[0])
        self.assertEqual(public["EXT1"], {"name": "EXT1", "kind": "catalogue_turnpoint"})
        self.assertNotIn("UL1", json.dumps(public))
        self.assertEqual(targets[1]["curve_from"], "UL1", "the cached targets are not changed")

    def test_the_last_gate_is_never_given_while_secrets_are_hidden(self):
        track = {"last_gate": "TP1", "last_gate_time_offset": 3, "current_leg": "TP1", "score": 10}
        self.assertEqual(
            public_track_fields(track, task()),
            {"last_gate": None, "last_gate_time_offset": None, "current_leg": None, "score": 10},
        )
        self.assertEqual(public_track_fields(track, task(display_secrets=True)), track)

    def test_the_organiser_view_needs_both_the_parameter_and_the_permission(self):
        contest = object()

        def request(method="GET", parameter=True, may_change=True):
            user = SimpleNamespace(is_authenticated=True, is_superuser=False, has_perm=lambda *args: may_change)
            return SimpleNamespace(
                method=method, user=user, query_params={"organiser_view": "true"} if parameter else {}
            )

        self.assertTrue(organiser_view_requested(request(), contest))
        self.assertFalse(organiser_view_requested(request(parameter=False), contest))
        self.assertFalse(organiser_view_requested(request(may_change=False), contest))
        self.assertTrue(organiser_view_requested(request(method="PUT", parameter=False), contest))
        self.assertFalse(organiser_view_requested(request(method="PUT", parameter=False, may_change=False), contest))
        anonymous = SimpleNamespace(method="GET", user=SimpleNamespace(is_authenticated=False), query_params={})
        self.assertFalse(organiser_view_requested(anonymous, contest))


def route(*points):
    """Waypoints with legs and gate lines as a precision route has them (square to the incoming leg)."""
    from display.services.hidden_route_data import _precision_gate_line

    waypoints = [build_waypoint(name, lat, lon, kind, 1, True, True) for name, lat, lon, kind in points]
    calculate_and_update_legs(waypoints, True)
    gates = [w for w in waypoints if w.type != "dummy"]
    for index, gate in enumerate(gates):
        gate.gate_line = _precision_gate_line(gates, index)
    for waypoint in waypoints:
        if waypoint.type == "dummy":
            waypoint.gate_line = [
                [waypoint.latitude, waypoint.longitude],
                [waypoint.latitude, waypoint.longitude + 0.01],
            ]
    return waypoints


class VisibleRouteWaypointsTest(SimpleTestCase):
    # The secret gate is off the straight line from SP to TP1, so every leg and gate line next to it would place it
    POINTS = (
        ("SP", 60.0, 11.0, "sp"),
        ("D1", 60.005, 11.02, "dummy"),
        ("SC1", 60.01, 11.03, "secret"),
        ("TP1", 60.02, 11.0, "tp"),
        ("FP", 60.03, 11.0, "fp"),
    )

    def test_the_legs_are_rebuilt_between_the_visible_gates_and_dummy_points_kept(self):
        original = route(*self.POINTS)
        visible, affected = visible_route_waypoints(original, {"SC1"}, use_procedure_turns=True)
        by_name = {w.name: w for w in visible}
        self.assertEqual([w.name for w in visible], ["SP", "D1", "TP1", "FP"])
        self.assertEqual(affected, {"SP", "TP1"})
        sp, tp1 = by_name["SP"], by_name["TP1"]
        expected = calculate_bearing((60.0, 11.0), (60.02, 11.0))
        self.assertAlmostEqual(sp.bearing_next, expected, places=6)
        self.assertAlmostEqual(tp1.bearing_from_previous, expected, places=6)
        self.assertAlmostEqual(sp.distance_next, tp1.distance_previous, places=3)
        self.assertGreater(sp.distance_next, 2000)
        # Untouched: the dummy point and the gates not next to the hidden one
        for name in ("D1", "FP"):
            original_waypoint = next(w for w in original if w.name == name)
            self.assertEqual(by_name[name].gate_line, original_waypoint.gate_line)
            self.assertEqual(by_name[name].distance_previous, original_waypoint.distance_previous)

    def test_gate_lines_and_procedure_turns_are_square_to_the_visible_legs(self):
        original = route(*self.POINTS)
        visible, _ = visible_route_waypoints(original, {"SC1"}, use_procedure_turns=True)
        tp1 = next(w for w in visible if w.name == "TP1")
        original_tp1 = next(w for w in original if w.name == "TP1")
        self.assertNotEqual(tp1.gate_line, original_tp1.gate_line)
        line_bearing = calculate_bearing(tuple(tp1.gate_line[0]), tuple(tp1.gate_line[1]))
        # Square to SP -> TP1, which runs due north
        self.assertAlmostEqual(abs(((line_bearing - tp1.bearing_from_previous) % 180) - 90), 0, delta=0.5)
        if tp1.is_procedure_turn:
            self.assertEqual(tp1.procedure_turn_points[0], [tp1.latitude, tp1.longitude])
        self.assertEqual(original_tp1.bearing_from_previous, calculate_bearing((60.01, 11.03), (60.02, 11.0)))

    def test_a_hidden_gate_before_a_dummy_point_is_measured_past(self):
        points = (
            ("SP", 60.0, 11.0, "sp"),
            ("SC1", 60.01, 11.03, "secret"),
            ("D1", 60.015, 11.02, "dummy"),
            ("TP1", 60.02, 11.0, "tp"),
            ("FP", 60.03, 11.0, "fp"),
        )
        visible, affected = visible_route_waypoints(route(*points), {"SC1"})
        by_name = {w.name: w for w in visible}
        self.assertEqual(affected, {"SP", "TP1"})
        self.assertAlmostEqual(by_name["TP1"].distance_previous, by_name["SP"].distance_next, places=3)
        self.assertAlmostEqual(
            by_name["TP1"].bearing_from_previous, calculate_bearing((60.0, 11.0), (60.02, 11.0)), places=6
        )

    def test_an_interior_corridor_gate_gets_the_visible_miter_and_only_the_end_gates_keep_their_length(self):
        from display.services.hidden_route_data import _corridor_gate_lines, _line_length_nm

        points = (
            ("SP", 60.0, 11.0, "sp"),
            ("SC1", 60.01, 11.05, "secret"),
            ("TP1", 60.02, 11.0, "tp"),
            ("TP2", 60.02, 11.06, "tp"),
            ("FP", 60.04, 11.06, "fp"),
        )
        original = route(*points)
        full_lines = _corridor_gate_lines(original, False)
        for waypoint in original:
            waypoint.gate_line = full_lines[waypoint.name]
        # SP with the corridor task's own fixed length, wider than its miter
        sp = original[0]
        widened = extend_line(sp.gate_line[0], sp.gate_line[1], 0.5)
        sp.gate_line = [list(widened[0]), list(widened[1])]
        sp_length = _line_length_nm(sp.gate_line)
        visible, affected = visible_route_waypoints(original, {"SC1"}, corridor=True)
        by_name = {w.name: w for w in visible}
        self.assertEqual(affected, {"SP", "TP1"})
        self.assertAlmostEqual(_line_length_nm(by_name["SP"].gate_line), sp_length, places=4)
        visible_lines = _corridor_gate_lines([w for w in original if w.name != "SC1"], False)
        self.assertAlmostEqual(
            _line_length_nm(by_name["TP1"].gate_line), _line_length_nm(visible_lines["TP1"]), places=6
        )
        self.assertNotAlmostEqual(
            _line_length_nm(by_name["TP1"].gate_line), _line_length_nm(full_lines["TP1"]), places=3
        )

    def test_nothing_changes_without_hidden_gates(self):
        original = route(*self.POINTS)
        visible, affected = visible_route_waypoints(original, set())
        self.assertEqual(affected, set())
        self.assertEqual([w.gate_line for w in visible], [w.gate_line for w in original])


class HiddenRouteDataEndpointsTest(TestCase):
    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def setUp(self, *_args):
        websocket_channels._hidden_gate_names_cache.clear()
        create_scorecards()
        User = get_user_model()
        self.manager = User.objects.create(email="manager-hidden@example.com")
        self.stranger = User.objects.create(email="stranger-hidden@example.com")
        scorecard = Scorecard.get_originals().get(shortcut_name="FAI Precision")
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv("Hidden gates route", file.readlines()[1:])
            route = editable_route.create_precision_route(True, scorecard)
        self.contest = Contest.objects.create(
            name="Hidden gates contest",
            time_zone="Europe/Oslo",
            start_time=START,
            finish_time=START + datetime.timedelta(hours=8),
            location="60.0,11.0",
            is_public=True,
            created_by=self.manager,
        )
        assign_perm("view_contest", self.manager, self.contest)
        assign_perm("change_contest", self.manager, self.contest)
        self.task = NavigationTask.create(
            name="Hidden gates task",
            contest=self.contest,
            route=route,
            original_scorecard=scorecard,
            start_time=START.isoformat(),
            finish_time=(START + datetime.timedelta(hours=8)).isoformat(),
            is_public=True,
            display_secrets=False,
        )
        pilot = Person.objects.create(first_name="Pia", last_name="Pilot", email="pilot-hidden@example.com")
        team = Team.objects.create(
            crew=Crew.objects.create(member1=pilot), aeroplane=Aeroplane.objects.create(registration="LN-HID")
        )
        ContestTeam.objects.create(contest=self.contest, team=team, air_speed=70)
        self.contestant = Contestant.objects.create(
            navigation_task=self.task,
            team=team,
            contestant_number=1,
            takeoff_time=START + datetime.timedelta(minutes=30),
            tracker_start_time=START + datetime.timedelta(minutes=10),
            finished_by_time=START + datetime.timedelta(hours=3),
            air_speed=70,
            minutes_to_starting_point=5,
            wind_speed=0,
            wind_direction=0,
            tracking_device="device",
            tracker_device_id=DEVICE_ID,
        )
        self.contestant.contestanttrack.update_last_gate(SECRETS[0], 2)
        self.assertTrue(set(SECRETS) <= set(self.contestant.gate_times), "the fixture has secret gates with times")
        self.task_url = f"/api/v1/contests/{self.contest.pk}/navigationtasks/{self.task.pk}/"
        self.contestant_url = f"{self.task_url}contestants/{self.contestant.pk}/"

    def get(self, url, user=None, **parameters):
        client = APIClient()
        if user is not None:
            client.force_authenticate(user)
        response = client.get(url, parameters)
        self.assertEqual(200, response.status_code, response.content)
        return response

    def show_secrets(self):
        NavigationTask.objects.filter(pk=self.task.pk).update(display_secrets=True)
        websocket_channels._hidden_gate_names_cache.clear()

    @staticmethod
    def route_parts(payload):
        """What of the task detail depends on the hidden gates (the rest, such as the viewer's own permissions or crew
        contact details for managers, is not about them)."""
        contestant = payload["contestant_set"][0]
        return {
            "route": payload["route"],
            "task_catalogue_targets": payload["task_catalogue_targets"],
            "gate_times": contestant["gate_times"],
            "compiled_effective_route_payload": contestant["compiled_effective_route_payload"],
            "contestanttrack": contestant["contestanttrack"],
            "declaration_payload": contestant["declaration_payload"],
            "keys": sorted(contestant),
        }

    def assertNoSecrets(self, text):
        for name in SECRETS:
            self.assertNotIn(name, text)
        self.assertNotIn(DEVICE_ID, text)

    def test_the_task_detail_is_the_same_for_everybody_and_has_no_hidden_gates(self):
        responses = [
            self.get(self.task_url),
            self.get(self.task_url, self.stranger),
            self.get(self.task_url, self.manager),
        ]
        parts = [self.route_parts(response.json()) for response in responses]
        self.assertEqual(parts[0], parts[1])
        self.assertEqual(parts[0], parts[2])
        for response in responses:
            self.assertNoSecrets(response.content.decode())
        waypoints = parts[0]["route"]["waypoints"]
        self.assertNotIn("secret", {waypoint["type"] for waypoint in waypoints})
        self.assertEqual(len(waypoints), parts[0]["route"]["number_of_wayoints"])
        self.assertIsNone(parts[0]["contestanttrack"]["last_gate"])
        self.assertNotIn("tracker_device_id", parts[0]["keys"])

    def test_once_the_task_shows_secrets_everybody_gets_them(self):
        self.show_secrets()
        for user in (None, self.stranger, self.manager):
            payload = self.get(self.task_url, user).json()
            names = {waypoint["name"] for waypoint in payload["route"]["waypoints"]}
            self.assertTrue(set(SECRETS) <= names)
            self.assertTrue(set(SECRETS) <= set(payload["contestant_set"][0]["gate_times"]))
            self.assertEqual(SECRETS[0], payload["contestant_set"][0]["contestanttrack"]["last_gate"])
            self.assertNotIn(DEVICE_ID, json.dumps(payload), "device ids only in the organiser's view")

    def test_the_organiser_view_has_everything(self):
        payload = self.get(self.task_url, self.manager, organiser_view="true").json()
        names = {waypoint["name"] for waypoint in payload["route"]["waypoints"]}
        self.assertTrue(set(SECRETS) <= names)
        contestant = payload["contestant_set"][0]
        self.assertTrue(set(SECRETS) <= set(contestant["gate_times"]))
        self.assertEqual(DEVICE_ID, contestant["tracker_device_id"])
        self.assertEqual(SECRETS[0], contestant["contestanttrack"]["last_gate"])

        detail = self.get(self.contestant_url, self.manager, organiser_view="true").json()
        self.assertEqual(DEVICE_ID, detail["tracker_device_id"])
        self.assertTrue(set(SECRETS) <= set(detail["gate_times"]))

    def test_asking_for_the_organiser_view_without_the_permission_gives_the_public_one(self):
        for user in (None, self.stranger):
            self.assertNoSecrets(self.get(self.task_url, user, organiser_view="true").content.decode())
            self.assertNoSecrets(self.get(self.contestant_url, user, organiser_view="true").content.decode())

    def test_the_contestant_detail_has_no_hidden_gates(self):
        for user in (None, self.stranger):
            self.assertNoSecrets(self.get(self.contestant_url, user).content.decode())
        text = self.get(self.contestant_url, self.manager).content.decode()
        for name in SECRETS:
            self.assertNotIn(name, text)

    def test_the_contestant_detail_keeps_the_device_id_for_those_who_may_change_the_contest(self):
        # An edit form that does not ask for the organiser view sends back what it got: it must get the stored id
        response = self.get(self.contestant_url, self.manager)
        self.assertEqual(DEVICE_ID, response.json()["tracker_device_id"])
        self.assertIn("private", response["Cache-Control"])
        top_level = f"/api/v1/contestant/{self.contestant.pk}/"
        self.assertEqual(DEVICE_ID, self.get(top_level, self.manager).json()["tracker_device_id"])
        for user in (None, self.stranger):
            self.assertNotIn("tracker_device_id", self.get(self.contestant_url, user).json())
        # Nowhere else without the organiser view
        self.assertNotIn(DEVICE_ID, self.get(self.task_url, self.manager).content.decode())
        self.assertNotIn(DEVICE_ID, self.get(f"{self.task_url}contestants/", self.manager).content.decode())

    def test_the_score_data_has_no_hidden_gates(self):
        response = self.get(f"{self.contestant_url}score_data/")
        self.assertNoSecrets(response.content.decode())
        self.assertIsNone(response.json()["contestant_track"]["last_gate"])
        self.show_secrets()
        self.assertIn(SECRETS[0], self.get(f"{self.contestant_url}score_data/").content.decode())

    def test_the_score_data_body_follows_the_visibility_its_cache_version_was_made_with(self):
        from display.viewsets import generate_score_data

        self.show_secrets()
        body = json.dumps(generate_score_data(self.contestant.pk, display_secrets=False), default=str)
        for name in SECRETS:
            self.assertNotIn(name, body)

    def test_the_public_route_is_measured_along_the_visible_points(self):
        payload = self.get(self.task_url).json()["route"]
        visible = [w for w in self.task.route.waypoints if w.name not in SECRETS]
        from display.utilities.coordinate_utilities import calculate_distance_lat_lon

        expected = sum(
            calculate_distance_lat_lon((a.latitude, a.longitude), (b.latitude, b.longitude))
            for a, b in zip(visible, visible[1:])
        )
        self.assertAlmostEqual(payload["route_length_nm"], expected / 1852, places=6)
        by_name = {w["name"]: w for w in payload["waypoints"]}
        # The gate after a removed secret gate: its incoming leg is from the visible gate before it
        tp1 = by_name["TP1"]
        sp = by_name["SP"]
        self.assertAlmostEqual(sp["distance_next"], tp1["distance_previous"], places=3)

    def test_the_organiser_view_works_on_the_top_level_contestant_route(self):
        url = f"/api/v1/contestant/{self.contestant.pk}/"
        self.assertEqual(DEVICE_ID, self.get(url, self.manager, organiser_view="true").json()["tracker_device_id"])
        text = self.get(url, self.manager).content.decode()
        for name in SECRETS:
            self.assertNotIn(name, text)
        self.assertNoSecrets(self.get(url, self.stranger, organiser_view="true").content.decode())

    def test_the_score_data_url_carries_the_current_format(self):
        from display.viewsets import score_data_version

        self.assertTrue(score_data_version(self.contestant).endswith("-f7s0"))

    def test_the_gate_times_page_is_complete_only_for_the_organisers(self):
        url = f"{self.contestant_url}gate_times/"
        for user in (None, self.stranger):
            data = self.get(url, user).json()
            self.assertNoSecrets(json.dumps(data))
            self.assertEqual(set(data["rendered_waypoints"]), set(data["distances"]))
        # The gate after a hidden one is measured from the visible gate before it
        points = {w.name: w for w in self.task.route.waypoints}
        expected = calculate_distance_lat_lon(
            (points["SP"].latitude, points["SP"].longitude), (points["TP1"].latitude, points["TP1"].longitude)
        )
        self.assertAlmostEqual(data["distances"]["TP1"], expected / 1852, places=3)
        data = self.get(url, self.manager).json()
        self.assertTrue(set(SECRETS) <= set(data["rendered_waypoints"]))
        self.assertTrue(set(SECRETS) <= set(data["planned_times"]))

    def test_the_websocket_contestant_message_has_no_hidden_gate_times_or_device_id(self):
        message = serialize_contestant(Contestant.objects.get(pk=self.contestant.pk))
        self.assertNotIn("tracker_device_id", message)
        self.assertNoSecrets(json.dumps(message, cls=websocket_channels.DateTimeEncoder))
        self.assertIn("SP", message["gate_times"])
        self.show_secrets()
        message = serialize_contestant(Contestant.objects.get(pk=self.contestant.pk))
        self.assertTrue(set(SECRETS) <= set(message["gate_times"]))
        self.assertNotIn("tracker_device_id", message)

    def test_a_poker_card_at_a_hidden_gate_keeps_its_value_but_not_its_gate_or_time(self):
        dealt = "2026-08-01T09:40:00+00:00"
        cards = [
            {"id": 1, "gate": "SP", "card": "As", "time": dealt},
            {"id": 2, "gate": SECRETS[0], "card": "Kh", "time": dealt},
        ]
        block = websocket_channels.generate_contestant_data_block(self.contestant, playing_cards=cards)
        self.assertEqual([card["card"] for card in block["playing_cards"]], ["As", "Kh"])
        self.assertEqual(block["playing_cards"][0], cards[0])
        self.assertEqual(block["playing_cards"][1], {"id": 2, "gate": None, "card": "Kh", "time": None})
        self.assertNoSecrets(json.dumps(block))
        # Once the task shows its secrets, everybody gets the full cards
        self.show_secrets()
        block = websocket_channels.generate_contestant_data_block(
            Contestant.objects.get(pk=self.contestant.pk), playing_cards=cards
        )
        self.assertEqual(block["playing_cards"], cards)

    def test_the_score_data_hand_has_no_hidden_gate_but_the_organisers_window_has(self):
        from display.models import PlayingCard

        dealt = START + datetime.timedelta(minutes=40)
        PlayingCard.objects.create(contestant=self.contestant, card="Kh", waypoint_name=SECRETS[0], time=dealt)
        PlayingCard.objects.create(contestant=self.contestant, card="As", waypoint_name="SP", time=dealt)
        data = self.get(f"{self.contestant_url}score_data/").json()
        self.assertNoSecrets(json.dumps(data["playing_cards"]))
        by_card = {card["rank"] + card["suit"]: card for card in data["playing_cards"]}
        self.assertEqual(set(by_card), {"Kh", "As"})
        self.assertIsNone(by_card["Kh"]["waypoint"])
        self.assertIsNone(by_card["Kh"]["time"])
        self.assertEqual(by_card["As"]["waypoint"], "SP")
        self.assertIsNotNone(by_card["As"]["time"])
        cards = self.get(f"{self.contestant_url}playing_cards/", self.manager).json()["cards"]
        self.assertIn(SECRETS[0], [card["waypoint_name"] for card in cards])

    def test_the_websocket_track_state_does_not_name_the_last_gate(self):
        block = websocket_channels.generate_contestant_data_block(
            self.contestant,
            contestant_track_data=websocket_channels.serialize_contestant_track(self.contestant.contestanttrack),
        )
        self.assertIsNone(block["contestant_track"]["last_gate"])

    def test_the_public_contestant_has_exactly_the_allowed_fields(self):
        expected = set(CONTESTANT_FIELDS) - {"tracker_device_id"}
        request = SimpleNamespace(user=SimpleNamespace(is_authenticated=False, is_superuser=False, email=None))
        data = ContestantSerialiser(self.contestant, context={"request": request}).data
        self.assertEqual(set(data), expected)
        organiser = ContestantSerialiser(self.contestant, context={"request": request, "organiser_view": True}).data
        self.assertEqual(set(organiser), set(CONTESTANT_FIELDS))
        for left_out in (
            "predefined_gate_times",
            "annotation_index",
            "has_been_tracked_by_simulator",
            "self_registered",
        ):
            self.assertNotIn(left_out, organiser)
