"""
A pilot setting up their own flight in a self-managed task: shared by the website's "schedule flight" page
(NavigationTaskViewSet.contestant_self_registration) and the MSFS client's one-press practice flight.
"""

import datetime
import logging
from typing import Optional

from django.db import transaction
from rest_framework.exceptions import ValidationError

from display.models import Contestant, ContestTeam, NavigationTask
from display.services.contestant_task_compiler import ContestantTaskCompiler
from display.services.flight_order_status import MARKER_QUEUED, last_generation_failed, record_flight_order_state
from display.services import tracking_window
from display.utilities.task_types import DECLARATION_NOT_NEEDED, stored_task_type
from display.utilities.simulator_policy import (
    FLIGHT_MODE_SIMULATOR,
    SIMULATOR_NOT_ALLOWED,
    flight_mode_for_platform,
    policy_allows,
)

logger = logging.getLogger(__name__)


def assert_starting_point_time_within_task_hours(
    navigation_task: NavigationTask, starting_point_time: datetime.datetime
) -> None:
    """
    A pilot booking their own flight picks a starting point time inside the task's start and finish time, the hours the
    Open for Registration list announces ("Flights can be registered between ..."). Only the starting point time counts: the
    flight may end after the finish time, and with adaptive start the pilot may cross the starting point up to an hour either
    side of the time they pick. Organisers adding contestants (and the MSFS practice flight) are not held to it.
    """
    if navigation_task.start_time <= starting_point_time <= navigation_task.finish_time:
        return
    time_zone = navigation_task.contest.time_zone
    start = navigation_task.start_time.astimezone(time_zone)
    finish = navigation_task.finish_time.astimezone(time_zone)
    chosen = starting_point_time.astimezone(time_zone)
    if start.date() == finish.date():
        hours = f"on {start:%Y-%m-%d} between {start:%H:%M} and {finish:%H:%M}"
    else:
        hours = f"between {start:%Y-%m-%d %H:%M} and {finish:%Y-%m-%d %H:%M}"
    raise ValidationError(
        f"The starting point time {chosen:%Y-%m-%d %H:%M} is outside the hours of this task. Flights in {navigation_task.name} "
        f"can be booked {hours} (time in {time_zone})."
    )


def create_self_managed_contestant(
    navigation_task: NavigationTask,
    contest_team: ContestTeam,
    starting_point_time: datetime.datetime,
    adaptive_start: bool,
    wind_speed: float,
    wind_direction: float,
    declaration_input: Optional[dict] = None,
    air_speed: Optional[float] = None,
    flight_mode: Optional[str] = None,
) -> Contestant:
    """
    Creates and compiles the contestant. The caller checks that the pilot may register (team, contest and capacity) and
    queues the flight order (send_self_registration_flight_order). The flight is planned at the team's speed in the
    contest unless [air_speed] is given (the MSFS practice flight); the team's registration is not changed.
    """
    air_speed = air_speed if air_speed is not None else contest_team.air_speed
    # The gate times are planned at the ground speed, which the wind must leave positive on every leg
    if wind_speed >= air_speed:
        raise ValidationError(
            f"The wind speed ({wind_speed:g} knots) must be lower than the airspeed ({air_speed:g} knots) the flight is "
            "planned at."
        )
    takeoff_time = starting_point_time - datetime.timedelta(minutes=navigation_task.minutes_to_starting_point)
    existing_contestants = navigation_task.contestant_set.all()
    if existing_contestants.exists():
        contestant_number = max([item.contestant_number for item in existing_contestants]) + 1
    else:
        contestant_number = 1
    tracker_start_time = tracking_window.tracker_start_time(takeoff_time)
    if adaptive_start:
        tracker_start_time = starting_point_time - datetime.timedelta(hours=1)
        takeoff_time = tracker_start_time

    contestant = Contestant(
        team=contest_team.team,
        takeoff_time=takeoff_time,
        navigation_task=navigation_task,
        tracker_start_time=tracker_start_time,
        adaptive_start=adaptive_start,
        finished_by_time=tracker_start_time + datetime.timedelta(days=1) - datetime.timedelta(minutes=1),
        minutes_to_starting_point=navigation_task.minutes_to_starting_point,
        air_speed=air_speed,
        contestant_number=contestant_number,
        wind_speed=wind_speed,
        wind_direction=wind_direction,
        flight_mode=flight_mode,
        self_registered=True,
    )
    logger.debug("Created contestant")
    # None for a route without any timed gates (e.g. only dummy waypoints)
    flight_duration = contestant.flight_duration
    if adaptive_start:
        # The pilot may cross the starting line up to an hour after the starting point time they gave: the latest landing
        # is that late crossing plus the route and the landing allowance. flight_duration counts these from take-off,
        # after the minutes to the starting point, which an adaptive start does not have.
        after_the_starting_line = (
            flight_duration - datetime.timedelta(minutes=navigation_task.minutes_to_starting_point)
            if flight_duration is not None
            # A route without timed gates: no route, but the landing allowance after the starting line is still needed
            else datetime.timedelta(minutes=navigation_task.minutes_to_landing)
        )
        final_time = starting_point_time + datetime.timedelta(hours=1) + after_the_starting_line
    elif flight_duration is not None:
        final_time = takeoff_time + flight_duration
    else:
        # A route without any timed gates (e.g. only dummy waypoints): the landing allowance after the starting point
        final_time = starting_point_time + datetime.timedelta(minutes=navigation_task.minutes_to_landing)
    logger.debug(f"Final time is {final_time}")
    logger.debug(f"Take-off time is {contestant.takeoff_time}")
    # flight_duration already includes the task's minutes to landing, so the landing is not added again here
    contestant.finished_by_time = tracking_window.finished_by_time(final_time)
    logger.debug(f"Finished by time is {contestant.finished_by_time}")

    contestant.save()
    declaration_payload = ContestantTaskCompiler(contestant).build_declaration_payload_from_input(declaration_input)
    # Replaces the configuration the post_save signal may have cached on [contestant] before it was compiled (see
    # _compile_contestant_configuration in contestant_persistence.py), which awaits_required_declaration reads.
    contestant.contestanttaskconfiguration = ContestantTaskCompiler(contestant).compile(
        declaration_payload=declaration_payload, force=True
    )
    logger.debug("Updated contestant")
    return contestant


