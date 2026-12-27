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


class NoGroundSpeed(Exception):
    """The wind is at least the flight's airspeed: there is no flight time to work out."""


NO_DURATION_NOTE = "The task has no route to work out a flight time from, so the finish times were not recalculated."


def recalculated_finish(
    navigation_task: NavigationTask, contestant: Contestant, cache: dict
) -> Optional[datetime.datetime]:
    """
    The finish a flight gets when its wind (or anything else its planned duration depends on: airspeed, minutes to the
    starting point) changes: the planned duration from its take-off, plus the margin of display.services.tracking_window.
    Used by the batch update and by saving a single flight (ContestantViewSet.update), so both give the same finish.

    None when the finish stays as it is: an adaptive-start flight (no fixed take-off; its window keeps its length), or a task
    without a route to plan a duration from (then cache["no_duration"] is set). Raises NoGroundSpeed when the wind leaves no
    ground speed at the flight's airspeed.
    """
    from display.contestant_scheduling.schedule_contestants import _flight_minutes

    if contestant.adaptive_start:
        return None
    if (contestant.wind_speed or 0) >= (contestant.air_speed or 0):
        raise NoGroundSpeed(
            f"a wind of {contestant.wind_speed or 0:g} kt leaves no ground speed at the flight's airspeed of "
            f"{contestant.air_speed or 0:g} kt."
        )
    try:
        duration = _flight_minutes(
            navigation_task,
            contestant.air_speed,
            contestant.wind_speed,
            contestant.wind_direction,
            contestant.minutes_to_starting_point,
            cache,
        )
    except ValidationError:
        cache["no_duration"] = True
        return None
    return tracking_window.finished_by_time(contestant.takeoff_time + datetime.timedelta(minutes=duration))


def may_not_be_changed(contestant: Contestant, is_busy: Callable[[int], bool]) -> Optional[str]:
    """
    Why a flight may not be changed, deleted or re-timed by a bulk action (None when it may): the batch update, Clear
    contestants and the recalculated finish of a saved flight all use this rule. It is the scheduler's has_flown (the calculator
    has started, or the flight has a track, a score or a gate passing) plus a calculator that is running or about to start.
    """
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
    from display.contestant_scheduling.schedule_contestants import scheduling_flights

    if shift is not None:
        # A shift in fractional minutes is made in whole seconds
        shift = datetime.timedelta(seconds=round(shift.total_seconds()))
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
            reason = may_not_be_changed(contestant, is_busy)
            if reason is not None:
                skipped.append({"id": contestant.pk, "label": _label(contestant), "reason": reason})
                continue
            if update_wind:
                contestant.wind_speed = wind_speed
                contestant.wind_direction = wind_direction
                contestant.predefined_gate_times = None
            if shift is not None:
                # Whole seconds, as the finish worked out below and every other flight time (display.services.tracking_window):
                # the finish rounded up, so the window does not close early
                contestant.tracker_start_time = tracking_window.whole_seconds(contestant.tracker_start_time + shift)
                contestant.takeoff_time = tracking_window.whole_seconds(contestant.takeoff_time + shift)
                contestant.finished_by_time = tracking_window.whole_seconds_up(contestant.finished_by_time + shift)
                contestant.predefined_gate_times = None
            if update_wind:
                try:
                    finish = recalculated_finish(navigation_task, contestant, cache)
                except NoGroundSpeed as error:
                    raise BatchUpdateRefused(f"{_label(contestant)}: {error}") from error
                if finish is not None:
                    contestant.finished_by_time = finish
                elif cache.get("no_duration") and "no_duration_noted" not in cache:
                    cache["no_duration_noted"] = True
                    notes.append(NO_DURATION_NOTE)
            try:
                contestant.save()
            except ValidationError as error:
                raise BatchUpdateRefused(f"{_label(contestant)}: {' '.join(error.messages)}") from error
            updated += 1
    return {"updated": updated, "skipped": skipped, "notes": notes}


def clear_contestants(navigation_task: NavigationTask, include_flown: bool, is_busy: Callable[[int], bool]) -> dict:
    """
    "Clear contestants" of the task page: deletes the task's flights that have not flown and keeps the others, named with the
    reason the way the batch update names the flights it skipped (may_not_be_changed). With include_flown every flight goes,
    flown ones with their tracks and scores too: only when the organiser asks for that explicitly.

    Each flight is deleted on its own, so the signals of a contestant's deletion run for each (its calculator is stopped,
    its score log and its team's result for the task are removed and the summaries worked out again; display.signals).
    One transaction under the contest's lock, the lock a scheduling run and the batch update take.
    """
    from display.contestant_scheduling.schedule_contestants import scheduling_flights

    kept = []
    deleted = 0
    with transaction.atomic():
        Contest.objects.select_for_update().get(pk=navigation_task.contest_id)
        for contestant in scheduling_flights(navigation_task):
            reason = None if include_flown else may_not_be_changed(contestant, is_busy)
            if reason is not None:
                kept.append({"id": contestant.pk, "label": _label(contestant), "reason": reason})
                continue
            contestant.delete()
            deleted += 1
    return {"deleted": deleted, "kept": kept}
