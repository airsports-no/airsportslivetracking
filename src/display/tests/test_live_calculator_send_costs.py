"""The per-position costs of a live calculator's websocket messages (contest 1025, 2026-12-12: calculators fell to
half real-time speed): gate times parsed without dateutil, hidden gate names kept per configuration version, and
channel-layer sends over one persistent event loop."""

import asyncio
import datetime
from types import SimpleNamespace
from unittest.mock import patch

import dateutil.parser
from asgiref.sync import async_to_sync
from channels.layers import InMemoryChannelLayer
from django.test import SimpleTestCase, override_settings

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

    def test_values_dateutil_rejects_are_still_rejected(self):
        # Contestant.gate_times falls back to the predefined times when a stored value does not parse (see
        # test_gate_times_falls_back_to_predefined_when_compiled_payload_is_unparsable); fromisoformat accepts these.
        for value in ("0026-09-23T00:22:07.608034-00:14:44", "0026-09-23T00:22:07.608034-00:14:00"):
            with self.subTest(value=value):
                with self.assertRaises(dateutil.parser.ParserError):
                    dateutil.parser.parse(value)
                with self.assertRaises(dateutil.parser.ParserError):
                    _parse_gate_time(value)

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


class StallingLayer:
    """A channel layer whose first send of each message never completes; records what happens, in order."""

    def __init__(self):
        self.events = []
        self.attempts = {}

    async def group_send(self, group, message):
        name = message["name"]
        self.attempts[name] = self.attempts.get(name, 0) + 1
        if self.attempts[name] == 1 and message.get("stall"):
            self.events.append(f"start {name}")
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                self.events.append(f"cancelled {name}")
                raise
        self.events.append(f"delivered {name}")


# The guard keeps the unit tests on async_to_sync (see use_persistent_event_loop); these tests are about the loop.
@override_settings(IS_UNIT_TESTING=False)
class PersistentLoopSendTest(SimpleTestCase):
    def setUp(self):
        websocket_channels.use_persistent_event_loop()

    def tearDown(self):
        websocket_channels._persistent_loop_enabled = False

    def test_sends_over_one_running_loop(self):
        self.assertTrue(websocket_channels._persistent_loop_enabled)
        layer = InMemoryChannelLayer()
        channel = async_to_sync(layer.new_channel)()
        async_to_sync(layer.group_add)("tracking_test", channel)
        websocket_channels._group_send(layer, "tracking_test", {"type": "tracking.data", "n": 1})
        loop = websocket_channels._persistent_loop
        self.assertIsNotNone(loop)
        self.assertTrue(loop.is_running())
        websocket_channels._group_send(layer, "tracking_test", {"type": "tracking.data", "n": 2})
        self.assertIs(websocket_channels._persistent_loop, loop)
        received = [async_to_sync(layer.receive)(channel)["n"] for _ in range(2)]
        self.assertEqual(received, [1, 2])

    def test_a_timed_out_send_is_cancelled_kept_and_sent_before_the_next(self):
        # The live map drops a message older (msg_id) than the last it showed: a stalled send must never complete
        # after a later one. It is cancelled at the deadline, kept as a Redis error is, and sent first next time.
        layer = StallingLayer()
        facade = websocket_channels.WebsocketFacade()
        facade.channel_layer = layer
        with patch.object(websocket_channels, "PERSISTENT_LOOP_SEND_TIMEOUT_SECONDS", 0.2):
            facade._safe_group_send("tracking_test", {"name": "A", "stall": True})
            self.assertEqual(layer.events, ["start A", "cancelled A"])
            self.assertEqual(len(facade._buffer), 1)
            facade._safe_group_send("tracking_test", {"name": "B"})
        self.assertEqual(layer.events, ["start A", "cancelled A", "delivered A", "delivered B"])
        self.assertEqual(facade._buffer, [])

    def test_a_timeout_is_a_redis_error(self):
        layer = StallingLayer()
        with patch.object(websocket_channels, "PERSISTENT_LOOP_SEND_TIMEOUT_SECONDS", 0.1):
            with self.assertRaises(websocket_channels.RedisError):
                websocket_channels._group_send(layer, "tracking_test", {"name": "A", "stall": True})
        self.assertEqual(layer.events, ["start A", "cancelled A"])
