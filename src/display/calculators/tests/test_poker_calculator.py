import datetime
from unittest.mock import MagicMock, patch
from django.test import TransactionTestCase
from display.calculators.poker_calculator import PokerCalculator
from display.calculators.calculator import OrchestratorState, PokerGatePassedEvent
from display.models import Contest, NavigationTask, Contestant, Team, Crew, Person, Aeroplane, PlayingCard, Route, ContestantTrack
from display.models.contestant_utility_models import ContestantReceivedPosition
from display.utilities.coordinate_utilities import Projector
from utilities.mock_utilities import TraccarMock
from queue import Queue

@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.calculators.contestant_processor.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
@patch("websocket_channels.WebsocketFacade")
class TestPokerCalculator(TransactionTestCase):

    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.calculators.contestant_processor.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    @patch("websocket_channels.WebsocketFacade")
    def setUp(self, *args):
        from display.default_scorecards import default_scorecard_poker_run
        self.scorecard = default_scorecard_poker_run.get_default_scorecard()
        
        self.contest = Contest.objects.create(
            name="Poker Run Contest",
            start_time=datetime.datetime.now(datetime.timezone.utc),
            finish_time=datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5),
            time_zone="Europe/Oslo",
        )
        
        self.route = Route.objects.create(name="Poker Route")
        from display.waypoint import Waypoint as WP
        self.wp1 = WP("WP1")
        self.wp1.latitude = 60.0
        self.wp1.longitude = 11.0
        self.wp1.type = "tp"
        self.wp1.width = 0.5 # 0.5 NM
        self.wp1.gate_line = [[60.0, 10.9], [60.0, 11.1]]
        
        self.route.waypoints = [self.wp1]
        self.route.save()
        
        self.nav_task = NavigationTask.create(
            name="Poker Task",
            route=self.route,
            original_scorecard=self.scorecard,
            contest=self.contest,
            start_time=self.contest.start_time,
            finish_time=self.contest.finish_time,
        )
        
        self.person = Person.objects.create(first_name="Pilot", last_name="One", email="pilot@test.com")
        self.crew = Crew.objects.create(member1=self.person)
        self.aeroplane = Aeroplane.objects.create(registration="LN-TEST")
        self.team = Team.objects.create(crew=self.crew, aeroplane=self.aeroplane)
        
        self.contestant = Contestant.objects.create(
            navigation_task=self.nav_task,
            team=self.team,
            takeoff_time=self.contest.start_time,
            tracker_start_time=self.contest.start_time,
            finished_by_time=self.contest.finish_time,
            contestant_number=1,
            air_speed=100,
        )
        
        # Ensure gate_times is populated
        self.contestant.gate_times = {"WP1": self.contestant.takeoff_time}
        self.contestant.save()

        self.queue = Queue()
        self.projector = Projector(60.0, 11.0)
        
        self.calculator = PokerCalculator(
            contestant=self.contestant,
            scorecard=self.scorecard,
            route=self.route,
            score_processing_queue=self.queue,
            live_processing=True,
            projector=self.projector
        )

    def test_poker_gate_passed_logic(self, *args):
        # 1. Create a position inside the gate (at the center)
        pos = ContestantReceivedPosition.objects.create(
            contestant=self.contestant,
            latitude=60.0,
            longitude=11.0,
            time=self.contestant.takeoff_time
        )
        # Project it
        proj = self.projector.project_point(pos.latitude, pos.longitude)
        pos.projected_x = proj.projected_x
        pos.projected_y = proj.projected_y
        
        state = OrchestratorState(
            last_gate=None,
            last_visible_gate=None,
            next_gate=None,
            in_range_of_gate=None,
            projector=self.projector,
            has_passed_finishpoint=False,
            recalculation_completed=False
        )
        
        # 2. Check enroute logic (which calls check_distance)
        events = self.calculator.calculate_enroute([pos], state)
        
        self.assertEqual(len(events), 1)
        self.assertIsInstance(events[0], PokerGatePassedEvent)
        self.assertEqual(events[0].gate.name, "WP1")
        
        # 3. Handle the event
        # This will trigger PlayingCard.add_contestant_card
        self.calculator.on_poker_gate_passed(events[0])
        
        # 4. Verify a card was assigned
        self.assertEqual(PlayingCard.objects.filter(contestant=self.contestant).count(), 1)
        card = PlayingCard.objects.get(contestant=self.contestant)
        self.assertEqual(card.waypoint_name, "WP1")
        
        # 5. Verify serialization doesn't crash (Regression for the AttributeError)
        from websocket_channels import serialize_playing_card
        serialized = serialize_playing_card(card)
        self.assertEqual(serialized["gate"], "WP1")
        self.assertEqual(serialized["card_string"], card.card)
        self.assertEqual(serialized["card_value"], card.rank)
        self.assertEqual(serialized["card_suit"], card.suit)

    def test_poker_gate_passed_only_once(self, *args):
        # Ensure that passing the same gate twice only awards one card
        pos = ContestantReceivedPosition.objects.create(
            contestant=self.contestant,
            latitude=60.0,
            longitude=11.0,
            time=self.contestant.takeoff_time
        )
        proj = self.projector.project_point(pos.latitude, pos.longitude)
        pos.projected_x = proj.projected_x
        pos.projected_y = proj.projected_y
        
        state = OrchestratorState(
            last_gate=None,
            last_visible_gate=None,
            next_gate=None,
            in_range_of_gate=None,
            projector=self.projector,
            has_passed_finishpoint=False,
            recalculation_completed=False
        )
        
        # First pass
        events1 = self.calculator.calculate_enroute([pos], state)
        self.assertEqual(len(events1), 1)
        self.calculator.on_poker_gate_passed(events1[0])
        
        # Second pass (same position)
        events2 = self.calculator.calculate_enroute([pos], state)
        self.assertEqual(len(events2), 0)
        
        self.assertEqual(PlayingCard.objects.filter(contestant=self.contestant).count(), 1)

    def _state(self):
        return OrchestratorState(
            last_gate=None,
            last_visible_gate=None,
            next_gate=None,
            in_range_of_gate=None,
            projector=self.projector,
            has_passed_finishpoint=False,
            recalculation_completed=False,
        )

    def _position(self, east_m, north_m, seconds):
        """An unsaved position east_m / north_m metres from the gate centre, `seconds` after the takeoff time."""
        import math

        latitude = 60.0 + north_m / 111195.0
        longitude = 11.0 + east_m / (111195.0 * math.cos(math.radians(60.0)))
        position = ContestantReceivedPosition(
            contestant=self.contestant,
            latitude=latitude,
            longitude=longitude,
            time=self.contestant.takeoff_time + datetime.timedelta(seconds=seconds),
        )
        projected = self.projector.project_point(latitude, longitude)
        position.projected_x = projected.projected_x
        position.projected_y = projected.projected_y
        return position

    def _fly(self, positions):
        """Feed the positions one by one as the orchestrator does; returns all events."""
        track = []
        events = []
        state = self._state()
        for position in positions:
            track.append(position)
            events.extend(self.calculator.calculate_enroute(track, state))
        return events

    def _narrow_gate(self, radius_m=25):
        self.calculator.gates[0].gate_radius = radius_m

    def test_sparse_track_across_narrow_gate_deals_the_card(self, *args):
        self._narrow_gate()
        # 100 m/s, one position every 2 s: positions 100 m either side of the centre, none inside the 25 m circle.
        events = self._fly([self._position(-300, 3, 0), self._position(-100, 3, 2), self._position(100, 3, 4)])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].gate.name, "WP1")
        # The recorded time is the interpolated closest approach, half way between the two positions.
        expected = self.contestant.takeoff_time + datetime.timedelta(seconds=3)
        self.assertAlmostEqual((events[0].passing_time - expected).total_seconds(), 0, delta=0.1)
        self.calculator.on_poker_gate_passed(events[0])
        self.assertEqual(PlayingCard.objects.filter(contestant=self.contestant).count(), 1)

    def test_track_passing_just_outside_deals_nothing(self, *args):
        self._narrow_gate()
        events = self._fly([self._position(-300, 30, 0), self._position(-100, 30, 2), self._position(100, 30, 4)])
        self.assertEqual(events, [])

    def test_gap_in_reception_is_not_bridged(self, *args):
        self._narrow_gate()
        events = self._fly([self._position(-300, 0, 0), self._position(300, 0, 120)])
        self.assertEqual(events, [])

    def test_implausible_jump_is_not_bridged(self, *args):
        self._narrow_gate()
        events = self._fly([self._position(-5000, 0, 0), self._position(5000, 0, 2)])
        self.assertEqual(events, [])

    def test_gate_passed_by_segment_is_dealt_only_once(self, *args):
        self._narrow_gate()
        events = self._fly(
            [
                self._position(-300, 0, 0),
                self._position(300, 0, 6),
                self._position(-300, 0, 12),  # back across the gate
                self._position(300, 0, 18),
            ]
        )
        self.assertEqual(len(events), 1)
        self.calculator.on_poker_gate_passed(events[0])
        self.calculator.on_poker_gate_passed(events[0])
        self.assertEqual(PlayingCard.objects.filter(contestant=self.contestant).count(), 1)

    def test_the_card_is_dated_at_the_crossing_live_and_in_recalculation(self, *args):
        """
        The card's score log entry and map annotation carry the time the gate was crossed, not the time the calculator
        ran: a flight scored afterwards (uploaded track, recalculation) must be dated like the same flight scored live,
        or the map's replay deals nothing during the flight.
        """
        from display.models import ScoreLogEntry, TrackAnnotation

        expected = self.contestant.takeoff_time + datetime.timedelta(seconds=3)
        dated = {}
        for live_processing in (True, False):
            PlayingCard.objects.filter(contestant=self.contestant).delete()
            ScoreLogEntry.objects.filter(contestant=self.contestant).delete()
            TrackAnnotation.objects.filter(contestant=self.contestant).delete()
            self.calculator = PokerCalculator(
                contestant=self.contestant,
                scorecard=self.scorecard,
                route=self.route,
                score_processing_queue=Queue(),
                live_processing=live_processing,
                projector=self.projector,
            )
            self._narrow_gate()
            events = self._fly([self._position(-300, 3, 0), self._position(-100, 3, 2), self._position(100, 3, 4)])
            self.assertEqual(len(events), 1)
            self.calculator.on_poker_gate_passed(events[0])
            entry = ScoreLogEntry.objects.get(contestant=self.contestant, gate="WP1")
            annotation = TrackAnnotation.objects.get(contestant=self.contestant, score_log_entry=entry)
            self.assertAlmostEqual((entry.time - expected).total_seconds(), 0, delta=0.1)
            self.assertEqual(annotation.time, entry.time)
            # The card itself carries the time too, for the replay's hand (sent with it to the map)
            card = PlayingCard.objects.get(contestant=self.contestant)
            self.assertEqual(card.time, entry.time)
            from websocket_channels import serialize_playing_card

            self.assertEqual(serialize_playing_card(card)["time"], entry.time)
            dated[live_processing] = entry.time
        self.assertEqual(dated[True], dated[False])

    def test_a_card_dealt_by_hand_without_a_time_is_dated_now(self, *args):
        from display.models import ScoreLogEntry

        before = datetime.datetime.now(datetime.timezone.utc)
        PlayingCard.add_contestant_card(self.contestant, "As", "WP1", 0)
        entry = ScoreLogEntry.objects.get(contestant=self.contestant, gate="WP1")
        self.assertGreaterEqual(entry.time, before)

    def test_gates_crossed_by_one_segment_are_dealt_in_crossing_order(self, *args):
        """
        A segment that crosses two gates against the route's order: the events, and so the cards and their score
        changes, come in the order the gates were crossed, the same live and in recalculation.
        """
        import copy

        from display.models import ScoreLogEntry

        for live_processing in (True, False):
            PlayingCard.objects.filter(contestant=self.contestant).delete()
            ScoreLogEntry.objects.filter(contestant=self.contestant).delete()
            self.calculator = PokerCalculator(
                contestant=self.contestant,
                scorecard=self.scorecard,
                route=self.route,
                score_processing_queue=Queue(),
                live_processing=live_processing,
                projector=self.projector,
            )
            first = self.calculator.gates[0]
            first.gate_radius = 25
            # WP2, after WP1 in the route, lies 200 m east of WP1: a segment flown westwards crosses WP2 first.
            second = copy.copy(first)
            second.name = "WP2"
            second.center_x = first.center_x + 200
            self.calculator.gates.append(second)
            self.calculator.waypoint_names.append("WP2")
            events = self._fly([self._position(300, 0, 0), self._position(-100, 0, 4)])
            self.assertEqual([event.gate.name for event in events], ["WP2", "WP1"])
            self.assertLess(events[0].passing_time, events[1].passing_time)
            for event in events:
                self.calculator.on_poker_gate_passed(event)
            entries = list(ScoreLogEntry.objects.filter(contestant=self.contestant).order_by("pk"))
            self.assertEqual([entry.gate for entry in entries], ["WP2", "WP1"])
            self.assertLess(entries[0].time, entries[1].time)
