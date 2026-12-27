import datetime
import logging
import re
import time
from io import BytesIO
from typing import Optional

import dateutil
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError, ObjectDoesNotExist
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, IntegrityError, transaction
from django.db.models import F, Q, QuerySet
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from display.calculators.calculator_utilities import round_time_minute, round_time_second
from display.fields.my_pickled_object_field import MyPickledObjectField
from display.flymaster_position_builder import build_positions_from_flymaster
from display.models.contestant_utility_models import ContestantReceivedPosition
from display.models.flymaster_data import FlymasterData
from display.templatetags.frontend_urls import fe_url
from display.utilities.calculate_gate_times import calculate_and_get_relative_gate_times
from display.utilities.calculator_running_utilities import is_calculator_running
from display.utilities.calculator_termination_utilities import request_termination
from display.utilities.gate_definitions import STARTINGPOINT
from display.utilities.task_types import (
    AIRSPORTS,
    AIRSPORT_CHALLENGE,
    ANR_CORRIDOR,
    LANDING,
    POKER,
    PRECISION,
    stored_task_type,
)
from display.utilities.traccar_factory import get_traccar_instance
from display.utilities.simulator_policy import (
    FLIGHT_MODE_CHOICES,
    FLIGHT_MODE_REAL,
    FLIGHT_MODE_SIMULATOR,
    SIMULATOR_NOT_ALLOWED,
    SIMULATOR_ONLY,
    policy_allows,
)
from display.utilities.track_merger import merge_tracks
from display.utilities.task_information import build_navigation_task_rules_text
from display.utilities.tracking_definitions import (
    TRACKING_PILOT_AND_COPILOT,
    TRACKING_DEVICES,
    TRACKING_DEVICE,
    TRACKING_COPILOT,
    TRACKING_PILOT,
    TrackingService,
)
from display.utilities.wind_utilities import calculate_ground_speed_combined
from traccar_facade import augment_positions_from_traccar

logger = logging.getLogger(__name__)

TRACKING_DEVICE_TIMEOUT = 10


def round_gate_times(times: dict) -> dict:
    return {key: round_time_second(value) for key, value in times.items()}


class ContestantQuerySet(QuerySet):
    def valid_today(self, timezone_name: str | None = None):
        """
        Filter contestants who are scheduled for today and have either started flying
        or haven't reached their expected finish time yet.
        If timezone_name is provided, "today" is calculated according to that timezone.
        """
        import pytz

        now_utc = datetime.datetime.now(datetime.timezone.utc)
        
        if timezone_name:
            try:
                tz = pytz.timezone(timezone_name)
                # Get current time in the target timezone
                now_tz = now_utc.astimezone(tz)
                # Calculate start and end of day in the target timezone
                start_of_day_tz = now_tz.replace(hour=0, minute=0, second=0, microsecond=0)
                end_of_day_tz = start_of_day_tz + datetime.timedelta(days=1)
                
                # Convert back to UTC for filtering
                start_of_day = start_of_day_tz.astimezone(datetime.timezone.utc)
                end_of_day = end_of_day_tz.astimezone(datetime.timezone.utc)
            except Exception:
                # Fallback to UTC
                start_of_day = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
                end_of_day = start_of_day + datetime.timedelta(days=1)
        else:
            start_of_day = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            end_of_day = start_of_day + datetime.timedelta(days=1)

        return self.filter(
            takeoff_time__gte=start_of_day,
            takeoff_time__lt=end_of_day
        ).filter(
            Q(finished_by_time__gte=now_utc) | 
            Q(contestanttrack__calculator_started=True)
        )


def tracker_identity_q(tracker_ids, tracking_service) -> Q:
    """
    The flights that are followed by any of [tracker_ids] in [tracking_service]: by the physical tracker with that id, or by the
    app of the pilot or the copilot with it as their tracking id. One definition for the termination of concurrent flights,
    the overlap check of saved flights and the overlap check of the scheduling preview.
    """
    # Mirrors Contestant.get_tracker_ids(): the physical tracker; the pilot's app (pilot's app only, or either app); the
    # copilot's app (copilot's app only, or either app)
    return Q(
        Q(tracking_device=TRACKING_DEVICE, tracker_device_id__in=tracker_ids)
        | Q(
            tracking_device__in=(TRACKING_PILOT, TRACKING_PILOT_AND_COPILOT),
            team__crew__member1__app_tracking_id__in=tracker_ids,
        )
        | Q(
            tracking_device__in=(TRACKING_COPILOT, TRACKING_PILOT_AND_COPILOT),
            team__crew__member2__app_tracking_id__in=tracker_ids,
        ),
        tracking_service=tracking_service,
    )



# The form datetime.isoformat() writes for a stored gate time: a four-digit year, optional fraction, optional UTC offset
# of whole hours and quarter hours. Only these take the fast path; anything else (corrupt values seen in production,
# such as "0026-09-23T00:22:07.608034-00:14:44" or an offset with seconds) is left to dateutil, which decides as before.
_GATE_TIME_FAST_PATH = re.compile(
    r"(?P<year>\d{4})-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-](?P<hours>\d{2}):(?P<minutes>00|15|30|45))?"
)


def _parse_gate_time(value: str) -> datetime.datetime:
    """
    A stored gate time (an ISO 8601 string, as written by datetime.isoformat()). For the well-formed values above,
    datetime.fromisoformat() gives the same result as dateutil and is about 50 times faster: Contestant.gate_times
    parses every gate's time on each call, and the live calculators call it for every position they send (11 ms for a
    162-gate route). Everything else goes to dateutil, so a value it rejects is still rejected.
    """
    match = _GATE_TIME_FAST_PATH.fullmatch(value)
    if match and 1900 <= int(match["year"]) <= 2200 and int(match["hours"] or 0) <= 14:
        try:
            return datetime.datetime.fromisoformat(value)
        except ValueError:
            pass
    return dateutil.parser.parse(value)