def send_self_registration_flight_order(contestant: Contestant, email: str, first_name: str) -> None:
    """
    Generates the self-registered flight's flight order and e-mails it to the pilot, unless the task requires a declaration
    that has not been made yet: the flight order then shows the declared route, so it is sent once the declaration is saved
    (send_flight_order_after_declaration).
    """
    if contestant.awaits_required_declaration:
        logger.info(f"Flight order for {contestant} waits for the declaration")
        return
    from display.tasks import generate_and_maybe_notify_flight_order

    record_flight_order_state(contestant.pk, MARKER_QUEUED)
    generate_and_maybe_notify_flight_order.apply_async((contestant.pk, email, first_name, True))


def stored_declaration(contestant: Contestant) -> Optional[dict]:
    """The contestant's saved declaration if it is valid, else None. Read from the database, not a cached relation."""
    from display.models import ContestantTaskConfiguration

    configuration = ContestantTaskConfiguration.objects.filter(contestant=contestant, is_valid=True).first()
    return configuration.declaration_payload if configuration else None


def send_flight_order_after_declaration(contestant: Contestant, previous_declaration: Optional[dict]) -> None:
    """
    Called when a declaration has been saved; [previous_declaration] is stored_declaration from before. For a flight the
    pilot booked themselves, in a task with a declaration (required or optional), the flight order is generated and e-mailed
    to the pilot once the declaration is valid, and again whenever it is changed. Saved again unchanged it is left alone,
    unless the last attempt failed: saving is then the way to try again. An incomplete declaration makes no flight order (the
    old one is already removed when the declaration changes, see delete_flight_orders_of_changed_declaration).
    Flights added by a contest manager are left alone: the manager generates and sends their flight orders.
    """
    if not contestant.self_registered:
        return
    if stored_task_type(contestant.navigation_task).declaration_need == DECLARATION_NOT_NEEDED:
        return
    if contestant.awaits_required_declaration:
        return
    config = contestant.contestanttaskconfiguration
    if not config.is_valid:
        return
    if config.declaration_payload == previous_declaration and not last_generation_failed(contestant.pk):
        return
    pilot = contestant.team.crew.member1
    if not pilot.email:
        return
    from display.tasks import generate_and_maybe_notify_flight_order

    record_flight_order_state(contestant.pk, MARKER_QUEUED)
    transaction.on_commit(
        lambda: generate_and_maybe_notify_flight_order.apply_async((contestant.pk, pilot.email, pilot.first_name, True))
    )


def implied_flight_mode(request) -> Optional[str]:
    """The flight mode the requesting client implies (MSFS client: simulator, phone apps: real), None for the website."""
    return flight_mode_for_platform(request.META.get("HTTP_X_APP_PLATFORM")) or flight_mode_for_platform(
        getattr(request, "embed_client", None)
    )


def resolve_flight_mode(request, declared: Optional[str], navigation_task: NavigationTask) -> str:
    """
    The flight mode (real aircraft or simulator) of a registration made through [request]. The MSFS client and the phone apps
    are recognised by the server (their X-App-Platform header, or the client marker of their embedded web pages) and decide for
    themselves; on the website the pilot has to choose, so nothing is assumed. Refused when the task does not accept that kind
    of flight.
    """
    mode = implied_flight_mode(request) or declared
    if not mode:
        raise ValidationError({"flight_mode": "Choose whether you will fly a real aircraft or in a flight simulator."})
    if not policy_allows(navigation_task.simulator_policy, mode == FLIGHT_MODE_SIMULATOR):
        if navigation_task.simulator_policy == SIMULATOR_NOT_ALLOWED:
            message = "This task does not accept flights flown in a simulator."
        else:
            message = "This task is for flight simulators only."
        raise ValidationError({"flight_mode": message})
    return mode
