"""
A calculator's output (calculator_output.py): a live calculator writes every result at once, a recalculation or GPX
import keeps them in memory and writes them in bulk at each flush - before a full-state send, when the processor reads
its score back, when it ends (also after a crash) - and the results tables once, at the end. Both end with the same
database.
"""

import datetime
import functools
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.db import OperationalError
from django.db.models.signals import post_save
from django.test import SimpleTestCase, TestCase, TransactionTestCase

from display.calculators.calculator_output import BatchCalculatorOutput, LiveCalculatorOutput, calculator_output
from display.calculators.contestant_processor import ContestantProcessor
from display.calculators.update_score_message import UpdateScoreMessage
from display.models import (
    Aeroplane,
    Contest,
    Contestant,
    Crew,
    GateCumulativeScore,
    NavigationTask,
    Person,
    Route,
    ScoreLogEntry,
    Scorecard,
    Team,
    TeamTestScore,
    TrackAnnotation,
)
from display.models.contestant_track import ContestantTrack
from redis_queue import RedisEmpty
from utilities.mock_utilities import TraccarMock

START = datetime.datetime(2026, 1, 1, 8, 0, tzinfo=datetime.timezone.utc)


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def message(gate_name: str, points: float, minute: int, text: str = "passing gate") -> UpdateScoreMessage:
    return UpdateScoreMessage(
        time=START + datetime.timedelta(minutes=minute),
        gate=SimpleNamespace(name=gate_name, type="tp"),
        score=points,
        message=text,
        latitude=60.0 + minute / 100,
        longitude=11.0,
        annotation_type="anomaly",
        score_type="gate_score",
        planned=START + datetime.timedelta(minutes=minute),
        actual=START + datetime.timedelta(minutes=minute, seconds=points),
    )


def flight() -> list:
    """Score messages of a short flight, with a repeated entry (deduplicated) and one without points."""
    return [
        message("SP", 3, 1),
        message("TP1", 0, 2, "information"),
        message("TP1", 7.5, 3),
        message("TP1", 7.5, 3),
        message("TP2", 0.25, 4),
        message("FP", 12, 5),
    ]


class ContestantFixture:
    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def setUp(self, *args):
        self.scorecard = Scorecard.objects.create(name="Output Scorecard")
        self.contest = Contest.objects.create(name="Output Contest", start_time=START, finish_time=START)
        self.navigation_task = NavigationTask.objects.create(
            name="Output Task",
            route=Route.objects.create(name="Output Route"),
            original_scorecard=self.scorecard,
            scorecard=self.scorecard,
            contest=self.contest,
            start_time=START,
            finish_time=START,
        )
        if not hasattr(self.navigation_task, "tasktest"):
            self.navigation_task.create_results_service_test()
            self.navigation_task.refresh_from_db()
        self.contestants = [self.make_contestant(number) for number in (1, 2)]

    def make_contestant(self, number: int) -> Contestant:
        person = Person.objects.create(
            first_name="Pilot", last_name=str(number), email=f"pilot{number}@example.invalid"
        )
        crew = Crew.objects.create(member1=person)
        team = Team.objects.create(crew=crew, aeroplane=Aeroplane.objects.create(registration=f"OUT-{number}"))
        now = datetime.datetime.now(datetime.timezone.utc)
        return Contestant.objects.create(
            team=team,
            navigation_task=self.navigation_task,
            takeoff_time=now,
            finished_by_time=now + datetime.timedelta(hours=1),
            tracker_start_time=now - datetime.timedelta(minutes=30),
            tracker_device_id=f"output-device-{number}",
            contestant_number=number,
        )

    def state(self, contestant: Contestant) -> dict:
        """What the scoring wrote for the contestant, without its ids."""
        entry_fields = ("time", "gate", "message", "string", "points", "planned", "actual", "type")
        entry_fields += ("offset_string", "times_string", "score_type", "score_kind")
        entries = list(ScoreLogEntry.objects.filter(contestant=contestant).order_by("time", "pk"))
        entry_index = {entry.pk: index for index, entry in enumerate(entries)}
        annotation_fields = ("time", "gate", "gate_type", "type", "message", "latitude", "longitude")
        return {
            "score_log": [{field: getattr(entry, field) for field in entry_fields} for entry in entries],
            "annotations": [
                {
                    **{field: getattr(annotation, field) for field in annotation_fields},
                    "entry": entry_index[annotation.score_log_entry_id],
                }
                for annotation in TrackAnnotation.objects.filter(contestant=contestant).order_by("time", "pk")
            ],
            "gate_scores": dict(
                GateCumulativeScore.objects.filter(contestant=contestant).values_list("gate", "points")
            ),
            "score": ContestantTrack.objects.get(contestant=contestant).score,
            "team_test_score": TeamTestScore.objects.filter(
                team=contestant.team, task_test=self.navigation_task.tasktest
            )
            .values_list("points", flat=True)
            .first(),
        }


