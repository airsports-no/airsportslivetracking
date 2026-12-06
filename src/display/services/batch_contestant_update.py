"""
Changing the wind and/or shifting the times of several flights of a task at once (the "Batch update" of the task page).

All of it is one transaction: a flight that cannot take the change (a rule of ``Contestant.clean``, a wind that leaves no
ground speed) stops the whole batch with a message and nothing is changed. Flights that may not be changed at all (the
calculator is running, about to start, or has started, or the flight has a track or a score) are left alone and reported with
the reason. Each changed flight is saved once, so its old flight order is removed once (display.signals).

A flight whose wind changed gets a new finish: the planned duration under the new wind, plus the margin of
display.services.tracking_window, from its take-off. An adaptive-start flight has no fixed take-off, so its window keeps its
length.
"""

import datetime
from typing import Callable, List, Optional

from django.core.exceptions import ValidationError
from django.db import transaction

from display.models import Contest, Contestant, NavigationTask
from display.services import tracking_window


class BatchUpdateRefused(Exception):
    """The batch cannot be made; nothing was changed."""


def _may_not_be_changed(contestant: Contestant, is_busy: Callable[[int], bool]) -> Optional[str]:
    from display.contestant_scheduling.schedule_contestants import has_flown

    if is_busy(contestant.pk):
        return "its calculator is running or about to start"
    if has_flown(contestant):
        return "the flight has started, or has a track or a score"
    return None


def _label(contestant: Contestant) -> str:
    pilot = contestant.team.crew.member1
    name = f"{pilot.first_name} {pilot.last_name}".strip() if pilot else "no pilot"
    return f"#{contestant.contestant_number} {name}"


def apply_batch_update(
    navigation_task: NavigationTask,
    contestant_ids: List[int],
    update_wind: bool,
    wind_speed: Optional[float],
    wind_direction: Optional[float],
    shift: Optional[datetime.timedelta],
    is_busy: Callable[[int], bool],
) -> dict:
    from display.contestant_scheduling.schedule_contestants import _flight_minutes, scheduling_flights

    selected = set(contestant_ids)
    skipped = []
    cache = {}
    updated = 0
    notes = []
    with transaction.atomic():
        # The contest's lock first, the one a scheduling run takes before it reads its planning inputs again and writes
        # (_lock_and_recheck), and only then the flights: a change is either seen by that run (which asks for confirmation
        # again) or made after it.
        Contest.objects.select_for_update().get(pk=navigation_task.contest_id)
        flights = [c for c in scheduling_flights(navigation_task) if c.pk in selected]
        if {c.pk for c in flights} != selected:
            raise BatchUpdateRefused("Some of the selected flights do not belong to this task.")
        for contestant in flights:
            reason = _may_not_be_changed(contestant, is_busy)
            if reason is not None:
                skipped.append({"id": contestant.pk, "label": _label(contestant), "reason": reason})
                continue
            if update_wind:
                contestant.wind_speed = wind_speed
                contestant.wind_direction = wind_direction
                contestant.predefined_gate_times = None
            if shift is not None:
                contestant.tracker_start_time += shift
                contestant.takeoff_time += shift
                contestant.finished_by_time += shift
                contestant.predefined_gate_times = None
            if update_wind and not contestant.adaptive_start:
                if (wind_speed or 0) >= (contestant.air_speed or 0):
                    raise BatchUpdateRefused(
                        f"{_label(contestant)}: a wind of {wind_speed:g} kt leaves no ground speed at the flight's "
                        f"airspeed of {contestant.air_speed:g} kt."
                    )
                try:
                    duration = _flight_minutes(
                        navigation_task,
                        contestant.air_speed,
                        wind_speed,
                        wind_direction,
                        contestant.minutes_to_starting_point,
                        cache,
                    )
                except ValidationError:
                    # No route to plan the duration from: the finish stays as it is
                    duration = None
                    if "no_duration" not in cache:
                        cache["no_duration"] = True
                        notes.append(
                            "The task has no route to work out a flight time from, so the finish times were not recalculated."
                        )
                if duration is not None:
                    contestant.finished_by_time = tracking_window.finished_by_time(
                        contestant.takeoff_time + datetime.timedelta(minutes=duration)
                    )
            try:
                contestant.save()
            except ValidationError as error:
                raise BatchUpdateRefused(f"{_label(contestant)}: {' '.join(error.messages)}") from error
            updated += 1
    return {"updated": updated, "skipped": skipped, "notes": notes}
