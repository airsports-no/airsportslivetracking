import datetime
from types import SimpleNamespace
from unittest.mock import patch

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from display.contestant_scheduling.schedule_contestants import (
    _build_default_declaration_payload,
    schedule_and_create_contestants,
)
from display.default_scorecards.create_scorecards import create_scorecards
from display.models import (
    Aeroplane,
    Contest,
    ContestantTaskConfiguration,
    ContestTeam,
    Contestant,
    Crew,
    EditableRoute,
    NavigationTask,
    Person,
    Route,
    Scorecard,
    Team,
)
from display.services.contestant_task_compiler import ContestantTaskCompiler
from display.utilities.task_types import CONTRACT_NAVIGATION_TIME_CONTROLS
from utilities.mock_utilities import TraccarMock


@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestContractNavigationScheduler(TestCase):
    def setUp(self):
        create_scorecards()
        self.scorecard = Scorecard.get_originals().get(shortcut_name="FAI Precision")
        self.contest = Contest.objects.create(
            name="Scheduler Contest",
            time_zone="Europe/Oslo",
            start_time=datetime.datetime(2026, 8, 1, 9, 0, tzinfo=datetime.timezone.utc),
            finish_time=datetime.datetime(2026, 8, 1, 17, 0, tzinfo=datetime.timezone.utc),
            location="60.0,11.0",
        )
        self.navigation_task = NavigationTask.objects.create(
            name="Scheduled Contract Task",
            contest=self.contest,
            route=Route.objects.create(name="Scheduled Route", waypoints=[], takeoff_gates=[], landing_gates=[]),
            original_scorecard=self.scorecard,
            start_time=datetime.datetime(2026, 8, 1, 9, 0, tzinfo=datetime.timezone.utc),
            finish_time=datetime.datetime(2026, 8, 1, 17, 0, tzinfo=datetime.timezone.utc),
            task_subtype=CONTRACT_NAVIGATION_TIME_CONTROLS,
            task_config={"contract_time_seconds": 600},
            wind_speed=0,
            wind_direction=0,
            minutes_to_starting_point=5,
            minutes_to_landing=5,
        )
        self.navigation_task.editable_route = None
        self.navigation_task.save(update_fields=["editable_route"])

        pilot = Person.objects.create(first_name="Pilot", last_name="Scheduled", email="scheduled@example.com")
        team = Team.objects.create(
            crew=Crew.objects.create(member1=pilot),
            aeroplane=Aeroplane.objects.create(registration="LN-SCHED"),
        )
        self.contest_team = ContestTeam.objects.create(contest=self.contest, team=team, air_speed=70)

    @patch("display.contestant_scheduling.schedule_contestants._build_default_declaration_payload")
    @patch("display.contestant_scheduling.schedule_contestants.calculate_and_get_relative_gate_times")
    @patch("display.contestant_scheduling.schedule_contestants.Solver")
    def test_scheduler_creates_contract_configuration_for_new_contestant(
        self,
        mock_solver,
        mock_gate_times,
        mock_default_payload,
        *_args,
    ):
        first_takeoff_time = datetime.datetime(2026, 8, 1, 10, 0, tzinfo=datetime.timezone.utc)
        mock_gate_times.return_value = [("SP", datetime.timedelta()), ("FP", datetime.timedelta(minutes=30))]
        mock_default_payload.return_value = {"declared_sequence": ["A", "MP", "C", "FP"], "declared_t_seconds": 600}
        mock_solver.return_value.optimisation_messages = []
        mock_solver.return_value.schedule_teams.return_value = [
            SimpleNamespace(
                pk=self.contest_team.pk,
                start_time=first_takeoff_time,
                flight_time=30,
                frozen=False,
            )
        ]

        success, messages = schedule_and_create_contestants(
            navigation_task=self.navigation_task,
            contest_teams_pks=[self.contest_team.pk],
            first_takeoff_time=first_takeoff_time,
            tracker_leadtime_minutes=15,
            aircraft_switch_time_minutes=30,
            tracker_switch_time=15,
            minimum_start_interval=5,
            minimum_finish_interval=2,
            crew_switch_time=15,
            optimise=False,
        )

        self.assertTrue(success)
        self.assertEqual([], messages)
        contestant = Contestant.objects.get(navigation_task=self.navigation_task, team=self.contest_team.team)
        self.assertEqual(
            contestant.contestanttaskconfiguration.declaration_payload,
            {"declared_sequence": ["A", "MP", "C", "FP"], "declared_t_seconds": 600},
        )

    @patch("display.contestant_scheduling.schedule_contestants._build_default_declaration_payload")
    @patch("display.contestant_scheduling.schedule_contestants.calculate_and_get_relative_gate_times")
    @patch("display.contestant_scheduling.schedule_contestants.Solver")
    def test_scheduler_reuses_existing_contestant_and_refreshes_configuration(
        self,
        mock_solver,
        mock_gate_times,
        mock_default_payload,
        *_args,
    ):
        first_takeoff_time = datetime.datetime(2026, 8, 1, 10, 0, tzinfo=datetime.timezone.utc)
        existing = Contestant.objects.create(
            navigation_task=self.navigation_task,
            team=self.contest_team.team,
            contestant_number=1,
            takeoff_time=first_takeoff_time + datetime.timedelta(minutes=1),
            tracker_start_time=first_takeoff_time - datetime.timedelta(minutes=9),
            finished_by_time=first_takeoff_time + datetime.timedelta(hours=1),
            air_speed=70,
            minutes_to_starting_point=5,
            wind_speed=0,
            wind_direction=0,
        )
        mock_gate_times.return_value = [("SP", datetime.timedelta()), ("FP", datetime.timedelta(minutes=30))]
        mock_default_payload.return_value = {"declared_sequence": ["B", "MP", "D", "FP"], "declared_t_seconds": 600}
        mock_solver.return_value.optimisation_messages = []
        mock_solver.return_value.schedule_teams.return_value = [
            SimpleNamespace(
                pk=self.contest_team.pk,
                start_time=first_takeoff_time,
                flight_time=30,
                frozen=False,
            )
        ]

        success, _messages = schedule_and_create_contestants(
            navigation_task=self.navigation_task,
            contest_teams_pks=[self.contest_team.pk],
            first_takeoff_time=first_takeoff_time,
            tracker_leadtime_minutes=15,
            aircraft_switch_time_minutes=30,
            tracker_switch_time=15,
            minimum_start_interval=5,
            minimum_finish_interval=2,
            crew_switch_time=15,
            optimise=False,
        )

        self.assertTrue(success)
        existing.refresh_from_db()
        self.assertEqual(
            existing.contestanttaskconfiguration.declaration_payload,
            {"declared_sequence": ["B", "MP", "D", "FP"], "declared_t_seconds": 600},
        )

    @patch("display.contestant_scheduling.schedule_contestants.calculate_and_get_relative_gate_times")
    @patch("display.contestant_scheduling.schedule_contestants.Solver")
    def test_rescheduling_keeps_the_saved_partial_declaration_of_a_contestant(self, mock_solver, mock_gate_times, *_args):
        first_takeoff_time = datetime.datetime(2026, 8, 1, 10, 0, tzinfo=datetime.timezone.utc)
        existing = Contestant.objects.create(
            navigation_task=self.navigation_task,
            team=self.contest_team.team,
            contestant_number=1,
            takeoff_time=first_takeoff_time + datetime.timedelta(minutes=1),
            tracker_start_time=first_takeoff_time - datetime.timedelta(minutes=9),
            finished_by_time=first_takeoff_time + datetime.timedelta(hours=1),
            air_speed=70,
            minutes_to_starting_point=5,
            wind_speed=0,
            wind_direction=0,
        )
        # Partial: the period T is missing, so the declaration is not valid and the contestant is not locked
        declaration = {"declared_sequence": ["MP", "FP"]}
        ContestantTaskCompiler(existing).compile(declaration_payload=declaration, force=True)
        self.assertFalse(existing.contestanttaskconfiguration.is_valid)
        mock_gate_times.return_value = [("SP", datetime.timedelta()), ("FP", datetime.timedelta(minutes=30))]
        mock_solver.return_value.optimisation_messages = []
        mock_solver.return_value.schedule_teams.return_value = [
            SimpleNamespace(pk=self.contest_team.pk, start_time=first_takeoff_time, flight_time=30, frozen=False)
        ]

        success, _messages = schedule_and_create_contestants(
            navigation_task=self.navigation_task,
            contest_teams_pks=[self.contest_team.pk],
            first_takeoff_time=first_takeoff_time,
            tracker_leadtime_minutes=15,
            aircraft_switch_time_minutes=30,
            tracker_switch_time=15,
            minimum_start_interval=5,
            minimum_finish_interval=2,
            crew_switch_time=15,
            optimise=False,
        )

        self.assertTrue(success)
        configuration = ContestantTaskConfiguration.objects.get(contestant__navigation_task=self.navigation_task)
        self.assertEqual(declaration, configuration.declaration_payload)

    @patch("display.contestant_scheduling.schedule_contestants.calculate_and_get_relative_gate_times")
    @patch("display.contestant_scheduling.schedule_contestants.Solver")
    def test_an_unlocked_contestant_with_a_complete_declaration_gets_its_starting_order_number(
        self, mock_solver, mock_gate_times, *_args
    ):
        first_takeoff_time = datetime.datetime(2026, 8, 1, 10, 0, tzinfo=datetime.timezone.utc)
        existing = Contestant.objects.create(
            navigation_task=self.navigation_task,
            team=self.contest_team.team,
            contestant_number=7,
            takeoff_time=first_takeoff_time + datetime.timedelta(minutes=1),
            tracker_start_time=first_takeoff_time - datetime.timedelta(minutes=9),
            finished_by_time=first_takeoff_time + datetime.timedelta(hours=1),
            air_speed=70,
            minutes_to_starting_point=5,
            wind_speed=0,
            wind_direction=0,
        )
        self.navigation_task.editable_route = EditableRoute.objects.create(
            name="Declaration primitives",
            route={
                "type": "FeatureCollection",
                "features": [
                    {"type": "Feature", "properties": {"featureType": "route_path"}, "geometry": {"type": "LineString", "coordinates": [[11.0, 60.0], [11.1, 60.1]]}},
                    *[
                        {
                            "type": "Feature",
                            "properties": {"id": f"wp-{name}", "name": name, "pointType": point_type, "featureType": "route_waypoint", "width": 1852, "isTiming": True, "isPassing": True, "sequence": sequence},
                            "geometry": {"type": "Point", "coordinates": coordinates},
                        }
                        for sequence, (name, point_type, coordinates) in enumerate(
                            [("SP", "sp", [11.0, 60.0]), ("MP", "tp", [11.05, 60.05]), ("FP", "fp", [11.1, 60.1])]
                        )
                    ],
                    {"type": "Feature", "properties": {"id": "cat-1", "name": "A", "pointType": "tp", "featureType": "catalogue_turnpoint"}, "geometry": {"type": "Point", "coordinates": [11.2, 60.2]}},
                ],
            },
        )
        self.navigation_task.save(update_fields=["editable_route"])
        declaration = {"declared_sequence": ["MP", "FP"], "declared_t_seconds": 600}
        ContestantTaskCompiler(existing).compile(declaration_payload=declaration, force=True)
        # The organiser has unlocked it again (clear_declaration does, or the toggle) while the declaration stays
        Contestant.objects.filter(pk=existing.pk).update(schedule_locked=False)
        self.assertTrue(ContestantTaskConfiguration.objects.get(contestant=existing).is_valid, ContestantTaskConfiguration.objects.get(contestant=existing).validation_errors)
        mock_gate_times.return_value = [("SP", datetime.timedelta()), ("FP", datetime.timedelta(minutes=30))]
        mock_solver.return_value.optimisation_messages = []
        mock_solver.return_value.schedule_teams.return_value = [
            SimpleNamespace(pk=self.contest_team.pk, start_time=first_takeoff_time, flight_time=30, frozen=False)
        ]

        schedule_and_create_contestants(
            navigation_task=self.navigation_task,
            contest_teams_pks=[self.contest_team.pk],
            first_takeoff_time=first_takeoff_time,
            tracker_leadtime_minutes=15,
            aircraft_switch_time_minutes=30,
            tracker_switch_time=15,
            minimum_start_interval=5,
            minimum_finish_interval=2,
            crew_switch_time=15,
            optimise=False,
        )

        contestant = self.navigation_task.contestant_set.get()
        self.assertEqual(1, contestant.contestant_number)
        self.assertEqual(declaration, contestant.contestanttaskconfiguration.declaration_payload)

    def test_compiling_from_the_saved_declaration_holds_the_configuration_row_until_it_has_saved(self, *_args):
        # A declaration cleared or changed in another request between the read and the save would be written over with
        # what was read. The row is therefore locked in the same transaction as the compile; another connection's write
        # waits for it, which a single-connection test cannot show, so this shows that the lock is taken and held.
        contestant = Contestant.objects.create(
            navigation_task=self.navigation_task,
            team=self.contest_team.team,
            contestant_number=1,
            takeoff_time=datetime.datetime(2026, 8, 1, 10, 0, tzinfo=datetime.timezone.utc),
            tracker_start_time=datetime.datetime(2026, 8, 1, 9, 45, tzinfo=datetime.timezone.utc),
            finished_by_time=datetime.datetime(2026, 8, 1, 11, 0, tzinfo=datetime.timezone.utc),
            air_speed=70,
            minutes_to_starting_point=5,
            wind_speed=0,
            wind_direction=0,
        )
        compiler = ContestantTaskCompiler(contestant)
        compiler.compile(declaration_payload={"declared_sequence": ["MP", "FP"]}, force=True)
        seen = {}
        real_compile = ContestantTaskCompiler.compile

        def compile_and_look(this, declaration_payload=None, force=False):
            seen["atomic"] = connection.in_atomic_block
            seen["payload"] = declaration_payload
            seen["queries"] = [q["sql"] for q in connection.queries_log]
            return real_compile(this, declaration_payload=declaration_payload, force=force)

        with CaptureQueriesContext(connection), patch.object(ContestantTaskCompiler, "compile", compile_and_look):
            compiler.compile_keeping_declaration()
        self.assertTrue(seen["atomic"])
        self.assertEqual({"declared_sequence": ["MP", "FP"]}, seen["payload"])
        self.assertTrue(any("for update" in sql.lower() and "contestanttaskconfiguration" in sql for sql in seen["queries"]))

    def test_build_default_declaration_payload_always_returns_empty(self, *_args):
        # Scheduler-created contestants requiring a contract-navigation declaration start
        # genuinely undeclared - no placeholder sequence is synthesized (see the function's
        # docstring for why), regardless of what the route's catalogue turnpoints look like.
        self.assertEqual(_build_default_declaration_payload(self.navigation_task), {})
