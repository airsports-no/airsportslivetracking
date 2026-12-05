#
import datetime

from display.models import Scorecard
from display.utilities.gate_definitions import (
    TURNPOINT,
    SECRETPOINT,
    TAKEOFF_GATE,
    LANDING_GATE,
    STARTINGPOINT,
    FINISHPOINT,
    DUMMY,
    UNKNOWN_LEG,
)
from display.utilities.task_types import AIRSPORT_CHALLENGE


NAME = "Air Sports Challenge 2023"
# The names before 2026-12-05 (the task type is spelled "Air Sports Challenge"). The shortcut name, the key the tasks
# and the API refer to the scorecard by, did not change.
OLD_NAME = "Air Sport Challenge 2023"


def rename_scorecards(old_name: str, new_name: str) -> None:
    """
    The original scorecard and the per-task copies ("<name>_<postfix>") that still carry exactly the old default name
    get the new one; customised names are left alone. A name that is taken already is not overwritten (the names are
    unique).
    """
    if not Scorecard.objects.filter(name=new_name).exists():
        Scorecard.objects.filter(name=old_name).update(name=new_name)
    for card in Scorecard.objects.filter(original=False, name__startswith=old_name + "_"):
        renamed = new_name + card.name[len(old_name) :]
        if not Scorecard.objects.filter(name=renamed).exists():
            Scorecard.objects.filter(pk=card.pk).update(name=renamed)


def get_default_scorecard():
    rename_scorecards(OLD_NAME, NAME)
    # Historical rename step for a genuinely fresh/very old environment that still has the
    # original name and no canonical row yet. Guarded on the canonical name not already
    # existing - Scorecard.name is unique, and once the canonical row exists (the normal case
    # after get_default_scorecard has run at least once) this would otherwise raise
    # IntegrityError. See migration 0170 for the one-time cleanup of the mismatched-target
    # duplicate this line used to create on every environment that had already been renamed.
    if not Scorecard.objects.filter(name=NAME).exists():
        Scorecard.objects.filter(name="Airsports Challenge 2023").update(name=NAME)

    regular_gate = {
        "extended_gate_width": 0,
        "bad_crossing_extended_gate_penalty": 0,
        "graceperiod_before": 2,
        "graceperiod_after": 2,
        "maximum_penalty": 200,
        "penalty_per_second": 2,
        "missed_penalty": 100,
        "backtracking_after_steep_gate_grace_period_seconds": 0,
        "backtracking_before_gate_grace_period_nm": 0.5,
        "backtracking_after_gate_grace_period_nm": 0.5,
        "missed_procedure_turn_penalty": 0,
        "included_fields": [
            [
                "Penalties",
                "penalty_per_second",
                "maximum_penalty",
                "missed_penalty",
            ],
            ["Time limits", "graceperiod_before", "graceperiod_after"],
        ],
    }
    gates = {
        TURNPOINT: regular_gate,
        SECRETPOINT: {
            "extended_gate_width": 0,
            "bad_crossing_extended_gate_penalty": 0,
            "graceperiod_before": 2,
            "graceperiod_after": 2,
            "maximum_penalty": 200,
            "penalty_per_second": 1,
            "missed_penalty": 100,
            "backtracking_after_steep_gate_grace_period_seconds": 0,
            "backtracking_before_gate_grace_period_nm": 0.5,
            "backtracking_after_gate_grace_period_nm": 0.5,
            "missed_procedure_turn_penalty": 0,
            "included_fields": [
                [
                    "Penalties",
                    "penalty_per_second",
                    "maximum_penalty",
                    "missed_penalty",
                ],
                ["Time limits", "graceperiod_before", "graceperiod_after"],
            ],
        },
        TAKEOFF_GATE: {
            "extended_gate_width": 0,
            "bad_crossing_extended_gate_penalty": 0,
            "graceperiod_after": 60,  # verified
            "graceperiod_before": 0,  # normalized: takeoff should always penalise being early
            "maximum_penalty": 200,  # verified
            "backtracking_after_steep_gate_grace_period_seconds": 0,
            "backtracking_after_gate_grace_period_nm": 0.5,
            "penalty_per_second": 200,  # verified
            "missed_penalty": 0,
            "missed_procedure_turn_penalty": 0,
            "included_fields": [
                ["Penalties", "maximum_penalty", "missed_penalty"],
                ["Time limits", "graceperiod_before", "graceperiod_after"],
            ],
        },
        LANDING_GATE: {
            "extended_gate_width": 0,
            "bad_crossing_extended_gate_penalty": 0,
            "graceperiod_before": 9999999999,
            "graceperiod_after": 0,
            "backtracking_after_steep_gate_grace_period_seconds": 0,
            "backtracking_after_gate_grace_period_nm": 0.5,
            "maximum_penalty": 0,
            "penalty_per_second": 0,
            "missed_penalty": 0,
            "missed_procedure_turn_penalty": 0,
            "included_fields": [["Penalties", "maximum_penalty", "missed_penalty"]],
        },
        STARTINGPOINT: {
            "extended_gate_width": 0.01,
            "bad_crossing_extended_gate_penalty": 0,
            "graceperiod_before": 2,  # verified
            "graceperiod_after": 2,  # verified
            "backtracking_after_steep_gate_grace_period_seconds": 0,
            "backtracking_after_gate_grace_period_nm": 0.5,
            "maximum_penalty": 200,  # verified
            "penalty_per_second": 2,  # verified
            "missed_penalty": 100,  # verified
            "missed_procedure_turn_penalty": 0,
            "included_fields": [
                [
                    "Penalties",
                    "penalty_per_second",
                    "maximum_penalty",
                    "missed_penalty",
                    "bad_crossing_extended_gate_penalty",
                ],
                ["Time limits", "graceperiod_before", "graceperiod_after"],
            ],
        },
        FINISHPOINT: dict(regular_gate),
        DUMMY: dict(regular_gate),
        UNKNOWN_LEG: dict(regular_gate),
    }

    scorecard, created = Scorecard.objects.update_or_create(
        name=NAME,
        defaults={
            "shortcut_name": "AirSport Challenge",
            "valid_from": datetime.datetime(2022, 1, 1, tzinfo=datetime.timezone.utc),
            "score_sorting_direction": "asc",
            "backtracking_penalty": 10,
            "backtracking_grace_time_seconds": 5,
            "backtracking_maximum_penalty": 100,
            "use_procedure_turns": False,
            "task_type": [AIRSPORT_CHALLENGE],
            "calculator": AIRSPORT_CHALLENGE,
            "corridor_maximum_penalty": -1,  # verified
            "corridor_outside_penalty": 1,  # verified
            "corridor_grace_time": 5,  # verified
            "prohibited_zone_penalty": 200,
            "prohibited_zone_grace_time": 5,
            "prohibited_zone_maximum": 0,
            "penalty_zone_grace_time": 5,
            "penalty_zone_penalty_per_second": 3,
            "penalty_zone_maximum": 100,
            "included_fields": [
                [
                    "Corridor penalties",
                    "corridor_grace_time",
                    "backtracking_penalty",
                    "corridor_outside_penalty",
                ],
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
                ["Initial score", "initial_score"],
            ],
        },
    )
    # Phase 2e of the scorecard-system review roadmap: gates are built as plain dicts and
    # written straight into config["gates"] - no more per-gate GateScore rows or the
    # signal-mirror round trip that used to require a refresh_from_db() at the end.
    scorecard.config["gates"] = gates
    scorecard.save(update_fields=["config"])
    return scorecard
