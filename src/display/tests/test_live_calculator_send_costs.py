"""The per-position costs of a live calculator's websocket messages (contest 1025, 2026-12-12: calculators fell to
half real-time speed): gate times parsed without dateutil, hidden gate names kept per configuration version, and
channel-layer sends over one persistent event loop."""

import datetime
from types import SimpleNamespace
from unittest.mock import patch

import dateutil.parser
from asgiref.sync import async_to_sync
from channels.layers import InMemoryChannelLayer
from django.test import SimpleTestCase

import websocket_channels
from display.models.contestant import _parse_gate_time


class ParseGateTimeTest(SimpleTestCase):
    def test_same_as_dateutil_for_stored_formats(self):
        for value in (
            "2026-12-12T11:33:41.722507Z",
            "2026-12-12T10:56:00Z",
            "2026-12-12T10:56:00+00:00",
            "2026-12-12T11:56:00+01:00",
            "2026-12-12T10:56:00.5+00:00",
            "2026-12-12T10:56:00",
        ):
            with self.subTest(value=value):
                parsed = _parse_gate_time(value)
                expected = dateutil.parser.parse(value)
                self.assertEqual(parsed, expected)
                self.assertEqual(parsed.utcoffset(), expected.utcoffset())

    def test_a_corrupt_offset_is_still_rejected(self):
        # See test_gate_times_falls_back_to_predefined_when_compiled_payload_is_unparsable
        with self.assertRaises(Exception):
            _parse_gate_time("0026-09-23T00:22:07.608034-00:14:44")

    def test_falls_back_to_dateutil(self):
        self.assertEqual(
            _parse_gate_time("12 Dec 2026 10:56 UTC"),
            datetime.datetime(2026, 12, 12, 10, 56, tzinfo=datetime.timezone.utc),
        )


def contestant(pk=1, updated_at=1, display_secrets=False):
    return SimpleNamespace(
        pk=pk,
        navigation_task=SimpleNamespace(display_secrets=display_secrets, route_id=10),
        contestanttaskconfiguration=SimpleNamespace(pk=5, updated_at=updated_at, is_valid=True),
    )


def waypoints(*types):
    return [SimpleNamespace(name=f"G{index}", type=kind) for index, kind in enumerate(types)]


class HiddenGateNamesCacheTest(SimpleTestCase):
    def setUp(self):
        websocket_channels._hidden_gate_names_cache.clear()

    def test_computed_once_per_configuration_version(self):
        with patch(
            "display.services.gate_results.effective_waypoints_for", return_value=waypoints("sp", "secret", "fp")
        ) as build:
            self.assertEqual(websocket_channels.hidden_gate_names(contestant()), {"G1"})
            self.assertEqual(websocket_channels.hidden_gate_names(contestant()), {"G1"})
            self.assertEqual(build.call_count, 1)
            build.return_value = waypoints("sp", "tp", "secret")
            self.assertEqual(websocket_channels.hidden_gate_names(contestant(updated_at=2)), {"G2"})
            self.assertEqual(build.call_count, 2)

    def test_expires(self):
        with patch("display.services.gate_results.effective_waypoints_for", return_value=waypoints("secret")) as build:
            websocket_channels.hidden_gate_names(contestant())
            with patch.object(
                websocket_channels.time, "monotonic", return_value=websocket_channels.time.monotonic() + 31
            ):
                websocket_channels.hidden_gate_names(contestant())
            self.assertEqual(build.call_count, 2)

    def test_nothing_hidden_when_the_task_shows_secrets(self):
        with patch("display.services.gate_results.effective_waypoints_for") as build:
            self.assertEqual(websocket_channels.hidden_gate_names(contestant(display_secrets=True)), set())
            build.assert_not_called()


class PersistentLoopSendTest(SimpleTestCase):
    def tearDown(self):
        websocket_channels._persistent_loop_enabled = False

    def test_sends_over_one_loop(self):
        layer = InMemoryChannelLayer()
        channel = async_to_sync(layer.new_channel)()
        async_to_sync(layer.group_add)("tracking_test", channel)
        websocket_channels.use_persistent_event_loop()
        websocket_channels._group_send(layer, "tracking_test", {"type": "tracking.data", "n": 1})
        loop = websocket_channels._persistent_loop
        websocket_channels._group_send(layer, "tracking_test", {"type": "tracking.data", "n": 2})
        self.assertIs(websocket_channels._persistent_loop, loop)
        received = [async_to_sync(layer.receive)(channel)["n"] for _ in range(2)]
        self.assertEqual(received, [1, 2])
