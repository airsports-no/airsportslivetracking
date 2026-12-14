import logging
import typing
from typing import Optional

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError, ObjectDoesNotExist
from django.db import models
from django.templatetags.static import static
from django_countries.fields import CountryField
from guardian.shortcuts import assign_perm, get_users_with_perms
from location_field.models.plain import PlainLocationField
from timezone_field import TimeZoneField

from display.utilities.country_code_utilities import get_country_code_from_location, CountryNotFoundException
from display.utilities.tracking_definitions import (
    TRACKING_PILOT_AND_COPILOT,
    TRACKING_DEVICES,
    TRACKING_DEVICE,
    TRACKING_COPILOT,
    TRACKING_PILOT,
    TrackingService,
)

if typing.TYPE_CHECKING:
    from display.models import Team

logger = logging.getLogger(__name__)


class ContestTeam(models.Model):
    """
    Represents the signup of a team to a contest. Includes useful default parameters for use when creating contestants
    for the team.
    """

    contest = models.ForeignKey("Contest", on_delete=models.CASCADE)
    team = models.ForeignKey("Team", on_delete=models.CASCADE)
    air_speed = models.FloatField(default=70, help_text="The planned airspeed for the contestant")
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
        help_text="ID of physical tracking device that will be brought into the plane. Leave empty if official Air Sports Live Tracking app is used. Note that only a single tracker is to be used per plane.",
        blank=True,
        null=True,
    )

    class Meta:
        unique_together = ("contest", "team")

    def clean(self):
        if self.tracking_device == TRACKING_DEVICE and (
            self.tracker_device_id is None or len(self.tracker_device_id) == 0
        ):
            raise ValidationError(
                f"Tracking device is set to {self.get_tracking_device_display()}, but no tracker device ID is supplied"
            )
        try:
            if self.tracking_device == TRACKING_COPILOT and self.team.crew.member2 is None:
                raise ValidationError(
                    f"Tracking device is set to {self.get_tracking_device_display()}, but there is no copilot"
                )
        except ObjectDoesNotExist:
            pass

    def __str__(self):
        return str(self.team)

    def get_tracker_id(self) -> str:
        if self.tracking_device == TRACKING_DEVICE:
            return self.tracker_device_id
        if self.tracking_device in (TRACKING_PILOT, TRACKING_PILOT_AND_COPILOT):
            return self.team.crew.member1.app_tracking_id
        if self.tracking_device == TRACKING_COPILOT:
            return self.team.crew.member2.app_tracking_id
        logger.error(
            f"ContestTeam {self.team} for contest {self.contest} does not have a tracker ID for tracking device {self.tracking_device}"
        )
        return ""

    def get_tracker_ids(self) -> list[str]:
        """
        Every tracker a flight of this team will use: the same set as Contestant.get_tracker_ids gives the flight made from
        it (a team tracked on either phone has both phones' ids there), where get_tracker_id has only the first. What the
        scheduler keeps apart.
        """
        crew = self.team.crew
        if self.tracking_device == TRACKING_DEVICE:
            return [self.tracker_device_id or ""]
        if self.tracking_device == TRACKING_PILOT:
            return [crew.member1.app_tracking_id if crew.member1 else ""]
        if self.tracking_device == TRACKING_PILOT_AND_COPILOT:
            ids = [crew.member1.app_tracking_id if crew.member1 else ""]
            if crew.member2 is not None:
                ids.append(crew.member2.app_tracking_id)
            return ids
        if self.tracking_device == TRACKING_COPILOT and crew.member2 is not None:
            return [crew.member2.app_tracking_id]
        return [""]


def default_standings_points_table() -> list[int]:
    """Points for a first, second, third… place in a task when the overall result is made from standings points."""
    return [25, 20, 16, 13, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1]


def validate_points_table(table) -> None:
    """A points table is a list of numbers that are not negative (shared by the contest and the series)."""
    if not isinstance(table, list) or not all(
        isinstance(item, (int, float)) and not isinstance(item, bool) and item >= 0 for item in table
    ):
        raise ValidationError("The points table is a list of numbers that are not negative.")


