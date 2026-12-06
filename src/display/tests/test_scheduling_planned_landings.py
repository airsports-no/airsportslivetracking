from types import SimpleNamespace
from unittest import TestCase

import datetime

from display.contestant_scheduling.schedule_contestants import _finish_time_warnings, _planned_landings

UTC = datetime.timezone.utc


class TestPlannedLandings(TestCase):
    def test_a_flight_with_a_compiled_declaration_uses_its_compiled_landing(self):
        # Take-off 10:00; the route-derived duration says 10:40, the declared timing lands at 10:30.
        solver_landing = datetime.datetime(2026, 12, 20, 10, 40, tzinfo=UTC)
        declared_landing = datetime.datetime(2026, 12, 20, 10, 30, tzinfo=UTC)
        declared = SimpleNamespace(
            pk=1,
            contestanttaskconfiguration=SimpleNamespace(is_valid=True, compiled_gate_times_payload={"FP": "x"}),
            landing_time=declared_landing,
        )

        landings = _planned_landings([declared], {1: solver_landing})

        self.assertEqual(declared_landing, landings[1])

    def test_a_flight_without_a_compiled_configuration_uses_the_solver_duration(self):
        solver_landing = datetime.datetime(2026, 12, 20, 10, 40, tzinfo=UTC)
        plain = SimpleNamespace(pk=2, landing_time=datetime.datetime(2026, 12, 20, 9, 0, tzinfo=UTC))

        self.assertEqual(solver_landing, _planned_landings([plain], {2: solver_landing})[2])

    def test_no_false_late_warning_for_a_declared_flight(self):
        finish = datetime.datetime(2026, 12, 20, 10, 35, tzinfo=UTC)
        task = SimpleNamespace(finish_time=finish, contest=SimpleNamespace(time_zone=UTC))
        declared = SimpleNamespace(
            pk=1,
            contestanttaskconfiguration=SimpleNamespace(is_valid=True, compiled_gate_times_payload={"FP": "x"}),
            landing_time=datetime.datetime(2026, 12, 20, 10, 30, tzinfo=UTC),
            takeoff_time=datetime.datetime(2026, 12, 20, 10, 0, tzinfo=UTC),
        )
        landings = _planned_landings([declared], {1: datetime.datetime(2026, 12, 20, 10, 40, tzinfo=UTC)})

        self.assertEqual([], _finish_time_warnings(task, [declared], landings))