PROCESSOR_PATCHES = (
    patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock),
    patch("display.signals.get_traccar_instance", return_value=TraccarMock),
    patch("websocket_channels.WebsocketFacade"),
    patch("display.calculators.contestant_processor.calculator_is_alive"),
    patch("display.calculators.contestant_processor.calculator_is_terminated"),
    patch("display.calculators.contestant_processor.get_traccar_instance"),
    patch("display.calculators.contestant_processor.RedisQueue"),
    patch("display.calculators.contestant_processor.calculator_factory", return_value=MagicMock(flight_ended=False)),
    patch("display.calculators.contestant_processor.post_slack_competition_message"),
    patch("threading.Thread"),
)


class CalculatorOutputTest(ContestantFixture, TestCase):
    def setUp(self):
        super().setUp()
        for patcher in PROCESSOR_PATCHES:
            mock = patcher.start()
            self.addCleanup(patcher.stop)
            if patcher.attribute == "calculator_is_alive":
                self.alive = mock
            if patcher.attribute == "calculator_is_terminated":
                self.terminated = mock
        facade_patcher = patch("display.calculators.contestant_processor.WebsocketFacade")
        self.facade = facade_patcher.start().return_value
        self.addCleanup(facade_patcher.stop)

    def processor(self, contestant: Contestant, live: bool) -> ContestantProcessor:
        # The sends' interval runs on this clock: nothing is flushed by a send unless a test says so.
        self.clock = FakeClock()
        with patch(
            "display.calculators.contestant_processor.calculator_output",
            functools.partial(calculator_output, clock=self.clock),
        ):
            if live:
                return ContestantProcessor(contestant, live_processing=True)
            return ContestantProcessor(contestant, live_processing=False, recalculate=True)

    def score(self, processor: ContestantProcessor, messages: list):
        for update in messages:
            processor.update_score_from_thread(update)

    def test_the_mode_decides_the_output(self):
        live = self.processor(self.contestants[0], live=True).output
        self.assertIsInstance(live, LiveCalculatorOutput)
        self.assertTrue(live.position_sends.live)
        recalculation = self.processor(self.contestants[1], live=False).output
        self.assertIsInstance(recalculation, BatchCalculatorOutput)
        self.assertFalse(recalculation.position_sends.live)
        # A replay that continues where an earlier one stopped writes at once (its own restart depends on that), and
        # sends in batches.
        continued = ContestantProcessor(self.contestants[1], live_processing=False).output
        self.assertIsInstance(continued, LiveCalculatorOutput)
        self.assertFalse(continued.position_sends.live)
        self.assertFalse(continued.full_state_sends.live)

    def test_the_sends_renew_the_heartbeat(self):
        contestant = self.contestants[0]
        processor = self.processor(contestant, live=False)
        alive = self.alive
        alive.reset_mock()
        processor.output.send_positions([SimpleNamespace(n=n) for n in range(3)])
        processor.position_sends.flush()
        self.assertEqual(alive.call_count, 1)
        self.score(processor, flight())
        processor.full_state_sends.flush()  # the score log, annotations and basic information
        self.assertEqual(alive.call_count, 4)
        self.assertTrue(all(call.args == (contestant.pk, 30) for call in alive.call_args_list))

    def test_a_flush_that_failed_is_written_by_the_next(self):
        live, batch = self.contestants
        live_processor = self.processor(live, live=True)
        batch_processor = self.processor(batch, live=False)
        self.score(live_processor, flight())
        self.score(batch_processor, flight())
        with patch.object(GateCumulativeScore.objects, "bulk_create", side_effect=OperationalError("lost connection")):
            with self.assertRaises(OperationalError):
                batch_processor.output.flush()
        self.assertEqual(ScoreLogEntry.objects.filter(contestant=batch).count(), 0)
        batch_processor.output.finish()
        self.assertEqual(self.state(batch), self.state(live))

    def test_a_failed_results_write_is_written_by_the_next_finish(self):
        contestant = self.contestants[0]
        processor = self.processor(contestant, live=False)
        initial = self.state(contestant)
        self.score(processor, flight())
        with patch(
            "display.calculators.calculator_output._set_team_test_score_from_track",
            side_effect=OperationalError("lost connection"),
        ):
            with self.assertRaises(OperationalError):
                processor.output.finish()
        state = self.state(contestant)
        self.assertEqual(state["score"], initial["score"] + 22.75)
        self.assertEqual(state["team_test_score"], initial["team_test_score"])
        processor.output.finish()
        processor.output.finish()  # nothing counted twice
        state = self.state(contestant)
        self.assertEqual(state["score"], initial["score"] + 22.75)
        self.assertEqual(state["team_test_score"], initial["score"] + 22.75)

    def test_an_entry_removed_during_a_recalculation_stays_removed_from_the_results(self):
        from display.services.administrative_penalties import AdministrativePenaltyService

        live, batch = self.contestants
        live_processor = self.processor(live, live=True)
        batch_processor = self.processor(batch, live=False)
        for contestant, processor in ((live, live_processor), (batch, batch_processor)):
            self.score(processor, flight()[:3])
            processor.output.flush()
            entry = ScoreLogEntry.objects.get(contestant=contestant, gate="SP")
            AdministrativePenaltyService.remove_score_log_entry(entry)
            self.score(processor, flight()[3:])
        batch_processor.output.finish()
        self.assertEqual(self.state(batch), self.state(live))
        self.assertEqual(self.state(batch)["team_test_score"], self.state(batch)["score"])

    def test_a_gate_score_deleted_during_a_recalculation_is_recreated_from_what_came_after(self):
        live, batch = self.contestants
        live_processor = self.processor(live, live=True)
        batch_processor = self.processor(batch, live=False)
        for contestant, processor in ((live, live_processor), (batch, batch_processor)):
            self.score(processor, [message("TP1", 10, 1)])
            processor.output.flush()
            GateCumulativeScore.objects.filter(contestant=contestant, gate="TP1").delete()
            self.score(processor, [message("TP1", 5, 2), message("TP1", 2.5, 3)])
            processor.output.flush()
            self.score(processor, [message("TP1", 1, 4)])
        batch_processor.output.finish()
        self.assertEqual(self.state(batch)["gate_scores"], {"TP1": 8.5})
        self.assertEqual(self.state(batch), self.state(live))

    def test_what_is_recorded_after_finish_is_written_at_once(self):
        contestant = self.contestants[0]
        processor = self.processor(contestant, live=False)
        initial = self.state(contestant)
        processor.output.finish()
        processor.update_score_from_thread(message("SP", 3, 1))
        state = self.state(contestant)
        self.assertEqual(len(state["score_log"]), 1)
        self.assertEqual(len(state["annotations"]), 1)
        self.assertEqual(state["score"], initial["score"] + 3)
        self.assertEqual(state["team_test_score"], initial["score"] + 3)

    def test_a_failed_write_before_a_send_leaves_the_kind_pending(self):
        contestant = self.contestants[0]
        processor = self.processor(contestant, live=False)
        self.score(processor, flight())
        with patch.object(TrackAnnotation.objects, "bulk_create", side_effect=OperationalError("lost connection")):
            processor.full_state_sends.flush()
        self.facade.transmit_score_log_entry.assert_not_called()
        self.facade.transmit_annotations.assert_not_called()
        self.assertIsNotNone(processor.full_state_sends.seconds_until_due())
        processor.full_state_sends.flush()
        self.assertEqual(self.facade.transmit_annotations.call_count, 1)
        self.assertEqual(TrackAnnotation.objects.filter(contestant=contestant).count(), 5)

    def test_a_live_calculator_writes_every_result_at_once(self):
        contestant = self.contestants[0]
        processor = self.processor(contestant, live=True)
        initial = self.state(contestant)
        processor.update_score_from_thread(message("SP", 3, 1))
        state = self.state(contestant)
        self.assertEqual(len(state["score_log"]), 1)
        self.assertEqual(len(state["annotations"]), 1)
        self.assertEqual(state["gate_scores"], {"SP": 3})
        self.assertEqual(state["score"], initial["score"] + 3)
        self.assertEqual(state["team_test_score"], initial["score"] + 3)

    def test_a_recalculation_writes_at_the_flush_and_the_results_at_the_end(self):
        contestant = self.contestants[0]
        processor = self.processor(contestant, live=False)
        initial = self.state(contestant)
        self.score(processor, flight())
        self.assertEqual(self.state(contestant), initial)

        processor.output.flush()
        state = self.state(contestant)
        self.assertEqual(len(state["score_log"]), 5)  # the repeated entry once
        self.assertEqual([annotation["entry"] for annotation in state["annotations"]], [0, 1, 2, 3, 4])
        self.assertEqual(state["gate_scores"], {"SP": 3, "TP1": 7.5, "TP2": 0.25, "FP": 12})
        self.assertEqual(state["score"], initial["score"] + 22.75)
        self.assertEqual(state["team_test_score"], initial["team_test_score"])

        processor.output.finish()
        self.assertEqual(self.state(contestant)["team_test_score"], initial["score"] + 22.75)

    def test_a_recalculation_ends_with_the_database_of_a_live_calculator(self):
        live, batch = self.contestants
        live_processor = self.processor(live, live=True)
        batch_processor = self.processor(batch, live=False)
        # Flushed in the middle too: a gate's score continues from what an earlier flush wrote.
        self.score(live_processor, flight())
        self.score(batch_processor, flight()[:3])
        batch_processor.output.flush()
        self.score(batch_processor, flight()[3:] + [message("TP1", 1.5, 6)])
        self.score(live_processor, [message("TP1", 1.5, 6)])
        batch_processor.output.finish()
        self.assertEqual(self.state(batch), self.state(live))
        self.assertEqual(batch_processor.score, live_processor.score)

    def test_the_results_tables_are_written_once_in_a_recalculation(self):
        saves = []

        def count(sender, instance, **kwargs):
            saves.append(instance.points)

        post_save.connect(count, sender=TeamTestScore)
        self.addCleanup(post_save.disconnect, count, sender=TeamTestScore)
        live, batch = self.contestants
        live_processor = self.processor(live, live=True)
        batch_processor = self.processor(batch, live=False)
        saves.clear()  # the reset of each track at the start
        self.score(batch_processor, flight())
        batch_processor.output.flush()
        self.assertEqual(saves, [])
        batch_processor.output.finish()
        batch_processor.output.finish()
        self.assertEqual(len(saves), 1)
        saves.clear()
        self.score(live_processor, flight())
        self.assertEqual(len(saves), 4)  # every entry with points

    def test_a_recalculation_flushes_before_each_full_state_send(self):
        contestant = self.contestants[0]
        processor = self.processor(contestant, live=False)
        logged = []
        self.facade.transmit_score_log_entry.side_effect = lambda *args, **kwargs: logged.append(
            ScoreLogEntry.objects.filter(contestant=contestant).count()
        )
        self.score(processor, flight())
        processor.full_state_sends.flush()
        self.assertEqual(logged, [5])

    def test_a_recalculation_flushes_before_reading_its_score_back(self):
        contestant = self.contestants[0]
        processor = self.processor(contestant, live=False)
        self.score(processor, flight())
        expected = processor.score
        processor.refresh_scores()
        self.assertEqual(processor.score, expected)
        self.assertEqual(ScoreLogEntry.objects.filter(contestant=contestant).count(), 5)

    def test_a_crashed_recalculation_still_writes_its_results(self):
        contestant = self.contestants[0]
        processor = self.processor(contestant, live=False)
        initial = self.state(contestant)

        def crash():
            self.score(processor, flight())
            raise RuntimeError("calculator crashed")

        processor._run = crash
        processor.score_thread = MagicMock(is_alive=MagicMock(return_value=False))
        self.alive.reset_mock()
        manager = MagicMock()
        manager.attach_mock(self.alive, "alive")
        manager.attach_mock(self.terminated, "terminated")
        self.terminated.side_effect = lambda pk: manager.state(len(self.state(contestant)["score_log"]))
        with self.assertRaises(RuntimeError):
            processor.run()
        # Held through the final writes (renewed for the shutdown), then released once, last
        names = [call[0] for call in manager.mock_calls]
        self.assertEqual(names[0], "alive")
        self.assertEqual(manager.mock_calls[0].args, (contestant.pk, 60))
        self.assertEqual(names[-2:], ["terminated", "state"])
        self.assertEqual(manager.mock_calls[-1].args, (5,))  # everything written before the release
        self.assertEqual(names.count("terminated"), 1)
        self.assertTrue(all(call.args[1] == 60 for call in self.alive.call_args_list))
        state = self.state(contestant)
        self.assertEqual(len(state["score_log"]), 5)
        self.assertEqual(state["team_test_score"], initial["score"] + 22.75)

    def test_a_calculator_whose_score_thread_does_not_stop_is_not_released(self):
        processor = self.processor(self.contestants[0], live=False)
        processor._run = MagicMock(side_effect=RuntimeError("calculator crashed"))
        processor.score_thread = MagicMock(is_alive=MagicMock(return_value=True))
        with self.assertRaises(RuntimeError):
            processor.run()
        self.terminated.assert_not_called()

    def test_a_failed_write_after_the_end_leaves_the_rest_of_the_message_recorded(self):
        live, batch = self.contestants
        live_processor = self.processor(live, live=True)
        batch_processor = self.processor(batch, live=False)
        batch_processor.output.finish()
        write = batch_processor.output._write
        failures = [OperationalError("lost connection")]

        def write_failing_once(*args):
            if failures:
                raise failures.pop()
            return write(*args)

        with patch.object(batch_processor.output, "_write", side_effect=write_failing_once):
            batch_processor.update_score_from_thread(message("SP", 3, 1))
        batch_processor.output.finish()
        live_processor.update_score_from_thread(message("SP", 3, 1))
        self.assertEqual(len(self.state(batch)["annotations"]), 1)
        self.assertEqual(self.state(batch), self.state(live))

    def test_an_organisers_change_to_a_gate_score_between_flushes_is_kept(self):
        from display.services.administrative_penalties import AdministrativePenaltyService

        live, batch = self.contestants
        live_processor = self.processor(live, live=True)
        batch_processor = self.processor(batch, live=False)
        for contestant, processor in ((live, live_processor), (batch, batch_processor)):
            self.score(processor, [message("TP1", 10, 1), message("TP1", 3, 2)])
            processor.output.flush()
            self.score(processor, [message("TP1", 5, 3)])
            entry = ScoreLogEntry.objects.get(contestant=contestant, points=3)
            AdministrativePenaltyService.remove_score_log_entry(entry)
        batch_processor.output.finish()
        self.assertEqual(self.state(batch)["gate_scores"], {"TP1": 15})
        self.assertEqual(self.state(batch), self.state(live))

    def test_a_recalculation_terminates_when_the_contestant_was_deleted(self):
        contestant = self.contestants[0]
        processor = self.processor(contestant, live=False)
        self.score(processor, flight())
        Contestant.objects.filter(pk=contestant.pk).delete()
        self.assertFalse(processor.track_terminated)
        processor.output.flush()
        self.assertTrue(processor.track_terminated)

    def test_a_repeated_entry_updates_the_other_fields(self):
        contestant = self.contestants[0]
        output = self.processor(contestant, live=False).output
        fields = dict(contestant=contestant, time=START, gate="SP", message="m", points=1.0, type="anomaly")
        first, created = output.record_score_entry(**fields, string="first")
        self.assertTrue(created)
        output.flush()
        again, created = output.record_score_entry(**fields, string="second")
        self.assertFalse(created)
        self.assertIs(again, first)
        self.assertEqual(ScoreLogEntry.objects.get(pk=first.pk).string, "second")
        # Compared as the database compares text
        _, created = output.record_score_entry(**{**fields, "message": "M"}, string="third")
        self.assertFalse(created)