class Contest(models.Model):
    """
    A contest represents a flying competition that consists of a set of tasks. A contest has a time period and a
    location (shown in the public contest list) together with other useful parameters.
    """

    DESCENDING = "desc"
    ASCENDING = "asc"
    SORTING_DIRECTION = ((DESCENDING, "Highest score is best"), (ASCENDING, "Lowest score is best"))
    summary_score_sorting_direction = models.CharField(
        default=ASCENDING,
        choices=SORTING_DIRECTION,
        help_text="Whether the lowest (ascending) or highest (descending) score is the best result",
        max_length=50,
        blank=True,
    )
    autosum_scores = models.BooleanField(
        default=True,
        help_text="If true, contest summary points for a team will be updated with the new sum when any task is updated",
    )
    SUM_OF_SCORES = "sum_of_scores"
    STANDINGS_POINTS = "standings_points"
    OVERALL_RESULT_METHODS = (
        (SUM_OF_SCORES, "Sum of task scores"),
        (STANDINGS_POINTS, "Standings points per task placing"),
    )
    overall_result_method = models.CharField(
        max_length=20,
        choices=OVERALL_RESULT_METHODS,
        default=SUM_OF_SCORES,
        help_text="How the overall result is made when scores are summed automatically: add the task scores, or give "
        "points for the place in each task (FAI Annex 9, 6.7.7) and add the points. With standings points the highest "
        "total always wins.",
    )
    standings_points_table = models.JSONField(
        default=default_standings_points_table,
        blank=True,
        help_text="Points for first, second, third… place in a task. Used with standings points; later places get nothing.",
    )
    name = models.CharField(max_length=100, unique=True)
    time_zone = TimeZoneField()
    location = PlainLocationField(
        based_fields=["city"],
        zoom=7,
        help_text="Text field with latitude, longitude (two comma-separated numbers). Select the location using the embedded map.",
    )
    start_time = models.DateTimeField(
        help_text="The start time of the contest. Used for sorting. All navigation tasks should ideally be within this time interval."
    )
    finish_time = models.DateTimeField(
        help_text="The finish time of the contest. Used for sorting. All navigation tasks should ideally be within this time interval."
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    organizing_club = models.ForeignKey(
        "Club",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        help_text="Optional club whose active club-level access grant should apply to this contest.",
    )
    contest_teams = models.ManyToManyField("Team", blank=True, through=ContestTeam)
    is_public = models.BooleanField(
        default=False,
        help_text="A public contest is visible to everybody, also people who are not logged in. A private contest is only visible to the people given access to it.",
    )
    is_featured = models.BooleanField(
        default=False,
        help_text="Always equal to is_public (kept for the apps that still read it).",
    )
    shared_with_squadrons = models.ManyToManyField(
        "Squadron",
        blank=True,
        through="SquadronContestShare",
        related_name="contests",
        help_text="The members of these squadrons can see the contest, also when it is private, and take part in it.",
    )
    contest_website = models.CharField(help_text="URL to contest website", blank=True, default="", max_length=300)
    header_image = models.ImageField(
        null=True,
        blank=True,
        help_text="Nice image that is shown on top of the event information on the map.",
    )
    logo = models.ImageField(
        null=True,
        blank=True,
        help_text="Quadratic logo that is shown next to the event in the event list",
    )
    country = CountryField(
        blank=True,
        null=True,
        help_text="Optional, if omitted country will be inferred from latitude and longitude if they are provided.",
    )

    @property
    def latitude(self) -> float:
        try:
            return float(self.location.split(",")[0])
        except (ValueError, IndexError, AttributeError):
            return 0.0

    @property
    def longitude(self) -> float:
        try:
            return float(self.location.split(",")[1])
        except (ValueError, IndexError, AttributeError):
            return 0.0

    @property
    def country_flag_url(self):
        if self.country:
            return static("flags/3x2/" + str(self.country) + ".svg")
        return None

    @property
    def share_string(self):
        """
        What are the access rules for the contest.
        """
        return "Public" if self.is_public else "Private"

    def delete(self, *args, **kwargs):
        """As NavigationTask.delete: the calculators of every contestant of the contest are stopped first."""
        from display.models import Contestant
        from display.utilities.calculator_termination_utilities import (
            CalculatorsStillRunning,
            delete_retrying,
            stop_calculators,
        )

        if not stop_calculators(Contestant.objects.filter(navigation_task__contest=self).values_list("pk", flat=True)):
            raise CalculatorsStillRunning(
                "Some of the live calculators have not stopped yet, so nothing was deleted. Try again in a minute."
            )
        attempts = []

        def attempt():
            # A retry starts from the row as the database has it: the signals of a refused attempt changed this instance.
            attempts.append(1)
            instance = self if len(attempts) == 1 else Contest.objects.get(pk=self.pk)
            return super(Contest, instance).delete(*args, **kwargs)

        return delete_retrying(attempt)

    def save(self, *args, **kwargs):
        # is_featured only remains for the apps that still read it: it always equals is_public
        self.is_featured = self.is_public
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "is_public" in update_fields:
            kwargs["update_fields"] = {*update_fields, "is_featured"}
        super().save(*args, **kwargs)

    @property
    def overall_sorting_direction(self) -> str:
        """The direction the overall result is sorted in: standings points are always won by the highest total."""
        if self.overall_result_method == self.STANDINGS_POINTS:
            return self.DESCENDING
        return self.summary_score_sorting_direction

    def clean(self):
        super().clean()
        validate_points_table(self.standings_points_table)
        if self.overall_result_method == self.STANDINGS_POINTS and not self.standings_points_table:
            raise ValidationError("An overall result by standings points needs a points table.")

    def __str__(self):
        return self.name

    class Meta:
        ordering = ("-start_time", "-finish_time")
        indexes = [
            # Supports the public/featured dashboard-polling filter (ContestantViewSet.get_queryset
            # and similar): is_public and is_featured are plain BooleanFields with no automatic
            # index, and this exact combination is queried at high frequency (Query Insights:
            # ~475k calls, ~3100 rows scanned per row returned).
            models.Index(fields=["is_public", "is_featured"]),
        ]

    @property
    def country_codes(self) -> set[str]:
        """
        The list of all country codes when navigation tasks are located
        """
        return set([navigation_task.country_code for navigation_task in self.navigationtask_set.all()])

    @property
    def country_names(self) -> set[str]:
        """
        The list of all countries where navigation tasks are located
        """
        return set([navigation_task.country_name for navigation_task in self.navigationtask_set.all()])

    def initialise(self, user: "MyUser"):
        """
        Must be called when a contest is created in order to initialise correct time zones and permissions.
        """
        self.created_by = user
        self.start_time = self.start_time.replace(tzinfo=self.time_zone)
        self.finish_time = self.finish_time.replace(tzinfo=self.time_zone)
        self.save()
        assign_perm("delete_contest", user, self)
        assign_perm("view_contest", user, self)
        assign_perm("add_contest", user, self)
        assign_perm("change_contest", user, self)

    def replace_team(self, old_team: Optional["Team"], new_team: "Team", tracking_data: dict) -> ContestTeam:
        """
        Whenever a ContestTeam is modified, we need to update all navigation tasks, contest summaries, tasks summaries,
        and team test scores.
        """
        from display.models import Contestant, ContestSummary, TaskSummary, TeamTestScore

        ContestTeam.objects.filter(contest=self, team=old_team).delete()
        ContestTeam.objects.filter(contest=self, team=new_team).delete()
        ct = ContestTeam.objects.create(contest=self, team=new_team, **tracking_data)
        Contestant.objects.filter(navigation_task__contest=self, team=old_team).update(team=new_team)
        ContestSummary.objects.filter(contest=self, team=old_team).update(team=new_team)
        TaskSummary.objects.filter(task__contest=self, team=old_team).update(team=new_team)
        TeamTestScore.objects.filter(task_test__task__contest=self, team=old_team).update(team=new_team)
        return ct

    def make_public(self):
        """
        Makes the contest visible to everybody and listed in the public views.
        """
        self.is_public = True
        self.is_featured = True
        self.save()

    def make_private(self):
        """
        Make the contest private so that it is visible only by the users with explicit access. Any public navigation
        tasks in the contest will also be made private.
        """
        self.is_public = False
        self.is_featured = False
        self.navigationtask_set.all().update(is_featured=False, is_public=False)
        self.save()

    @classmethod
    def visible_contests_for_user(cls, user: User):
        from display.services.contest_visibility import visible_contests

        return visible_contests(user)

    @property
    def contest_team_count(self):
        return self.contest_teams.all().count()

    @property
    def editors(self) -> list:
        """
        Return the list of users that have permissions to change the contest.
        """
        users = get_users_with_perms(self, attach_perms=True)
        return [user for user, permissions in users.items() if "change_contest" in permissions]


class HighlightedContest(models.Model):
    contest = models.ForeignKey(Contest, on_delete=models.CASCADE)
    start_time = models.DateTimeField(help_text="When the highlighting period starts")
    finish_time = models.DateTimeField(help_text="When the highlighting period ends")
    blurb = models.TextField(help_text="A nice description of why this contest is highlighted")

    def __str__(self):
        return f"Highlight for {self.contest.name}"

    def clean(self):
        if not self.contest.is_public:
            raise ValidationError("Only public contests can be highlighted")