class Contestant(models.Model):
    """
    The contestant model represents an instance of a team competing in a navigation task. It keeps track of all timing
    information, tracking information, and scoring related to that contestant. There may be multiple contestants for
    any team/navigation task combination, but contestants for teams that share either personnel or aircraft cannot
    overlap in time.
    """

    objects = ContestantQuerySet.as_manager()

    team = models.ForeignKey("Team", on_delete=models.CASCADE)
    navigation_task = models.ForeignKey("NavigationTask", on_delete=models.CASCADE)
    adaptive_start = models.BooleanField(
        default=False,
        help_text="If true, takeoff time and minutes to starting point is ignored. Start time is set to the closest minute to the time crossing the infinite starting line in the correct direction. This is typically used for a case where it is difficult to control the start time because of external factors such as ATC.",
    )
    takeoff_time = models.DateTimeField(
        help_text="The time the take of gate (if it exists) should be crossed. Otherwise it is the time power should be applied"
    )
    minutes_to_starting_point = models.FloatField(
        default=5,
        help_text="The number of minutes from the take-off time until the starting point",
    )
    finished_by_time = models.DateTimeField(
        help_text="The time it is expected that the navigation task has finished and landed (used among other things for knowing when the tracker is busy). Is also used for the gate time for the landing gate"
    )
    air_speed = models.FloatField(
        default=70, help_text="The planned airspeed for the contestant", validators=[MinValueValidator(1)]
    )
    track_version = models.IntegerField(
        default=0,
        help_text="Incremented whenever a new track is loaded from scratch either from traccar or from a gpx file.",
    )
    score_version = models.IntegerField(
        default=0,
        help_text="Incremented whenever score-related data (e.g. poker cards, administrative penalty removals) is modified after calculation.",
    )
    contestant_number = models.PositiveIntegerField(
        help_text="A unique number for the contestant in this navigation task"
    )
    tracking_service = models.CharField(
        default=TrackingService.TRACCAR,
        choices=TrackingService,
        max_length=30,
        help_text="Supported tracking services: {}".format(TrackingService),
    )
    tracking_device = models.CharField(
        default=TRACKING_PILOT_AND_COPILOT,
        choices=TRACKING_DEVICES,
        max_length=30,
        help_text="The device used for tracking the team",
    )
    tracker_device_id = models.CharField(
        max_length=100,
        help_text="ID of physical tracking device that will be brought into the plane. If using the Air Sports Live Tracking app this should be left blank.",
        blank=True,
        null=True,
        db_index=True,  # exact-match WHERE clause in _try_to_get_tracker_tracking, run on every incoming position
    )
    tracker_start_time = models.DateTimeField(
        help_text="When the tracker is handed to the contestant, can have no changes to the route (e.g. wind and timing) after this."
    )
    competition_class_longform = models.CharField(
        max_length=100,
        help_text="The class of the contestant, e.g. beginner, professional, et cetera",
        blank=True,
        null=True,
    )
    competition_class_shortform = models.CharField(
        max_length=100,
        help_text="The abbreviated class of the contestant, e.g. beginner, professional, et cetera",
        blank=True,
        null=True,
    )
    predefined_gate_times = MyPickledObjectField(
        default=None,
        null=True,
        blank=True,
        help_text="Dictionary of gates and their starting times (with time zone)",
    )
    wind_speed = models.FloatField(
        default=0,
        help_text="The navigation test wind speed. This is used to calculate gate times if these are not predefined.",
        validators=[MaxValueValidator(40), MinValueValidator(0)],
    )
    wind_direction = models.FloatField(
        default=0,
        help_text="The navigation test wind direction. This is used to calculate gate times if these are not predefined.",
        validators=[MaxValueValidator(360), MinValueValidator(0)],
    )
    annotation_index = models.IntegerField(default=0, help_text="Internal housekeeping for annotation transmission")
    has_been_tracked_by_simulator = models.BooleanField(
        default=False,
        help_text="Is true if any positions for the contestant has been received from the simulator tracking ID",
    )
    flight_mode = models.CharField(
        max_length=20,
        choices=FLIGHT_MODE_CHOICES,
        null=True,
        blank=True,
        help_text="What the pilot declared when registering: a real aircraft or a flight simulator. Positions of the other kind are "
        "ignored. Empty for flights registered before this existed: then only the task's simulator policy decides.",
    )
    self_registered = models.BooleanField(
        default=False,
        editable=False,
        help_text="Is true if the pilot booked this flight themselves (self management) rather than a contest manager adding it. "
        "The pilot's flight order is then e-mailed automatically, for tasks requiring a declaration once it has been saved.",
    )
    blocked_positions_at = models.DateTimeField(
        null=True,
        blank=True,
        editable=False,
        help_text="When positions were first ignored because of the simulator policy or the flight mode (the positions themselves are not kept).",
    )
    mock_positions_at = models.DateTimeField(
        null=True,
        blank=True,
        editable=False,
        help_text="When the phone app first sent a position that the phone itself reported as simulated (a fake-GPS app). The positions are "
        "used as usual; organizers see a warning.",
    )
    schedule_locked = models.BooleanField(
        default=False,
        help_text="If true, the contestant's timing should not be modified by the scheduling algorithm.",
    )
    is_test_flight = models.BooleanField(
        default=False,
        help_text="A contestant made by the organiser's test flight tool: a generated flight that exercises the scoring of the task. "
        "It is scored like any contestant but does not count against the contest's pilot limit and never uses a token.",
    )

    class Meta:
        unique_together = ("navigation_task", "contestant_number")
        ordering = ("takeoff_time",)

    @property
    def newest_flight_order_link_uid(self):
        """
        There may be multiple generated flight orders. Get the newest one.
        """
        return self.emailmaplink_set.all().order_by("-created_at").values_list("id", flat=True).first()

    @property
    def planning_time(self) -> datetime.datetime:
        """
        When does the planning time for the contestant start given the planned takeoff time
        """
        return self.takeoff_time - datetime.timedelta(minutes=self.navigation_task.planning_time)

    @property
    def has_flight_order_link(self):
        return self.emailmaplink_set.all().exists()

    @property
    def starting_point_time(self) -> datetime.datetime | None:
        """
        The calculated passing time for the first waypoint in the track (assumed to be the starting point).
        """
        try:
            return self.gate_times[self.navigation_task.route.waypoints[0].name]
        except (KeyError, IndexError):
            return None

    @property
    def starting_point_time_local(self) -> datetime.datetime | None:
        if self.starting_point_time:
            return self.starting_point_time.astimezone(self.navigation_task.contest.time_zone)
        return None

    @property
    def tracker_start_time_local(self) -> datetime.datetime:
        return self.tracker_start_time.astimezone(self.navigation_task.contest.time_zone)

    @property
    def takeoff_time_local(self) -> datetime.datetime:
        return self.takeoff_time.astimezone(self.navigation_task.contest.time_zone)

    @property
    def finished_by_time_local(self) -> datetime.datetime:
        return self.finished_by_time.astimezone(self.navigation_task.contest.time_zone)

    def get_final_gate_time(self) -> Optional[datetime.datetime]:
        return self.gate_times.get(self.navigation_task.route.waypoints[-1].name)

    @property
    def final_gate_time_local(self) -> Optional[datetime.datetime]:
        dt = self.get_final_gate_time()
        return dt.astimezone(self.navigation_task.contest.time_zone) if dt else None

    @property
    def flight_duration(self) -> Optional[datetime.timedelta]:
        if (final_gate_time := self.get_final_gate_time()) and self.starting_point_time:
            return (
                final_gate_time
                - self.starting_point_time
                + datetime.timedelta(minutes=self.minutes_to_starting_point)
                + datetime.timedelta(minutes=self.navigation_task.minutes_to_landing)
            )
        return None

    @property
    def landing_time(self) -> datetime.datetime:
        try:
            if self.navigation_task.route.landing_gates:
                return self.gate_times[self.navigation_task.route.landing_gates[0].name]
            return self.gate_times[self.navigation_task.route.waypoints[-1].name] + datetime.timedelta(
                minutes=self.navigation_task.minutes_to_landing
            )
        except (KeyError, IndexError):
            return self.navigation_task.finish_time

    @property
    def landing_time_after_final_gate(self) -> datetime.datetime:
        try:
            return self.gate_times[self.navigation_task.route.waypoints[-1].name] + datetime.timedelta(
                minutes=self.navigation_task.minutes_to_landing
            )
        except (KeyError, IndexError):
            return self.navigation_task.finish_time

    @property
    def landing_time_after_final_gate_local(self) -> datetime.datetime:
        return self.landing_time_after_final_gate.astimezone(self.navigation_task.contest.time_zone)

    @property
    def has_crossed_starting_line(self) -> bool:
        return self.contestanttrack.calculator_started and self.contestanttrack.current_state != "Waiting..."

    def blocking_request_calculator_termination(self):
        """
        Signals that the calculator process (or job) should terminate immediately and blocks until it is confirmed to be no longer
        running.
        """
        self.request_calculator_termination()
        start = datetime.datetime.now()
        while is_calculator_running(self.pk):
            if datetime.datetime.now() > start + datetime.timedelta(minutes=1):
                raise TimeoutError("Calculator is running even though termination is requested")
            time.sleep(3)
        return

    def request_calculator_termination(self, timeout: Optional[float] = None):
        """
        Signals that the calculator process (or job) shall terminate immediately and returns. The request holds until
        it is cancelled (restart, or a recalculation) unless a timeout is given.
        """
        logger.info(f"Signalling manual termination for contestant {self}")
        request_termination(self.pk, timeout=timeout)

    def save(self, **kwargs):
        self.tracker_device_id = self.tracker_device_id.strip() if self.tracker_device_id else ""
        if self.pk is None and not self.flight_mode:
            # A task that accepts only one kind of flight decides the flight mode; on a task that accepts both somebody
            # has to say (the pilot when registering, or the organizer).
            policy = self.navigation_task.simulator_policy
            if policy == SIMULATOR_NOT_ALLOWED:
                self.flight_mode = FLIGHT_MODE_REAL
            elif policy == SIMULATOR_ONLY:
                self.flight_mode = FLIGHT_MODE_SIMULATOR
        # Guard matches the equivalent signal handler (create_tracker_in_traccar,
        # display/signals.py) - without len(...) > 0, every app-tracked contestant
        # (empty tracker_device_id, see Person.simulator_tracking_id's help text)
        # made a synchronous Traccar round-trip on every save, including bulk
        # scheduler writes, and could POST-create a device with an empty uniqueId.
        if self.tracking_service == TrackingService.TRACCAR and len(self.tracker_device_id) > 0 and not self.is_test_flight:
            # A Traccar outage must not fail saving a contestant: this warns and carries on, and the periodic
            # display.tasks.register_pending_person_devices registers the device later.
            from display.services.person_devices import ensure_tracker_device

            ensure_tracker_device(self.tracker_device_id, get_traccar_instance)
        super().save(**kwargs)

    @property
    def scorecard_rules(self):
        return []
        # return self.navigation_task.scorecard.scores_display(self)

    def _prohibited_zone_text(self):
        scorecard = self.navigation_task.scorecard
        return f"""Entering a prohibited area gives a penalty of {"{:.04}".format(scorecard.prohibited_zone_penalty)} points."""

    def _penalty_zone_text(self):
        scorecard = self.navigation_task.scorecard
        return f"""Entering a penalty area gives a penalty of {"{:.04}".format(scorecard.penalty_zone_penalty_per_second)} 
points per second after the first {"{:.04}".format(scorecard.penalty_zone_grace_time)} seconds."""

    def _precision_rule_description(self):
        scorecard = self.navigation_task.scorecard
        gate_sizes = [item.width for item in self.navigation_task.route.waypoints]
        return f"""For this task the turning point gate width is between {min(gate_sizes)} and {max(gate_sizes)} nm.
 The penalty for 
crossing the gate at the wrong time is {self.navigation_task.scorecard.get_penalty_per_second_for_gate_type("tp")} 
per second beyond the first {self.navigation_task.scorecard.get_graceperiod_after_for_gate_type("tp")} seconds.
Crossing the extended starting line before start ({self.navigation_task.scorecard.get_extended_gate_width_for_gate_type("sp")} nm) 
gives a penalty of {self.navigation_task.scorecard.get_bad_crossing_extended_gate_penalty_for_gate_type("sp")}.

Flying off track by more than {"{:.0f}".format(scorecard.backtracking_bearing_difference)} degrees for more than 
{scorecard.backtracking_grace_time_seconds} seconds
gives a penalty of {scorecard.backtracking_penalty} points.

{self._prohibited_zone_text()} {self._penalty_zone_text()}
{"The route has a takeoff gate." if self.navigation_task.route.first_takeoff_gate else ""} {"The route has a landing gate." if self.navigation_task.route.first_landing_gate else ""}
"""

    def _poker_rule_description(self):
        return """There are no specific rules for a poker run. Just fly through the gates, in any order, to receive your playing cards (one card per gate)."""

    def _anr_rule_description(self):
        scorecard = self.navigation_task.scorecard
        text = f"""For this task the corridor width is {"{:.2f}".format(self.navigation_task.route.corridor_width)} nm. 
Flying outside of the corridor more than {scorecard.corridor_grace_time} seconds gives a penalty of 
{"{:.0f}".format(scorecard.corridor_outside_penalty)} point(s) per second."""
        if scorecard.corridor_maximum_penalty != 0:
            per_leg_text = " per leg" if scorecard.corridor_maximum_penalty_is_per_leg else ""
            text += f"""There is a maximum penalty of {"{:.0f}".format(scorecard.corridor_maximum_penalty)} points for being outside the corridor{per_leg_text}."""
        text += f"""
{self._prohibited_zone_text()} {self._penalty_zone_text()} {"The route has a takeoff gate." if self.navigation_task.route.first_takeoff_gate else ""} {"The route has a landing gate." if self.navigation_task.route.first_landing_gate else ""}
"""
        return text

    def _air_sports_rule_description(self):
        scorecard = self.navigation_task.scorecard
        gate_sizes = [item.width for item in self.navigation_task.route.waypoints]
        minimum_size = min(gate_sizes)
        maximum_size = max(gate_sizes)
        if maximum_size == minimum_size:
            corridor_width_text = f"For this task the corridor with is {minimum_size} NM."
        else:
            corridor_width_text = (
                f"For this task the corridor width is between {minimum_size} NM and {maximum_size} NM."
            )
        text = f"""
{corridor_width_text} Flying outside of the corridor for more than {scorecard.corridor_grace_time} seconds gives a penalty of 
{"{:.0f}".format(scorecard.corridor_outside_penalty)} point(s) per second. """
        if scorecard.corridor_maximum_penalty != 0:
            per_leg_text = " per leg" if scorecard.corridor_maximum_penalty_is_per_leg else ""
            text += f"""There is a maximum penalty of {"{:.0f}".format(scorecard.corridor_maximum_penalty)} points for being outside the corridor{per_leg_text}."""

        text += f"""
There are timed gates on the track. The penalty for crossing the gate at the wrong time is {self.navigation_task.scorecard.get_penalty_per_second_for_gate_type("tp")} point(s) per second beyond the first {self.navigation_task.scorecard.get_graceperiod_after_for_gate_type("tp")} seconds. 
Flying off track by more than {"{:.0f}".format(scorecard.backtracking_bearing_difference)} degrees for more than {scorecard.backtracking_grace_time_seconds} seconds gives a penalty of {scorecard.backtracking_penalty} points. 
{self._prohibited_zone_text()} {self._penalty_zone_text()}
{"The route has a takeoff gate." if self.navigation_task.route.first_takeoff_gate else ""} {"The route has a landing gate." if self.navigation_task.route.first_landing_gate else ""}

"""
        return text

    def get_formatted_rules_description(self):
        """
        Returns a long formatted string that describes the rules for this specific contestant in the navigation task.
        :return:
        """
        return build_navigation_task_rules_text(self.navigation_task, self)

    def __str__(self):
        return "{} - {}".format(self.contestant_number, self.team)
        # return "{}: {} in {} ({}, {})".format(self.contestant_number, self.team, self.navigation_task.name, self.takeoff_time,
        #                                       self.finished_by_time)

    def calculate_progress(self, latest_time: datetime.datetime, ignore_finished: bool = False) -> float:
        """
        Calculate a number between 0 and 100 to describe the progress of the contestant through the track.  Uses
        expected timing to calculate expected duration and progress.
        """
        if POKER in self.navigation_task.scorecard.task_type:
            return 100 * self.playingcard_set.all().count() / 5
        if LANDING in self.navigation_task.scorecard.task_type:
            # A progress of zero will also leave estimated score blank
            return 0
        route_progress = 100
        if hasattr(self, "contestanttrack"):
            if len(self.navigation_task.route.waypoints) > 0 and (
                not self.contestanttrack.calculator_finished or ignore_finished
            ):
                first_gate = self.navigation_task.route.waypoints[0]
                last_gate = self.navigation_task.route.waypoints[-1]

                gate_times = self.gate_times
                first_gate_time = gate_times[first_gate.name]
                last_gate_time = gate_times[last_gate.name]
                route_duration = (last_gate_time - first_gate_time).total_seconds()
                route_duration_progress = (latest_time - first_gate_time).total_seconds()
                route_progress = 100 * route_duration_progress / route_duration
        return route_progress

    def get_groundspeed(self, bearing) -> float:
        """
        Calculate the ground speed given bearing, configured airspeed, and wind information.
        """
        return calculate_ground_speed_combined(bearing, self.air_speed, self.wind_speed, self.wind_direction)

    @staticmethod
    def overlap_candidates(contestants) -> list["Contestant"]:
        """
        Every flight that could overlap one of [contestants] (any task, this one too) in one query: its tracking window
        meets the window of all of them together and it shares an aircraft, a person or a tracker with one of them. Pass
        the result as ``candidates`` to get_overlapping_tasks of each of them: the answer is the one a query of its own gives,
        and the number of queries does not depend on how many flights there are.
        """
        contestants = list(contestants)
        if not contestants:
            return []
        aircraft_ids, person_ids, trackers = set(), set(), {}
        for contestant in contestants:
            if contestant.team.aeroplane_id:
                aircraft_ids.add(contestant.team.aeroplane_id)
            crew = contestant.team.crew
            person_ids.update(person_id for person_id in (crew.member1_id, crew.member2_id) if person_id)
            ids = [tid for tid in contestant.get_tracker_ids() if tid]
            trackers.setdefault(contestant.tracking_service, set()).update(ids)
        who = Q(pk__in=[])
        if aircraft_ids:
            who |= Q(team__aeroplane_id__in=aircraft_ids)
        if person_ids:
            who |= Q(team__crew__member1_id__in=person_ids) | Q(team__crew__member2_id__in=person_ids)
        for service, ids in trackers.items():
            if ids:
                who |= tracker_identity_q(ids, service)
        window = Q(
            tracker_start_time__lte=max(c.finished_by_time for c in contestants),
            finished_by_time__gte=min(c.tracker_start_time for c in contestants),
        )
        return list(
            Contestant.objects.filter(window & who).select_related(
                "navigation_task",
                "navigation_task__contest",
                "navigation_task__route",
                "contestanttaskconfiguration",
                "team__aeroplane",
                "team__crew__member1",
                "team__crew__member2",
            )
        )

    @staticmethod
    def visible_task_ids_of(candidates, viewer) -> set:
        """The tasks of [candidates] that [viewer] may open, in one query (what restrict asks per flight)."""
        from display.models.navigation_task import NavigationTask
        from display.services.contest_visibility import visible_navigation_tasks_q

        task_ids = {other.navigation_task_id for other in candidates}
        if not task_ids:
            return set()
        return set(
            NavigationTask.objects.filter(visible_navigation_tasks_q(viewer), pk__in=task_ids).values_list(
                "pk", flat=True
            )
        )

    def get_overlapping_tasks(
        self,
        other_tasks_only: bool = False,
        viewer=None,
        restrict: bool = False,
        candidates=None,
        visible_task_ids: Optional[set] = None,
    ) -> list[dict]:
        """
        Other contestants that use the same tracker, aircraft or crew member at an overlapping time, grouped by task.
        With other_tasks_only the flights of this contestant's own task are left out (the scheduler has just separated
        those by its own rules). ``candidates`` (see overlap_candidates) saves the query: the flights that could overlap
        are taken from it instead, and the same rules decide which of them do.

        With restrict, every item says whether [viewer] (None or an anonymous user: nobody) may open the other task
        ("visible"); for one that may not, callers must not name the task, its contest or its times. ``visible_task_ids``
        (the tasks of all the candidates that the viewer may open, found once, see visible_task_ids_of) saves that query too.
        """
        overlaps = []

        tracker_ids = self.get_tracker_ids()
        # Filter out empty tracker IDs
        tracker_ids = [tid for tid in tracker_ids if tid]

        pilot = self.team.crew.member1
        copilot = self.team.crew.member2

        if candidates is not None:
            potential_overlaps = [
                other
                for other in candidates
                if other.pk != self.pk
                and other.tracker_start_time <= self.finished_by_time
                and other.finished_by_time >= self.tracker_start_time
                and not (other_tasks_only and other.navigation_task_id == self.navigation_task_id)
            ]
        else:
            # Prepare filters for a single query
            time_filter = Q(tracker_start_time__lte=self.finished_by_time, finished_by_time__gte=self.tracker_start_time)

            tracker_q = Q(pk__in=[])
            if tracker_ids:
                tracker_q = tracker_identity_q(tracker_ids, self.tracking_service)

            aircraft_q = Q(pk__in=[])
            if self.team and self.team.aeroplane:
                aircraft_q = Q(team__aeroplane=self.team.aeroplane)

            pilot_q = Q(pk__in=[])
            if pilot:
                pilot_q = Q(team__crew__member1=pilot) | Q(team__crew__member2=pilot)

            copilot_q = Q(pk__in=[])
            if copilot:
                copilot_q = Q(team__crew__member1=copilot) | Q(team__crew__member2=copilot)

            combined_q = time_filter & (tracker_q | aircraft_q | pilot_q | copilot_q)

            candidates = Contestant.objects.filter(combined_q).exclude(pk=self.pk)
            if other_tasks_only:
                candidates = candidates.exclude(navigation_task=self.navigation_task)
            potential_overlaps = candidates.select_related(
                "navigation_task",
                "navigation_task__contest",
                "team__aeroplane",
                "team__crew__member1",
                "team__crew__member2",
            )

        for other in potential_overlaps:
            reasons = set()

            # 1. Tracker collision
            if tracker_ids and other.tracking_service == self.tracking_service:
                # Whichever way the other flight is followed: its physical tracker or the app of its pilot or copilot
                if set(tracker_ids) & {tid for tid in other.get_tracker_ids() if tid}:
                    reasons.add("Tracker collision")

            # 2. Aircraft collision
            if self.team.aeroplane and other.team.aeroplane == self.team.aeroplane:
                # Original logic has tighter time check for aircraft
                if other.takeoff_time < self.landing_time and other.landing_time >= self.takeoff_time:
                    reasons.add("Aircraft collision")

            # 3. Pilot collision
            if pilot and (other.team.crew.member1 == pilot or other.team.crew.member2 == pilot):
                reasons.add("Pilot collision")

            # 4. Copilot collision
            if copilot and (other.team.crew.member1 == copilot or other.team.crew.member2 == copilot):
                reasons.add("Copilot collision")

            if reasons:
                smallest_end = min(other.finished_by_time, self.finished_by_time)
                largest_start = max(other.tracker_start_time, self.tracker_start_time)
                overlaps.append(
                    {
                        "task": other.navigation_task,
                        "start_time": largest_start,
                        "end_time": smallest_end,
                        "reason": reasons,  # Set of strings
                        "reason_intervals": {reason: (largest_start, smallest_end) for reason in reasons},
                    }
                )

        # Deduplicate and group reasons (already grouped per contestant, but we group by task)
        grouped_overlaps = {}
        for item in overlaps:
            task_pk = item["task"].pk
            if task_pk not in grouped_overlaps:
                grouped_overlaps[task_pk] = {
                    "task": item["task"],
                    "start_time": item["start_time"],
                    "end_time": item["end_time"],
                    "reasons": item["reason"],
                    # Each kind of conflict with its own interval (they can differ between the other task's flights).
                    "reason_intervals": dict(item["reason_intervals"]),
                }
            else:
                grouped = grouped_overlaps[task_pk]
                grouped["reasons"].update(item["reason"])
                for reason, (start, end) in item["reason_intervals"].items():
                    if reason in grouped["reason_intervals"]:
                        old_start, old_end = grouped["reason_intervals"][reason]
                        grouped["reason_intervals"][reason] = (min(old_start, start), max(old_end, end))
                    else:
                        grouped["reason_intervals"][reason] = (start, end)

        if restrict:
            from display.models.navigation_task import NavigationTask
            from display.services.contest_visibility import visible_navigation_tasks_q

            allowed = (
                visible_task_ids
                if visible_task_ids is not None
                else set(
                    NavigationTask.objects.filter(
                        visible_navigation_tasks_q(viewer), pk__in=list(grouped_overlaps)
                    ).values_list("pk", flat=True)
                )
            )
            for task_pk, item in grouped_overlaps.items():
                item["visible"] = task_pk in allowed
        return list(grouped_overlaps.values())

    def get_overlap_warnings(
        self, viewer=None, restrict: bool = False, overlaps: Optional[list[dict]] = None
    ) -> list[str]:
        """The warnings for the clashes of get_overlapping_tasks (given, when they were worked out already)."""
        warnings = []
        all_overlaps = (
            overlaps if overlaps is not None else self.get_overlapping_tasks(viewer=viewer, restrict=restrict)
        )
        overlaps = [o for o in all_overlaps if o.get("visible", True)]
        hidden = [o for o in all_overlaps if not o.get("visible", True)]

        # Helper to format intervals
        def format_intervals(items):
            return [(item["task"], item["start_time"].isoformat(), item["end_time"].isoformat()) for item in items]

        # 1. Tracker Overlaps
        tracker_overlaps = [o for o in overlaps if "Tracker collision" in o["reasons"]]
        if tracker_overlaps:
            intervals = format_intervals(tracker_overlaps)
            warnings.append(
                format_html(
                    "The tracker '{}' for contestant {} is in use by other contestants for the intervals: {}",
                    self.tracker_device_id,
                    self,
                    str(intervals),
                )
            )

        # 2. Aircraft Overlaps
        aircraft_overlaps = [o for o in overlaps if "Aircraft collision" in o["reasons"]]
        if aircraft_overlaps:
            warnings.append(
                format_html(
                    "The aircraft {} for contestant {} is already in use by another contestant during this time period.",
                    self.team.aeroplane.registration,
                    self,
                )
            )

        # 3. Pilot Overlaps
        pilot_overlaps = [o for o in overlaps if "Pilot collision" in o["reasons"]]
        if pilot_overlaps:
            links = []
            for item in pilot_overlaps:
                links.append(
                    format_html(
                        '<a href="{}">{}</a>',
                        fe_url("NAVIGATION_TASK_DETAIL", contestId=item["task"].contest_id, navigationTaskId=item["task"].pk),
                        item["task"],
                    )
                )

            start_time = min(item["start_time"] for item in pilot_overlaps)
            finish_time = max(item["end_time"] for item in pilot_overlaps)

            task_links = mark_safe(", ".join(links))
            if hasattr(self, "navigation_task") and self.navigation_task:
                tz = self.navigation_task.contest.time_zone
                warnings.append(
                    format_html(
                        "The pilot '{}' for contestant {} is competing as a different contestant in the tasks: {} in the time interval {} - {}",
                        self.team.crew.member1,
                        self,
                        task_links,
                        start_time.astimezone(tz),
                        finish_time.astimezone(tz),
                    )
                )
            else:
                warnings.append(
                    format_html(
                        "The pilot '{}' is competing as a different contestant in the tasks: {}",
                        self.team.crew.member1,
                        task_links,
                    )
                )

        # 4. Copilot Overlaps
        copilot_overlaps = [o for o in overlaps if "Copilot collision" in o["reasons"]]
        if copilot_overlaps:
            links = []
            for item in copilot_overlaps:
                links.append(
                    format_html(
                        '<a href="{}">{}</a>',
                        fe_url("NAVIGATION_TASK_DETAIL", contestId=item["task"].contest_id, navigationTaskId=item["task"].pk),
                        item["task"],
                    )
                )

            start_time = min(item["start_time"] for item in copilot_overlaps)
            finish_time = max(item["end_time"] for item in copilot_overlaps)

            tz = self.navigation_task.contest.time_zone
            warnings.append(
                format_html(
                    "The copilot '{}' is competing as a different contestant in the tasks: {} in the time interval {} - {}",
                    self.team.crew.member2,
                    mark_safe(", ".join(links)),
                    start_time.astimezone(tz),
                    finish_time.astimezone(tz),
                )
            )

        # What the viewer may not see is only said generally: no task, contest, time or name
        hidden_reasons = set().union(*(o["reasons"] for o in hidden)) if hidden else set()
        for reason, what in (
            ("Tracker collision", "the tracker"),
            ("Aircraft collision", "the aircraft"),
            ("Pilot collision", "the pilot"),
            ("Copilot collision", "the copilot"),
        ):
            if reason in hidden_reasons:
                # format_html: the contestant's name is entered by the pilot and the warning is shown as HTML
                warnings.append(
                    format_html(
                        "Another flight you do not have access to uses {} of contestant {} at an overlapping time.",
                        what,
                        self,
                    )
                )

        return warnings

    def terminate_concurrent_contestants(self, termination_time: datetime.datetime):
        """
        Finds other contestants using the same tracking device/person that started earlier but are scheduled to finish later,
        and sets their finished_by_time to the termination_time.
        """
        tracker_ids = self.get_tracker_ids()
        # Filter out empty or None IDs just in case
        tracker_ids = [tid for tid in tracker_ids if tid]
        if not tracker_ids:
            return

        overlapping = Contestant.objects.filter(
            tracker_identity_q(tracker_ids, self.tracking_service),
            tracker_start_time__lt=termination_time,
            finished_by_time__gt=termination_time,
        ).exclude(pk=self.pk)

        if overlapping.exists():
            logger.info(f"Terminating concurrent contestants for {self} (IDs: {tracker_ids}): {overlapping}")
            overlapping.update(finished_by_time=termination_time)

    @property
    def awaits_required_declaration(self) -> bool:
        """True if the task requires a declaration (TaskTypeDefinition.declaration_required) and there is no valid one yet."""
        if not stored_task_type(self.navigation_task).declaration_required:
            return False
        config = getattr(self, "contestanttaskconfiguration", None)
        return not (config and config.is_valid)

    def get_declared_absolute_times(self) -> list[datetime.datetime]:
        """
        The contestant's manually declared absolute predicted/override times, for task subtypes
        where those times don't move with the schedule (see TaskTypeDefinition.absolute_time_declaration_key).
        Empty for every other subtype, and for known_circuit whenever no point has actually been
        overridden - the lock this backs is only meant to engage once there's something declared
        that could actually go stale.
        """
        declaration_time_key = stored_task_type(self.navigation_task).absolute_time_declaration_key
        if not declaration_time_key:
            return []
        config = getattr(self, "contestanttaskconfiguration", None)
        if config is None:
            return []
        if (config.declaration_payload or {}).get("time_reference") == "start_point":
            # Declared as seconds after the start point: they move with the schedule, nothing goes stale.
            return []
        declared_times = []
        for value in (config.declaration_payload or {}).get(declaration_time_key, {}).values():
            if isinstance(value, str):
                declared_times.append(dateutil.parser.parse(value))
        return declared_times

    def clean(self):
        if not isinstance(self.tracker_start_time, datetime.datetime):
            raise ValidationError("Malformed tracker start time")
        if not isinstance(self.takeoff_time, datetime.datetime):
            raise ValidationError("Malformed takeoff time")
        if not isinstance(self.finished_by_time, datetime.datetime):
            raise ValidationError("Malformed finished by time")
        if self.tracking_device == TRACKING_DEVICE and (
            self.tracker_device_id is None or len(self.tracker_device_id) == 0
        ):
            raise ValidationError(
                f"Tracking device is set to {self.get_tracking_device_display()}, but no tracker device ID is supplied"
            )
        if self.tracking_device == TRACKING_COPILOT and self.team.crew.member2 is None:
            raise ValidationError(
                f"Tracking device is set to {self.get_tracking_device_display()}, but there is no copilot"
            )
        for warning in self.get_overlap_warnings():
            logger.warning(warning)

        # Validate maximum tracking time
        if self.finished_by_time - self.tracker_start_time > datetime.timedelta(hours=24):
            raise ValidationError(
                f"The maximum tracking time for {self} (from tracker start time {self.tracker_start_time} to finished by time {self.finished_by_time}) is 24 hours (currently {self.finished_by_time - self.tracker_start_time}). Either start tracking later or finish earlier to solve this."
            )
        # Validate takeoff time after tracker start
        if self.tracker_start_time > self.takeoff_time:
            raise ValidationError(
                "Tracker start time '{}' is after takeoff time '{}' for contestant number {}".format(
                    self.tracker_start_time, self.takeoff_time, self.contestant_number
                )
            )
        if self.takeoff_time > self.finished_by_time:
            raise ValidationError(
                "Takeoff time '{}' is after finished by time '{}' for contestant number {}".format(
                    self.takeoff_time, self.finished_by_time, self.contestant_number
                )
            )
        # Validate no timing changes after calculator start
        if self.pk is not None:
            original = Contestant.objects.get(pk=self.pk)
            if hasattr(original, "contestanttrack") and original.contestanttrack.calculator_started:
                if original.takeoff_time.replace(microsecond=0) != self.takeoff_time.replace(microsecond=0):
                    raise ValidationError(
                        f"Calculator has started for {self}, it is not possible to change takeoff time from {original.takeoff_time} to {self.takeoff_time}"
                    )
                if original.wind_speed != self.wind_speed:
                    raise ValidationError(f"Calculator has started for {self}, it is not possible to change wind speed")
                if original.wind_direction != self.wind_direction:
                    raise ValidationError(
                        f"Calculator has started for {self}, it is not possible to change wind direction"
                    )
                if original.adaptive_start != self.adaptive_start:
                    raise ValidationError(
                        f"Calculator has started for {self}, it is not possible to change adaptive start"
                    )
                if original.minutes_to_starting_point != self.minutes_to_starting_point:
                    raise ValidationError(
                        f"Calculator has started for {self}, it is not possible to change minutes to starting point"
                    )
            # Guard against silently stale absolute-time declarations. Keyed off the times
            # actually declared (not original.schedule_locked, which for known_circuit is set
            # once ANY valid config compiles, override or not) so this only engages when the
            # contestant has genuinely declared absolute times that could go stale.
            if self.takeoff_time != original.takeoff_time or self.finished_by_time != original.finished_by_time:
                declared_times = original.get_declared_absolute_times()
                out_of_window = [
                    declared_time
                    for declared_time in declared_times
                    if declared_time < self.takeoff_time or declared_time > self.finished_by_time
                ]
                if out_of_window:
                    raise ValidationError(
                        f"Contestant {self} has declared predicted times that fall outside the new "
                        f"takeoff time '{self.takeoff_time}' to finished by time '{self.finished_by_time}'. "
                        "Clear the declaration before changing the schedule."
                    )

    @staticmethod
    def _convert_to_individual_leg_times(
        crossing_times: list[tuple[str, datetime.timedelta]],
    ) -> list[tuple[str, datetime.timedelta]]:
        """
        Calculate the planned duration for each leg.
        """
        if len(crossing_times) == 0:
            return []
        individual_times = [crossing_times[0]]
        for index in range(1, len(crossing_times)):
            individual_times.append((crossing_times[index][0], crossing_times[index][1] - crossing_times[index - 1][1]))
        return individual_times

    def _get_takeoff_and_landing_times(self) -> dict[str, datetime.datetime]:
        crossing_times = {}
        takeoff_time = self.takeoff_time.astimezone(datetime.timezone.utc)
        finished_by_time = self.finished_by_time.astimezone(datetime.timezone.utc)
        for gate in self.navigation_task.route.takeoff_gates:
            crossing_times[gate.name] = takeoff_time
        for gate in self.navigation_task.route.landing_gates:
            crossing_times[gate.name] = finished_by_time - datetime.timedelta(minutes=1)
        return crossing_times

    def _actual_starting_line_crossing_time(self) -> Optional[datetime.datetime]:
        """
        Returns the actually recorded starting-line crossing time (rounded to the minute, like
        the orchestrator's own AdaptiveStartEvent handling), or None if the contestant has not
        crossed the starting line yet.
        """
        if self.pk is None:
            # An unsaved instance (e.g. self-registration computing flight_duration before the
            # contestant is persisted) has no reverse actualgatetime_set relation to query yet.
            return None
        start_waypoint = next(
            (waypoint for waypoint in self.navigation_task.route.waypoints if waypoint.type == STARTINGPOINT),
            None,
        )
        if start_waypoint is None:
            return None
        actual = self.actualgatetime_set.filter(gate=start_waypoint.name).first()
        return round_time_minute(actual.time) if actual else None

    def gate_time_anchor(self) -> datetime.datetime:
        """
        The time the starting point is planned for, from which the gate times are calculated. With adaptive start that is
        the real starting-line crossing once there is one, and until then a placeholder at midnight (contest time zone) that
        makes the gate times read as offsets from the start.
        """
        if self.adaptive_start:
            # Once the contestant has actually crossed the starting line, every gate time
            # from here on must be anchored to that real crossing - not the midnight-anchored
            # relative placeholder used before the start is known. Without this, any caller
            # that recomputes from scratch with no explicit start_point_override (the
            # gate_times setter on a routine contestant edit, a lazy gate_times property
            # recompute, ContestantTaskCompiler._build_gate_times_payload on a later
            # compile()) would silently revert an adaptive-start contestant's absolute gate
            # times back to that placeholder long after the real crossing was recorded.
            return self._actual_starting_line_crossing_time() or (
                self.takeoff_time.astimezone(self.navigation_task.contest.time_zone).replace(
                    hour=0, minute=0, second=0, microsecond=0
                )
            )
        return self.takeoff_time + datetime.timedelta(minutes=self.minutes_to_starting_point)

    def adaptive_start_gate_times(self, starting_point_time: datetime.datetime) -> dict:
        """
        The gate times once an adaptive-start contestant has crossed the starting line at [starting_point_time], calculated
        again from the route. Contract navigation's times come from the declared T, not from the route, so its compiled
        gate times are moved along with the start instead. Take-off and landing gates keep their own times.
        """
        gate_times = self.calculate_missing_gate_times({}, starting_point_time)
        if not stored_task_type(self.navigation_task).gate_times_from_declared_period:
            # Times declared as seconds after the start point follow the start that was flown. Times declared as clock
            # times are not applied after an adaptive start (the route's times are used), as before.
            from display.services.contestant_task_compiler import ContestantTaskCompiler

            return ContestantTaskCompiler(self).gate_times_for_adaptive_start(gate_times, starting_point_time)
        config = getattr(self, "contestanttaskconfiguration", None)
        payload = (config.compiled_gate_times_payload or {}) if config and config.is_valid else {}
        waypoints = self.navigation_task.route.waypoints
        compiled_start = payload.get(waypoints[0].name) if waypoints else None
        if not compiled_start:
            return gate_times
        offset = starting_point_time - dateutil.parser.parse(compiled_start)
        takeoff_and_landing = self._get_takeoff_and_landing_times()
        for gate_name, value in payload.items():
            if gate_name not in takeoff_and_landing:
                gate_times[gate_name] = dateutil.parser.parse(value) + offset
        return gate_times

    def calculate_missing_gate_times(
        self, predefined_gate_times: dict, start_point_override: Optional[datetime.datetime] = None
    ) -> dict:
        """
        If the gate times have not been provided when the contestant was created, calculate the gay times given the
        start time, route, airspeed, and wind information. Optionally provide a dictionary of pre-calculated gate times
        or an initial starting time.
        """
        previous_crossing_time = start_point_override or self.gate_time_anchor()
        crossing_times = {}
        relative_crossing_times = calculate_and_get_relative_gate_times(
            self.navigation_task.route,
            self.air_speed,
            self.wind_speed,
            self.wind_direction,
        )
        leg_times = Contestant._convert_to_individual_leg_times(relative_crossing_times)
        for gate_name, leg_time in leg_times:
            crossing_times[gate_name] = predefined_gate_times.get(gate_name, previous_crossing_time + leg_time)
            previous_crossing_time = crossing_times[gate_name]
        for gate_name, crossing_time in self._get_takeoff_and_landing_times().items():
            crossing_times[gate_name] = predefined_gate_times.get(gate_name, crossing_time)
        return crossing_times

    @property
    def gate_times_actual(self) -> dict:
        """
        Returns a dictionary of actual gate passing times.
        """
        return {item.gate: item.time for item in self.actualgatetime_set.all()}

    @property
    def gate_times(self) -> dict:
        """
        Returns the stored gate times.  Calculate any missing times and store the result.
        """
        if hasattr(self, "contestanttaskconfiguration") and self.contestanttaskconfiguration.is_valid:
            payload = self.contestanttaskconfiguration.compiled_gate_times_payload or {}
            if payload:
                try:
                    return {
                        key: _parse_gate_time(value) if isinstance(value, str) else value
                        for key, value in payload.items()
                    }
                except (ValueError, OverflowError, TypeError):
                    # A malformed persisted value here must not 500 every reader of this
                    # contestant (e.g. the navigation task detail API) - fall back to
                    # predefined_gate_times below and surface the bad payload for cleanup.
                    logger.exception(
                        f"Contestant {self.pk} ({self.team}) has an unparsable compiled_gate_times_payload: {payload}"
                    )
        if not self.predefined_gate_times or not len(self.predefined_gate_times):
            self.predefined_gate_times = round_gate_times(self.calculate_missing_gate_times({}))
            if self.pk is not None:
                Contestant.objects.filter(pk=self.pk).update(predefined_gate_times=self.predefined_gate_times)
            return self.predefined_gate_times
        return self.predefined_gate_times

    def get_effective_waypoint_names(self) -> list[str]:
        if hasattr(self, "contestanttaskconfiguration") and self.contestanttaskconfiguration.is_valid:
            payload = self.contestanttaskconfiguration.compiled_effective_route_payload or {}
            names = payload.get("effective_waypoint_names")
            if isinstance(names, list) and len(names) > 0:
                return names
        return [item.name for item in self.navigation_task.route.waypoints]

    @gate_times.setter
    def gate_times(self, value):
        self.predefined_gate_times = round_gate_times(self.calculate_missing_gate_times(value))
        # Kept apart from the value: times submitted that equal the stored ones are still the caller's (see display.signals)
        self._gate_times_submitted = True

    def reset_gate_times(self):
        """
        Clears any predefined gate times so that they are recalculated on next access.
        """
        self.predefined_gate_times = None
        if self.pk is not None:
            Contestant.objects.filter(pk=self.pk).update(predefined_gate_times=None)

    def get_gate_time_offset(self, gate_name):
        planned = self.gate_times.get(gate_name)
        if planned is None:
            if len(self.navigation_task.route.takeoff_gates) > 0 and gate_name in (
                gate.name for gate in self.navigation_task.route.takeoff_gates
            ):
                planned = self.takeoff_time
            elif len(self.navigation_task.route.landing_gates) > 0 and gate_name in (
                gate.name for gate in self.navigation_task.route.landing_gates
            ):
                planned = self.finished_by_time
        actual = self.actualgatetime_set.filter(gate=gate_name).first()
        if planned and actual:
            return (actual.time - planned).total_seconds()
        return None

    def get_tracker_ids(self) -> list[str]:
        """
        Return the traccar IDs that are tied to this contestant.
        """
        if self.tracking_device == TRACKING_DEVICE:
            return [self.tracker_device_id]
        if self.tracking_device == TRACKING_PILOT:
            # Only the pilot's phone: accepting either phone is what TRACKING_PILOT_AND_COPILOT is for
            return [self.team.crew.member1.app_tracking_id]
        if self.tracking_device == TRACKING_PILOT_AND_COPILOT:
            trackers = [self.team.crew.member1.app_tracking_id]
            if self.team.crew.member2 is not None:
                trackers.append(self.team.crew.member2.app_tracking_id)
            return trackers
        if self.tracking_device == TRACKING_COPILOT:
            return [self.team.crew.member2.app_tracking_id]
        logger.error(
            f"Contestant {self.team} for navigation task {self.navigation_task} does not have a tracker ID for tracking device {self.tracking_device}"
        )
        return [""]

    def get_simulator_tracker_ids(self) -> list[str]:
        """
        Return the traccar IDs that are tied to this contestant in simulation mode.
        """
        if self.tracking_device == TRACKING_DEVICE:
            # A raw physical tracker has no associated Person, so there is no simulator ID to report.
            return []
        if self.tracking_device == TRACKING_PILOT:
            # Only the pilot's phone: accepting either phone is what TRACKING_PILOT_AND_COPILOT is for
            return [self.team.crew.member1.simulator_tracking_id]
        if self.tracking_device == TRACKING_PILOT_AND_COPILOT:
            trackers = [self.team.crew.member1.simulator_tracking_id]
            if self.team.crew.member2 is not None:
                trackers.append(self.team.crew.member2.simulator_tracking_id)
            return trackers
        if self.tracking_device == TRACKING_COPILOT:
            return [self.team.crew.member2.simulator_tracking_id]
        logger.error(
            f"Contestant {self.team} for navigation task {self.navigation_task} does not have a simulator tracker ID for tracking device {self.tracking_device}"
        )
        return [""]

    @property
    def tracker_id_display(self) -> list[dict]:
        devices = []
        # Set by the list serializer, which finds the users of all flights in one query
        known_users = getattr(self, "_known_user_emails", None)

        def has_user(email) -> bool:
            if known_users is not None:
                return (email or "").lower() in known_users
            return get_user_model().objects.filter(email=email).exists()

        if self.tracking_device == TRACKING_DEVICE:
            devices.append({"tracker": self.tracker_device_id, "has_user": True})
        if self.tracking_device in (TRACKING_PILOT, TRACKING_PILOT_AND_COPILOT) and self.team.crew.member1 is not None:
            devices.append(
                {
                    "tracker": self.team.crew.member1.email,
                    "has_user": has_user(self.team.crew.member1.email),
                }
            )
        if (
            self.tracking_device in (TRACKING_COPILOT, TRACKING_PILOT_AND_COPILOT)
            and self.team.crew.member2 is not None
        ):
            devices.append(
                {
                    "tracker": self.team.crew.member2.email,
                    "has_user": has_user(self.team.crew.member2.email),
                }
            )
        return devices

    def generate_position_block_for_contestant(
        self, position_data: dict, device_time: datetime.datetime
    ) -> ContestantReceivedPosition:
        """
        Helper function that constructs a position object from a traccar position message.
        """

        return ContestantReceivedPosition(
            contestant=self,
            time=device_time,
            latitude=float(position_data["latitude"]),
            longitude=float(position_data["longitude"]),
            altitude=float(position_data["altitude"]),
            speed=float(position_data["speed"]),
            course=float(position_data["attributes"].get("course", 0)),
            battery_level=float(position_data["attributes"].get("batteryLevel", -1.0)),
            position_id=position_data["id"],
            device_id=position_data["deviceId"],
            processor_received_time=position_data.get("processor_received_time"),
            calculator_received_time=position_data.get("calculator_received_time"),
            server_time=position_data.get("server_time"),
        )

    @classmethod
    def get_contestant_for_device_at_time(
        cls, tracking_service: TrackingService, device: str, stamp: datetime.datetime
    ) -> list[tuple["Contestant", bool]]:
        """
        Retrieves the contestant that owns the tracking device for the time stamp. Returns an extra flag "is_simulator"
        which is true if the contestant is running the simulator tracking ID.
        """
        results = []
        results.extend(cls._try_to_get_tracker_tracking(tracking_service, device, stamp))
        results.extend(cls._try_to_get_pilot_tracking(device, stamp))
        results.extend(cls._try_to_get_copilot_tracking(device, stamp))

        # Deduplicate based on contestant pk
        seen_pks = set()
        unique_results = []
        for contestant, is_simulator in results:
            if contestant.pk not in seen_pks:
                unique_results.append((contestant, is_simulator))
                seen_pks.add(contestant.pk)
        return unique_results

    @classmethod
    def _try_to_get_tracker_tracking(
        cls, tracking_service: TrackingService, device: str, stamp: datetime.datetime
    ) -> list[tuple["Contestant", bool]]:
        """
        Retrieve contestant that matches tracking device at time
        """
        # Device belongs to contestant from 30 minutes before takeoff
        contestants = list(
            cls.objects.filter(
                tracker_device_id=device,
                tracker_start_time__lte=stamp,
                tracking_device=TRACKING_DEVICE,
                tracking_service=tracking_service,
                finished_by_time__gte=stamp,
                contestanttrack__calculator_finished=False,
            )
        )
        return [(c, False) for c in contestants]

    @classmethod
    def _try_to_get_pilot_tracking(cls, device: str, stamp: datetime.datetime) -> list[tuple["Contestant", bool]]:
        """
        Retrieve contestant that matches pilot tracking app at time
        """
        contestants = list(
            cls.objects.filter(
                Q(team__crew__member1__app_tracking_id=device) | Q(team__crew__member1__simulator_tracking_id=device),
                tracker_start_time__lte=stamp,
                finished_by_time__gte=stamp,
                contestanttrack__calculator_finished=False,
                tracking_device__in=(TRACKING_PILOT, TRACKING_PILOT_AND_COPILOT),
            ).select_related("team__crew__member1")
        )
        results = []
        for contestant in contestants:
            is_simulator = False
            if contestant.team.crew.member1:
                if contestant.team.crew.member1.simulator_tracking_id == device:
                    is_simulator = True
            results.append((contestant, is_simulator))
        return results

    @classmethod
    def _try_to_get_copilot_tracking(cls, device: str, stamp: datetime.datetime) -> list[tuple["Contestant", bool]]:
        """
        Retrieve contestant that matches copilot tracking app at time
        """
        contestants = list(
            cls.objects.filter(
                Q(team__crew__member2__app_tracking_id=device) | Q(team__crew__member2__simulator_tracking_id=device),
                tracker_start_time__lte=stamp,
                finished_by_time__gte=stamp,
                contestanttrack__calculator_finished=False,
                tracking_device__in=(TRACKING_COPILOT, TRACKING_PILOT_AND_COPILOT),
            ).select_related("team__crew__member2")
        )
        results = []
        for contestant in contestants:
            is_simulator = False
            if contestant.team.crew.member2:
                if contestant.team.crew.member2.simulator_tracking_id == device:
                    is_simulator = True
            results.append((contestant, is_simulator))
        return results

    def is_currently_visible_on_live_map(self) -> bool:
        """
        Whether this contestant's calculator is running AND enough real time has passed for its
        delayed position data to have actually started appearing on the live map.

        display.calculators.contestant_processor.py's ContestantProcessor withholds every
        position until device_time + calculation_delay_minutes before processing/transmitting it
        (self.delay) - calculator_started alone says nothing about whether that delay has
        elapsed yet. Without this check, a "currently live"/"active now" indicator would tell
        spectators a contestant can be watched the instant its calculator starts, even though
        the map has nothing to show for calculation_delay_minutes more minutes.

        tracker_start_time is used as the delay's anchor (rather than the actual first received
        position's device_time, which isn't modeled relationally) - a reasonable proxy given
        tracking is expected to begin at or close to that time.
        """
        track = getattr(self, "contestanttrack", None)
        if track is None or not track.calculator_started or track.calculator_finished:
            return False
        now = datetime.datetime.now(datetime.timezone.utc)
        if self.finished_by_time <= now:
            return False
        delay = datetime.timedelta(minutes=self.navigation_task.calculation_delay_minutes)
        return now >= self.tracker_start_time + delay

    @property
    def is_simulator_flight(self) -> bool:
        """The flight is a simulator flight: declared so, or (for older flights without a declaration) tracked by the simulator."""
        if self.flight_mode:
            return self.flight_mode == FLIGHT_MODE_SIMULATOR
        return self.has_been_tracked_by_simulator

    def accepts_positions_from(self, is_simulator: bool) -> bool:
        """
        Whether positions tracked by the simulator tracking ID (is_simulator) or by a real tracker or the app (not
        is_simulator) are used for this flight: the task's simulator policy and the flight mode the pilot declared must
        both agree.
        """
        return self.positions_ignored_reason(is_simulator) is None

    def positions_ignored_reason(self, is_simulator: bool) -> Optional[str]:
        """
        Why positions tracked by the simulator tracking ID (is_simulator) or by a real tracker or the app (not is_simulator) are not
        used for this flight, in words for the pilot; None when they are used.
        """
        if not policy_allows(self.navigation_task.simulator_policy, is_simulator):
            if is_simulator:
                return "This task does not accept flights flown in a simulator, so your simulator positions are ignored."
            return "This task is for flight simulators only, so positions from the app or a tracker are ignored."
        if self.flight_mode and (self.flight_mode == FLIGHT_MODE_SIMULATOR) != is_simulator:
            if is_simulator:
                return (
                    "This flight was booked as a real aircraft flight, so your simulator positions are ignored. "
                    "Book a new flight as a simulator flight to fly it in the simulator."
                )
            return (
                "This flight was booked as a simulator flight, so positions from the app or a tracker are ignored. "
                "Book a new flight as a real aircraft flight to fly it for real."
            )
        return None

    def note_blocked_positions(self, at: Optional[datetime.datetime] = None) -> bool:
        """
        Records that positions were ignored because of the simulator policy or the flight mode (only the first time; the positions
        themselves are not kept). Returns true when this was the first time.
        """
        if self.blocked_positions_at is not None:
            return False
        self.blocked_positions_at = at or datetime.datetime.now(datetime.timezone.utc)
        try:
            self.save(update_fields=("blocked_positions_at",))
        except Exception:
            logger.exception(f"Failed noting ignored positions for {self}")
        return True

    def note_mock_positions(self, at: Optional[datetime.datetime] = None) -> bool:
        """
        Records that the tracking phone reported a simulated position (only the first time). The positions are scored as usual: this
        only tells the organizers. Returns true when this was the first time.
        """
        if self.mock_positions_at is not None:
            return False
        self.mock_positions_at = at or datetime.datetime.now(datetime.timezone.utc)
        try:
            self.save(update_fields=("mock_positions_at",))
        except Exception:
            logger.exception(f"Failed noting simulated positions for {self}")
        return True

    def is_currently_tracked_by_device(self, device_id: str) -> bool:
        """
        Returns true unless tracking_device is TRACKING_PILOT_AND_COPILOT because the contestant cannot be tracked
        by any other device. In the case where tracking_device is TRACKING_PILOT_AND_COPILOT the function returns true
        if we responded to this device_id the last time, or the was no loss time. Otherwise it will return false.
        """
        if self.tracking_device == TRACKING_PILOT_AND_COPILOT:
            key = f"latest_tracking_device_{self.pk}"
            previously_used_device_id = cache.get(key)
            if previously_used_device_id == device_id or previously_used_device_id is None:
                if previously_used_device_id is None:
                    logger.debug(f"{self}: Setting tracking device to {device_id}")
                cache.set(key, device_id, TRACKING_DEVICE_TIMEOUT)
                return True
            return False
        return True

    def get_traccar_track(
        self,
        tracker_start_time: Optional[datetime.datetime] = None,
        finished_by_time: Optional[datetime.datetime] = None,
    ) -> list[dict]:
        """
        Return the full track for the contestant interval (or the one given) from traccar. All available tracking for
        the contestant is merged.
        """
        traccar = get_traccar_instance()
        device_ids = traccar.get_device_ids_for_contestant(self)

        tracks = []
        for device_id in device_ids:
            track = traccar.get_positions_for_device_id(
                device_id, tracker_start_time or self.tracker_start_time, finished_by_time or self.finished_by_time
            )
            augment_positions_from_traccar(track)
            tracks.append(track)
        logger.debug(f"Returned {len(tracks)} with lengths {', '.join([str(len(item)) for item in tracks])}")
        return merge_tracks(tracks)

    def get_flymaster_track(
        self,
        tracker_start_time: Optional[datetime.datetime] = None,
        finished_by_time: Optional[datetime.datetime] = None,
    ) -> list[dict]:
        track = []
        for report in FlymasterData.objects.filter(
            identifier=self.tracker_device_id,
            timestamp__gte=tracker_start_time or self.tracker_start_time,
            timestamp__lte=(finished_by_time or self.finished_by_time) + datetime.timedelta(minutes=1),
        ).order_by("timestamp"):
            contestant, identifier, positions = build_positions_from_flymaster(report.data)
            track.extend(positions)
        return track

    def get_track(self) -> QuerySet[ContestantReceivedPosition]:
        """
        Get the track for the contestant.  We only want the track that is used for the last calculation. This is always
        stored in the ContestantReceivedPosition objects, which is cleared whenever a calculation is restarted. This
        means that this function will always only return the data that is used for the latest calculation up until
        this time.
        """
        return self.contestantreceivedposition_set.all()

    def get_latest_position(self) -> Optional[ContestantReceivedPosition]:
        return self.get_track().last()

    def record_actual_gate_time(self, gate_name: str, passing_time: datetime.datetime):
        """
        Record the time of a gate passing to the database.
        """
        from display.models import ActualGateTime

        ActualGateTime.objects.update_or_create(gate=gate_name, contestant=self, defaults={"time": passing_time})

    def record_score_by_gate(self, gate_name: str, score: float):
        """
        Recall the cumulative score at a gate
        """
        from display.models import GateCumulativeScore

        gate_score, _ = GateCumulativeScore.objects.get_or_create(gate=gate_name, contestant=self)
        gate_score.points += score
        gate_score.save()

    def reset_track_and_score(self):
        """
        Reset all scoring and the track to start again
        """
        from display.models import ContestantTrack, PlayingCard
        from websocket_channels import sends_deferred_until_commit

        # All or nothing: a failure part way used to leave, for instance, the log deleted but the track and the
        # positions kept. The websocket messages the steps send are built and sent after the commit (and dropped on a
        # rollback).
        with sends_deferred_until_commit(), transaction.atomic():
            # The task's tracks first, in primary key order, as display.services.task_scoring._recompute locks them:
            # the reset below writes this track and then recomputes the task, and taking this track's lock before the
            # others would deadlock with a recomputation running at the same time. (Without a join, like there: a
            # locking read over a join would lock the contestant rows as well.)
            task_contestant_ids = list(
                type(self).objects.filter(navigation_task_id=self.navigation_task_id).values_list("pk", flat=True)
            )
            list(
                ContestantTrack.objects.select_for_update()
                .filter(contestant_id__in=task_contestant_ids)
                .order_by("pk")
                .values_list("pk", flat=True)
            )
            PlayingCard.clear_cards(self)
            self.scorelogentry_set.all().delete()
            self.trackannotation_set.all().delete()
            self.gatecumulativescore_set.all().delete()
            self.actualgatetime_set.all().delete()
            self.contestantreceivedposition_set.all().delete()
            self.contestanttrack.reset()
            type(self).objects.filter(pk=self.pk).update(
                score_version=F("score_version") + 1, track_version=F("track_version") + 1
            )
        self.refresh_from_db(fields=["score_version", "track_version"])

    def generate_processing_statistics(self) -> bytes:
        """
        Generate a matplotlib chart showing the processing statistics for the contestants. Returns the binary (png)
        image.
        """
        # Imported lazily: this is the only method in this module that touches
        # numpy/matplotlib, and this module is imported by every process on
        # the calculator path (including the live-calculator worker pool),
        # none of which ever call it.
        import numpy as np
        import matplotlib.pyplot as plt
        from display.models import ContestantReceivedPosition

        stored_positions = ContestantReceivedPosition.objects.filter(contestant=self)
        total_delay = []
        transmission_delay = []
        processor_queueing_delay = []
        calculator_queueing_delay = []
        calculation_delay = []
        elapsed = []
        start_time = None
        for position in stored_positions:
            if start_time is None:
                start_time = position.time
            elapsed.append((position.time - start_time).total_seconds())
            if position.websocket_transmitted_time:
                total_delay.append((position.websocket_transmitted_time - position.time).total_seconds())
            else:
                total_delay.append(np.nan)
            if position.server_time:
                transmission_delay.append((position.server_time - position.time).total_seconds())
            else:
                transmission_delay.append(np.nan)
            if position.websocket_transmitted_time and position.calculator_received_time:
                calculation_delay.append(
                    (position.websocket_transmitted_time - position.calculator_received_time).total_seconds()
                )
            else:
                calculation_delay.append(np.nan)
            if position.server_time and position.processor_received_time:
                processor_queueing_delay.append(
                    (position.processor_received_time - position.server_time).total_seconds()
                )
            else:
                processor_queueing_delay.append(np.nan)
            if position.processor_received_time and position.calculator_received_time:
                calculator_queueing_delay.append(
                    (position.calculator_received_time - position.processor_received_time).total_seconds()
                )
            else:
                calculator_queueing_delay.append(np.nan)
        plt.figure()
        (total_delay_line,) = plt.plot(elapsed, total_delay, label="Total delay")
        (transmission_delay_line,) = plt.plot(elapsed, transmission_delay, label="Transmission delay")
        (processor_queueing_delay_line,) = plt.plot(elapsed, processor_queueing_delay, label="Processor queue delay")
        (calculator_queueing_delay_line,) = plt.plot(elapsed, calculator_queueing_delay, label="Calculator queue delay")
        (calculation_delay_line,) = plt.plot(elapsed, calculation_delay, label="Calculation delay")
        plt.legend(
            handles=[
                total_delay_line,
                transmission_delay_line,
                processor_queueing_delay_line,
                calculator_queueing_delay_line,
                calculation_delay_line,
            ]
        )
        plt.ylabel("Delay (s)")
        plt.xlabel("Time since start (s)")
        plt.title(f"Processing delays for {self}")
        figdata = BytesIO()
        plt.savefig(figdata, format="png")
        plt.close()
        figdata.seek(0)
        return figdata
