#
import datetime

from display.default_scorecards.scorecard_upsert import upsert_default_scorecard
from display.models import Scorecard
from display.utilities.gate_definitions import GATE_TYPES
from display.utilities.task_types import POKER


# The free text before 2026-12-05 (it asked for the waypoints in order and for Gate Zones, neither of which the calculator
# uses): copies of the scorecard that still have exactly this are brought to the current text, customised ones are left
OLD_FREE_TEXT = """
<p>The crew must follow the order of the waypoints to receive the next card.  To make the waypoint more accessible, polygons (Gate Zone) can be used in the route editor. Overlap the Gate Zone with the Turning Point, it will then be automatically connected as a waypoint.</p>

<p>If the route contains one or several stops, it is recommended that the Tracking Stop Time should be expanded so that it ensures completion before the tracker time expires. For example, in the track "update" you can set "Minutes to landing" with the extra time needed to complete the competition. This must be done before crew registration, alternatively each one crew can be changed manually.</p>
            """

FREE_TEXT = """
<p>The crew receives a card the first time it flies through a waypoint of the route (its track passes within half the gate width of it), in any order. To make the waypoints more accessible, widen the gates in the route editor (More, Gate widths).</p>

<p>If the route contains one or several stops, it is recommended that the Tracking Stop Time should be expanded so that it ensures completion before the tracker time expires. For example, in the track "update" you can set "Minutes to landing" with the extra time needed to complete the competition. This must be done before crew registration, alternatively each one crew can be changed manually.</p>
            """


def get_default_scorecard():
    turning_point = {
        "extended_gate_width": 6,
        "bad_crossing_extended_gate_penalty": 0,
        "graceperiod_before": 2,
        "graceperiod_after": 2,
        "maximum_penalty": 0,
        "penalty_per_second": 0,
        "missed_penalty": 0,
        "missed_procedure_turn_penalty": 0,
        "backtracking_after_steep_gate_grace_period_seconds": 0,
    }
    # Every gate type gets the same config as the turning point.
    gates = {gate_type: dict(turning_point) for gate_type, friendly_name in GATE_TYPES}

    scorecard, created = upsert_default_scorecard(
        "Pilot Poker Run",
        {
            "shortcut_name": "Pilot Poker Run",
            "valid_from": datetime.datetime(2022, 1, 1, tzinfo=datetime.timezone.utc),
            "score_sorting_direction": "desc",
            "backtracking_penalty": 0,
            "backtracking_grace_time_seconds": 5,
            "use_procedure_turns": False,
            "task_type": [POKER],
            "calculator": POKER,
            "prohibited_zone_penalty": -200,
            "prohibited_zone_grace_time": 5,
            "prohibited_zone_maximum": 0,
            "penalty_zone_grace_time": 5,
            "penalty_zone_penalty_per_second": -3,
            "penalty_zone_maximum": 0,
            "included_fields": [
                [
                    "Prohibited zone",
                    "prohibited_zone_grace_time",
                    "prohibited_zone_penalty",
                ],
                [
                    "Penalty zone",
                    "penalty_zone_grace_time",
                    "penalty_zone_penalty_per_second",
                    "penalty_zone_maximum",
                ],
            ],
            "free_text": FREE_TEXT,
        },
        old_names=("Poker run",),
    )
    # Phase 2e of the scorecard-system review roadmap: gates are built as plain dicts and
    # written straight into config["gates"] - no more per-gate GateScore rows or the
    # signal-mirror round trip that used to require a refresh_from_db() at the end.
    scorecard.config["gates"] = gates
    scorecard.save(update_fields=["config"])
    # Every task has its own copy of the scorecard (Scorecard.copy), which keeps the text it was made with
    Scorecard.objects.filter(original=False, calculator=POKER, free_text=OLD_FREE_TEXT).update(free_text=FREE_TEXT)
    return scorecard