class RecalculationEndTest(ContestantFixture, TransactionTestCase):
    """The whole run of a recalculation (its threads, so a TransactionTestCase): everything is in the database before
    the final state goes out and before the calculator counts as terminated."""

    def start(self, contestant: Contestant, events: list) -> ContestantProcessor:
        """A recalculation of the six positions of flight(), one score message each; `events` gets the score log sends
        (with the number of entries in the database), the heartbeat renewals and the termination, in order."""
        facade = MagicMock()
        facade.transmit_score_log_entry.side_effect = lambda *args, **kwargs: events.append(
            ("score log sent", ScoreLogEntry.objects.filter(contestant=contestant).count())
        )
        self.termination_state = None

        def terminated(pk):
            events.append(("terminated",))
            self.termination_state = self.state(contestant)

        messages = iter(flight())
        orchestrator = MagicMock(flight_ended=False)
        replaced = ("Thread", "calculator_factory", "RedisQueue", "calculator_is_alive", "calculator_is_terminated")
        patches = [patcher for patcher in PROCESSOR_PATCHES if patcher.attribute not in replaced]
        queue = MagicMock()
        pending = [
            {
                "device_time": START + datetime.timedelta(minutes=minute),
                "latitude": 60.0 + minute / 100,
                "longitude": 11.0,
                "speed": 100,
                "course": 0.0,
                "altitude": 0.0,
                "attributes": {"batteryLevel": 100, "course": 0.0},
                "id": minute,
                "deviceId": "output-device-1",
            }
            for minute in range(1, 7)
        ] + [None]  # None: the end of the flight

        def pop(*args, **kwargs):
            if not pending:
                raise RedisEmpty()
            return pending.pop(0)

        queue.pop.side_effect = pop
        queue.size = 0
        patches += [
            patch("display.calculators.contestant_processor.calculator_factory", return_value=orchestrator),
            patch("display.calculators.contestant_processor.WebsocketFacade", return_value=facade),
            patch("display.calculators.contestant_processor.calculator_is_terminated", side_effect=terminated),
            patch(
                "display.calculators.contestant_processor.calculator_is_alive",
                side_effect=lambda pk, seconds: events.append(("heartbeat", seconds)),
            ),
            patch("display.calculators.contestant_processor.RedisQueue", return_value=queue),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        processor = ContestantProcessor(contestant, live_processing=False, recalculate=True)

        def calculate_score(position):
            """One score message for each received (not interpolated) position."""
            if not position.interpolated:
                processor.score_processing_queue.put(next(messages))

        orchestrator.calculate_score.side_effect = calculate_score
        return processor

    def test_everything_is_written_before_the_final_send_and_the_termination(self):
        contestant = self.contestants[0]
        initial = self.state(contestant)
        events = []
        self.start(contestant, events).run()
        termination = events.index(("terminated",))
        sends = [event for event in events[:termination] if event[0] == "score log sent"]
        self.assertEqual(sends[-1], ("score log sent", 5))  # the final state, sent before the termination
        self.assertEqual(len(self.termination_state["score_log"]), 5)
        self.assertEqual(self.termination_state["score"], initial["score"] + 22.75)
        self.assertEqual(self.termination_state["team_test_score"], initial["score"] + 22.75)

    def test_once_shutdown_begins_every_heartbeat_lasts_the_shutdown_time(self):
        contestant = self.contestants[0]
        events = []
        self.start(contestant, events).run()
        shutdown = events.index(("heartbeat", 60))
        termination = events.index(("terminated",))
        heartbeats = [event for event in events[shutdown:termination] if event[0] == "heartbeat"]
        self.assertGreater(len(heartbeats), 1)
        self.assertEqual(set(heartbeats), {("heartbeat", 60)})
        self.assertNotIn("heartbeat", [event[0] for event in events[termination:]])

    def test_a_failed_results_write_is_tried_again_and_the_run_ends_normally(self):
        contestant = self.contestants[0]
        initial = self.state(contestant)
        events = []
        processor = self.start(contestant, events)
        finish = processor.output.finish
        failures = [OperationalError("lost connection")]

        def finish_failing_once():
            if failures:
                raise failures.pop()
            finish()

        processor.output.finish = finish_failing_once
        processor.run()
        self.assertEqual(events.count(("terminated",)), 1)
        self.assertEqual(events[-1], ("terminated",))
        self.assertEqual(self.termination_state["team_test_score"], initial["score"] + 22.75)

    def test_a_results_write_that_keeps_failing_still_ends_the_calculator_and_raises(self):
        contestant = self.contestants[0]
        events = []
        processor = self.start(contestant, events)

        def finish_failing():
            events.append(("finish",))
            raise OperationalError("lost connection")

        processor.output.finish = finish_failing
        with self.assertRaises(OperationalError):
            processor.run()
        # Released once, after the last try (in run()'s cleanup), not before it: a reset waiting for the calculator
        # cannot start while a late write could still undo it.
        self.assertEqual(events.count(("terminated",)), 1)
        self.assertEqual(events[-1], ("terminated",))
        self.assertEqual(events.count(("finish",)), 3)
        self.assertLess(max(i for i, event in enumerate(events) if event == ("finish",)), events.index(("terminated",)))

    def test_a_crash_writes_the_score_messages_still_queued(self):
        contestant = self.contestants[0]
        initial = self.state(contestant)
        processor = self.start(contestant, [])

        def crash():
            for update in flight():
                processor.score_processing_queue.put(update)
            raise RuntimeError("calculator crashed")

        processor._run = crash
        with self.assertRaises(RuntimeError):
            processor.run()
        state = self.state(contestant)
        self.assertEqual(len(state["score_log"]), 5)
        self.assertEqual(state["team_test_score"], initial["score"] + 22.75)
        self.assertFalse(processor.score_thread.is_alive())
        self.assertEqual(self.termination_state, state)  # released after everything was written


class FacadeRetryBufferTest(SimpleTestCase):
    def test_each_buffered_message_sent_again_renews_the_heartbeat(self):
        import websocket_channels

        order = []
        with patch.object(websocket_channels, "get_channel_layer"):
            facade = websocket_channels.WebsocketFacade()
        facade.before_buffered_send = lambda: order.append("heartbeat")
        facade._buffer = [("group", {"n": 1}), ("group", {"n": 2})]
        with patch.object(websocket_channels, "_group_send", side_effect=lambda layer, key, data: order.append(data)):
            facade._safe_group_send("group", {"n": 3})
            facade._safe_group_send("group", {"n": 4})  # nothing buffered: as before
        self.assertEqual(order, ["heartbeat", {"n": 1}, "heartbeat", {"n": 2}, "heartbeat", {"n": 3}, {"n": 4}])
