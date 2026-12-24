import datetime
from unittest.mock import MagicMock, patch

from django.test import TestCase

from display.calculators.contestant_processor import ContestantProcessor
from display.models import Aeroplane, Contest, Contestant, Crew, NavigationTask, Person, Route, Scorecard, Team
from display.models.contestant_track import ContestantTrack
from utilities.mock_utilities import TraccarMock


@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.calculators.contestant_processor.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestContestantProcessorAutoTerminate(TestCase):
    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.calculators.contestant_processor.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def setUp(self, *args):
        # Setup basic models required for ContestantProcessor
        self.person = Person.objects.create(first_name="Test", last_name="Pilot")
        self.crew = Crew.objects.create(member1=self.person)
        self.aeroplane = Aeroplane.objects.create(registration="TEST-REG")
        self.team = Team.objects.create(crew=self.crew, aeroplane=self.aeroplane)
        self.route = Route.objects.create(name="Test Route")
        self.scorecard = Scorecard.objects.create(name="Test Scorecard")
        self.contest = Contest.objects.create(
            name="Test Contest",
            start_time=datetime.datetime.now(datetime.timezone.utc),
            finish_time=datetime.datetime.now(datetime.timezone.utc),
        )
        self.navigation_task = NavigationTask.objects.create(
            name="Test Task",
            route=self.route,
            original_scorecard=self.scorecard,
            scorecard=self.scorecard,
            contest=self.contest,
            start_time=datetime.datetime.now(datetime.timezone.utc),
            finish_time=datetime.datetime.now(datetime.timezone.utc),
        )
        self.contestant = Contestant.objects.create(
            team=self.team,
            navigation_task=self.navigation_task,
            takeoff_time=datetime.datetime.now(datetime.timezone.utc),
            finished_by_time=datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1),
            tracker_start_time=datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=30),
            tracker_device_id="test_device",
            contestant_number=1,
        )
        # ContestantProcessor expects ContestantTrack to exist
        self.contestant_track = ContestantTrack.objects.get(contestant=self.contestant)

    def create_mock_position_data(self, time, speed):
        return {
            "device_time": time,
            "latitude": 60.0,
            "longitude": 11.0,
            "speed": speed,
            "course": 0.0,
            "altitude": 0.0,
            "attributes": {"batteryLevel": 100, "course": 0.0},
            "id": 1,
            "deviceId": "test_device",
        }

    def processor(self, orchestrator, live: bool) -> ContestantProcessor:
        patches = [
            patch("websocket_channels.WebsocketFacade"),
            patch("display.calculators.contestant_processor.calculator_is_alive"),
            patch("display.calculators.contestant_processor.WebsocketFacade"),
            patch("display.calculators.contestant_processor.get_traccar_instance"),
            patch("display.calculators.contestant_processor.RedisQueue"),
            patch("display.calculators.contestant_processor.calculator_factory", return_value=orchestrator),
            patch("display.calculators.contestant_processor.post_slack_competition_message"),
            patch("threading.Thread"),  # no threads, to avoid hangs
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        if live:
            return ContestantProcessor(self.contestant, live_processing=True)
        return ContestantProcessor(self.contestant, live_processing=False, recalculate=True)

    def score(self, processor: ContestantProcessor, count: int) -> int:
        """Scores `count` positions as run() does, stopping where score_position says so; the number scored."""
        start_time = datetime.datetime(2026, 1, 1, 12, 0, 0, tzinfo=datetime.timezone.utc)
        to_save = []
        for i in range(count):
            data = self.create_mock_position_data(start_time + datetime.timedelta(seconds=i), 5.0)
            position = self.contestant.generate_position_block_for_contestant(data, data["device_time"])
            if processor.score_position(position, to_save):
                return i + 1
        return count

    def test_scoring_stops_where_the_orchestrator_says_the_flight_is_over(self, *args):
        """The processor follows the orchestrator's decision (Orchestrator.update_flight_ended), live and in a
        recalculation alike; what run() then does (end, or store the rest unscored) is tested in
        test_flight_over_after_landing.RunStopsWhenTheFlightIsOverTest."""
        for live in (True, False):
            with self.subTest(live=live):
                orchestrator = MagicMock()
                orchestrator.flight_ended = False
                orchestrator.flight_ended_at_landing = False

                def calculate_score(position, orchestrator=orchestrator, calls=[0]):
                    calls[0] += 1
                    if calls[0] == 42:
                        orchestrator.flight_ended = True

                orchestrator.calculate_score.side_effect = calculate_score
                processor = self.processor(orchestrator, live)
                self.assertEqual(self.score(processor, 65), 42)
                self.assertEqual(orchestrator.calculate_score.call_count, 42)

    def test_scoring_goes_on_while_the_flight_is_not_over(self, *args):
        """Slow positions alone (after any gate event) do not stop the calculator: only the orchestrator's
        flight_ended does."""
        for live in (True, False):
            with self.subTest(live=live):
                orchestrator = MagicMock()
                orchestrator.has_any_gate_passed = True
                orchestrator.flight_ended = False
                processor = self.processor(orchestrator, live)
                self.assertEqual(self.score(processor, 200), 200)
                self.assertFalse(processor.track_terminated)
                self.assertEqual(orchestrator.calculate_score.call_count, 200)
