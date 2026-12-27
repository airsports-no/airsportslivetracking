import datetime
import logging
import typing

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import IntegrityError, models
from django.urls import reverse
from geopy import Nominatim
from geopy.exc import GeopyError
from guardian.shortcuts import get_objects_for_user, get_users_with_perms

from display.fields.my_pickled_object_field import MyPickledObjectField
from display.flight_order_and_maps.map_plotter_shared_utilities import (
    get_available_map_source_definitions_for_navigation_task,
)
from display.templatetags.frontend_urls import fe_url
from display.utilities.task_types import (
    AIRSPORTS,
    AIRSPORT_CHALLENGE,
    ANR_CORRIDOR,
    LANDING,
    POKER,
    PRECISION,
    default_task_type_key_for_family,
    get_task_type,
    SCORING_QUALITY,
    stored_task_type,
)
from display.utilities.simulator_policy import SIMULATOR_NOT_ALLOWED, SIMULATOR_POLICY_CHOICES
from display.utilities.task_information import build_navigation_task_information

if typing.TYPE_CHECKING:
    from display.models import Route, UserUploadedMap

logger = logging.getLogger(__name__)


class NavigationTask(models.Model):
    """
    The navigation task model stores information about task visibility, with a reference to the containing contest, a
    Route, and a scorecard.
    """

    name = models.CharField(max_length=200)
    contest = models.ForeignKey("Contest", on_delete=models.CASCADE)
    route = models.OneToOneField("Route", on_delete=models.PROTECT)
    original_scorecard = models.ForeignKey(
        "Scorecard",
        on_delete=models.PROTECT,
        help_text="Reference to an existing scorecard",
        related_name="navigation_task_original",
    )
    scorecard = models.OneToOneField(
        "Scorecard",
        on_delete=models.SET_NULL,
        null=True,
        help_text="The actual scorecard used for this task. The scorecard may be modified, since it must be a copy of original_scorecard.",
        related_name="navigation_task_override",
    )
    editable_route = models.ForeignKey("EditableRoute", on_delete=models.SET_NULL, null=True, blank=True)
    task_subtype = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        help_text="Detailed task subtype semantics layered on top of the coarse calculator family",
    )
    task_config = models.JSONField(default=dict, blank=True, help_text="Subtype-specific task configuration")

    @property
    def score_sorting_direction(self) -> str:
        if self.scorecard:
            from display.services.task_scoring import is_quality_task

            # The best flight of a quality task has the highest task score, whatever the scorecard's direction says
            if is_quality_task(self):
                return "desc"
            return self.scorecard.score_sorting_direction
        return "asc"

    @property
    def coarse_task_family(self) -> str:
        scorecard = self.scorecard
        if scorecard:
            return scorecard.calculator
        return self.original_scorecard.calculator

    @property
    def effective_task_subtype(self) -> str | None:
        subtype = self.task_subtype
        if subtype:
            return str(subtype)
        return default_task_type_key_for_family(self.coarse_task_family)

    @property
    def subtype_definition(self):
        subtype = self.effective_task_subtype
        if not subtype:
            return None
        return get_task_type(str(subtype))

    def requires_contestant_task_configuration(self) -> bool:
        definition = self.subtype_definition
        if definition is None:
            return False
        return definition.requires_contestant_configuration

    @property
    def task_information(self) -> dict:
        return build_navigation_task_information(self)

    start_time = models.DateTimeField(
        help_text="The start time of the navigation task. Determines the time interval where the navigation task is available for self registration if selected."
    )
    schedule_start_time = models.DateTimeField(
        null=True, blank=True, help_text="The first takeoff time when the contestant scheduler was last run"
    )
    finish_time = models.DateTimeField(
        help_text="The finish time of the navigation task. Determines the time interval where the navigation task is available for self registration if selected."
    )
    is_public = models.BooleanField(
        default=False,
        help_text="A public navigation task is visible to everybody (if its contest is public too). A private one is only visible to the people given access to the contest.",
    )
    is_featured = models.BooleanField(
        default=False,
        help_text="Always equal to is_public (kept for the apps that still read it).",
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
    minutes_to_starting_point = models.FloatField(
        default=5,
        help_text="The number of minutes from the take-off time until the starting point",
    )
    minutes_to_landing = models.FloatField(
        default=30,
        help_text="The number of minutes from the finish point to the contestant should have landed",
    )
    planning_time = models.IntegerField(
        default=45,
        help_text="The number of minutes each team has for planning the navigation task. This is only used for populating the planning time: in the starting table timeline.",
    )
    display_background_map = models.BooleanField(
        default=True,
        help_text="If checked the online tracking map shows the mapping background. Otherwise the map will be blank.",
    )
    display_secrets = models.BooleanField(
        default=True,
        help_text="If checked secret gates will be displayed on the map. Otherwise the map will only include gates that"
        " are not secret, and also not display annotations related to the secret gates.",
    )
    allow_self_management = models.BooleanField(
        default=False,
        help_text="If checked, authenticated users will be allowed to set up themselves as a contestant after having registered for the contest.",
    )
    notify_managers_on_start = models.BooleanField(
        default=False,
        help_text="If checked, everybody who manages the contest gets an e-mail when a contestant starts the task (when scoring of "
        "their flight starts). Useful for a cup where contestants fly the task on their own at different times.",
    )
    notify_managers_on_finish = models.BooleanField(
        default=False,
        help_text="If checked, everybody who manages the contest gets an e-mail with the score when a contestant has finished the "
        "task: crossed the finish line, or their tracking window ended.",
    )
    simulator_policy = models.CharField(
        max_length=20,
        choices=SIMULATOR_POLICY_CHOICES,
        default=SIMULATOR_NOT_ALLOWED,
        help_text="Whether flights flown in a flight simulator are accepted. Positions that the policy does not accept are ignored "
        "and never scored. Changes take effect within about a minute.",
    )
    show_live_score_in_app = models.BooleanField(
        default=True,
        help_text="If checked, pilots get live feedback in the mobile app while they fly: a running update of their score and "
        "gate timing in training mode. Uncheck it for competitions where the pilot should not see any of this until the "
        "results are published.",
    )
    allow_observation_registration = models.BooleanField(
        default=False,
        help_text="If checked, crews can register observation photos from the app while they are being tracked. "
        "Observations are then scored, and photos that were not marked count as missed when the flight ends.",
    )
    calculation_delay_minutes = models.FloatField(
        default=0,
        validators=[MinValueValidator(0)],
        help_text="Number of minutes processions and scores should be delayed before they are made available on the tracking map.",
    )
    _nominatim = MyPickledObjectField(default=dict, help_text="Used to hold response from geolocation service")

    def _geo_reference(self):
        """
        Perform a reverse geolocation lookup based on latitude, longitude and stores the raw result with the navigation
        task object
        """
        if settings.IS_UNIT_TESTING:
            # Keep the test suite off the rate-limited Nominatim service. Nothing in the
            # suite asserts on the resolved country_code/country_name.
            return
        if location := self.route.get_location():
            try:
                geolocator = Nominatim(user_agent="airsports.no")
                # Increased timeout to 3 seconds to be less sensitive to network jitter
                result = geolocator.reverse(f"{location[0]},{location[1]}", timeout=3)
                if result:
                    self._nominatim = result.raw
                    self.save()
            except (GeopyError, Exception) as e:
                logger.error(f"Geolocation lookup failed for NavigationTask {self.pk}: {e}")
                # We don't save anything here so it might retry later, 
                # but we prevent the 500 error for the current request.

    @property
    def country_code(self) -> str:
        if len(self._nominatim) == 0:
            self._geo_reference()
        return self._nominatim.get("address", {}).get("country_code", "")

    @property
    def country_name(self) -> str:
        if len(self._nominatim) == 0:
            self._geo_reference()
        return self._nominatim.get("address", {}).get("country", "")

    def get_projector(self) -> "Projector":
        """
        Returns a Projector instance for the navigation task, centered on the first waypoint.
        """
        from display.utilities.coordinate_utilities import Projector

        location = self.route.get_location()
        if location:
            return Projector(location[0], location[1])
        # Backbone-less subtypes (circle, turnpoint hunt, limited fuel turnpoint
        # hunt) have an empty Route, so fall back to the task's free-map markers
        # before giving up on Projector(0, 0) - which puts the whole world on one
        # side of the projection and badly distorts any distance measured near
        # the task's real location (e.g. CircleCalculator's radius check).
        from display.flight_order_and_maps.effective_route_rendering import get_task_catalogue_targets

        for target in get_task_catalogue_targets(self):
            coordinates = target.get("coordinates")
            if isinstance(coordinates, list) and len(coordinates) == 2:
                longitude, latitude = coordinates
                return Projector(latitude, longitude)
        return Projector(0, 0)

    @classmethod
    def create(cls, **kwargs) -> "NavigationTask":
        kwargs.pop("score_sorting_direction", None)
        task = cls.objects.create(**kwargs)
        task.assign_scorecard_from_original(force=False)
        return task

    @classmethod
    def get_visible_navigation_tasks(cls, user: User):
        """
        Retrieve all navigation tasks that either are public or where the user has view permissions to the contest
        """
        from display.services.contest_visibility import visible_navigation_tasks_q

        return NavigationTask.objects.filter(visible_navigation_tasks_q(user))

    def get_available_user_maps(self) -> set["UserUploadedMap"]:
        """
        Retrieve all user uploaded maps for which the user has view permissions.
        """
        from display.models import UserUploadedMap

        users = get_users_with_perms(self.contest, attach_perms=True)
        maps = set(UserUploadedMap.objects.filter(unprotected=True))
        # Always include maps owned outright by someone with contest access, regardless of
        # whether the view_useruploadedmap guardian grant below actually exists for them - a
        # map created through a path that skipped assign_perm (e.g. Django admin's add form,
        # which knows nothing about this app's permission-assignment convention) would
        # otherwise be permanently invisible to its own owner, even within contests they
        # manage.
        maps.update(UserUploadedMap.objects.filter(user__in=users))
        for user in users:
            maps.update(
                get_objects_for_user(
                    user, "display.view_useruploadedmap", klass=UserUploadedMap, accept_global_perms=False
                )
            )
        return UserUploadedMap.objects.filter(pk__in=(item.pk for item in maps))

    def get_available_map_sources(self, user) -> list[dict]:
        return get_available_map_source_definitions_for_navigation_task(
            self,
            user,
            uploaded_maps=self.get_available_user_maps(),
        )

    # @property
    # def is_landscaped_best(self)->bool:

    @property
    def is_poker_run(self) -> bool:
        return POKER in self.scorecard.task_type

    @property
    def tracking_link(self) -> str:
        """
        URL for the online tracking map
        """
        return fe_url("COMPETITION_MAP_DETAIL", contestId=self.contest.pk, navigationTaskId=self.pk)

    @property
    def everything_public(self):
        return self.is_public and self.contest.is_public

    @property
    def share_string(self):
        return "Public" if self.is_public else "Private"

    def delete(self, *args, **kwargs):
        """
        The live calculators of the task's contestants are stopped first, and the delete tried again if a score they
        wrote meanwhile made the database refuse it: it would otherwise fail with an internal server error.
        """
        from display.utilities.calculator_termination_utilities import (
            CalculatorsStillRunning,
            delete_retrying,
            stop_calculators,
        )

        if not stop_calculators(self.contestant_set.values_list("pk", flat=True)):
            raise CalculatorsStillRunning(
                "Some of the live calculators have not stopped yet, so nothing was deleted. Try again in a minute."
            )
        attempts = []

        def attempt():
            # The delete's signals change this instance (they delete its tasktest, for one): a refused attempt rolls the
            # database back but not that, so a retry starts from the row as the database has it.
            attempts.append(1)
            instance = self if len(attempts) == 1 else NavigationTask.objects.get(pk=self.pk)
            return super(NavigationTask, instance).delete(*args, **kwargs)

        return delete_retrying(attempt)

    def save(self, *args, **kwargs):
        # is_featured only remains for the apps that still read it: it always equals is_public
        self.is_featured = self.is_public
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "is_public" in update_fields:
            kwargs["update_fields"] = {*update_fields, "is_featured"}
        super().save(*args, **kwargs)

    @property
    def display_contestant_rank_summary(self):
        """
        Returns true if the number of task objects for the contest for this navigation task is greater than 1
        :return:
        """
        from display.models import Task

        return Task.objects.filter(contest=self.contest).count() > 1

    @property
    def earliest_takeoff_time(self) -> datetime.datetime:
        """
        Return the first takeoff time for any contestant in the navigation task or the navigation task start time
        """
        try:
            return self.contestant_set.all().order_by("takeoff_time")[0].takeoff_time
        except IndexError:
            return self.start_time

    @property
    def latest_finished_by_time(self) -> datetime.datetime:
        """
        Return the latest finished by time for any contestant in a navigation task or the navigation task finish time
        """
        try:
            return self.contestant_set.all().order_by("-finished_by_time")[0].finished_by_time
        except IndexError:
            return self.finish_time

    @property
    def duration(self) -> datetime.timedelta:
        return self.latest_finished_by_time - self.earliest_takeoff_time

    def contestants_being_tracked(self, now: typing.Optional[datetime.datetime] = None) -> list:
        """The contestants whose flight is being tracked live now: the tracking window has opened, and it, or the
        calculation delay after it (positions are held back that long), has not ended, and the calculator has not
        finished. Test flights are left out: they are scored from a generated track, not live. Reads contestant_set
        (and its contestanttrack) through any prefetch."""
        now = now or datetime.datetime.now(datetime.timezone.utc)
        delay = datetime.timedelta(minutes=self.calculation_delay_minutes)
        flying = []
        for contestant in self.contestant_set.all():
            if contestant.is_test_flight:
                continue
            if not contestant.tracker_start_time <= now < contestant.finished_by_time + delay:
                continue
            track = getattr(contestant, "contestanttrack", None)
            if track is not None and track.calculator_finished:
                continue
            flying.append(contestant)
        return flying

    class Meta:
        ordering = ("start_time", "finish_time")
        indexes = [
            # Supports the public/featured dashboard-polling filter (ContestantViewSet.get_queryset
            # and similar): is_public and is_featured are plain BooleanFields with no automatic
            # index, and this exact combination is queried at high frequency (Query Insights:
            # ~475k calls, ~3100 rows scanned per row returned).
            models.Index(fields=["is_public", "is_featured"]),
        ]

    def user_has_change_permissions(self, user: User) -> bool:
        """
        Returns true if the user is allowed to modify the contest of the navigation task
        """
        return user.is_superuser or user.has_perm("display.change_contest", self.contest)

    def __str__(self):
        return "{}: {}".format(self.name, self.start_time.strftime("%Y-%m-%d"))

    def assign_scorecard_from_original(self, force: bool = False):
        """
        Makes a copy of original_scorecard and saves it as the new scorecard after deleting the old one.

        :force: If true, override scorecard. Otherwise only overwrite if it does not already exist
        """
        if not self.scorecard or force:
            if self.scorecard:
                self.scorecard.delete()
            self.scorecard = self.original_scorecard.copy(self.pk)
            # Link the new scorecard to this task before touching its fields below, not after -
            # Scorecard's pre_save signal (update_contestant_initial_score, signals.py) propagates
            # an initial_score change onto every existing contestant's track via the scorecard's
            # reverse `navigation_task_override` relation, which only resolves once this FK is
            # actually persisted (relevant on `force=True`, i.e. resetting an in-progress task's
            # scorecard back to standard - a brand new task has no contestants yet either way).
            self.save(update_fields=("scorecard",))
            from display.services.task_scoring import default_scorecard_values

            definition = stored_task_type(self)
            if definition.scoring_model == SCORING_QUALITY:
                # Only the fresh per-task copy is touched, never original_scorecard itself - the same "FAI
                # Precision"/"FAI ANR" originals are shared with legacy tasks, which must keep their
                # ascending-from-zero defaults untouched. A quality task sorts descending and nobody has scored
                # anything until they fly.
                self.scorecard.score_sorting_direction = "desc"
                self.scorecard.initial_score = 0
                for name, value in default_scorecard_values(definition).items():
                    self.scorecard.config[name] = value
                self.scorecard.save(update_fields=("score_sorting_direction", "initial_score", "config"))
            if hasattr(self, "tasktest"):
                self.tasktest.sorting = self.score_sorting_direction
                self.tasktest.save(update_fields=["sorting"])
                self.tasktest.task.summary_score_sorting_direction = self.score_sorting_direction
                self.tasktest.task.save(update_fields=["summary_score_sorting_direction"])

    def refresh_editable_route(self) -> typing.Optional["Route"]:
        """
        Create a new Route object to replace the old from the navigation tasks editable route. Typically used when the
        editable rout has been updated and the user wants to update the navigation task without creating a new one.
        Requires that there are no contestants in the navigation task.
        :return: The new route, or None when the editable route gave none (it has no track) and the old one is kept.
        """
        from display.models import Route

        if self.contestant_set.all().count() > 0:
            raise ValidationError("Cannot refresh the route as long as they are contestants")
        if self.editable_route is None:
            raise ValidationError("There is no route to refresh")
        from display.services.photo_management import observation_photo_name_problems

        if problems := observation_photo_name_problems(self.editable_route):
            raise ValidationError(" ".join(problems))
        route = None
        if self.scorecard.calculator in (PRECISION, POKER):
            if not stored_task_type(self).has_backbone:
                # Mirrors EditableRoute.create_route's branch for task types without a backbone: these
                # subtypes have no authored route backbone, so there is no track for
                # create_precision_route to turn into Route.waypoints (it would just return
                # None). Rebuild the same empty-placeholder route it creates at task-creation
                # time, so "Reload route" still picks up edited non-backbone features (photos,
                # prohibited zones, etc.) instead of silently doing nothing.
                route = Route.objects.create(
                    name=self.editable_route.name,
                    waypoints=[],
                    takeoff_gates=[],
                    landing_gates=[],
                    use_procedure_turns=False,
                )
                self.editable_route.amend_route_with_additional_features(route)
            else:
                route = self.editable_route.create_precision_route(self.route.use_procedure_turns, self.scorecard)
        elif self.scorecard.calculator == ANR_CORRIDOR:
            route = self.editable_route.create_anr_route(
                self.route.rounded_corners, self.route.corridor_width, self.scorecard, self.task_subtype
            )
        elif self.scorecard.calculator in (AIRSPORTS, AIRSPORT_CHALLENGE):
            route = self.editable_route.create_airsports_route(self.route.rounded_corners, self.scorecard)
        elif self.scorecard.calculator == LANDING:
            route = self.editable_route.create_landing_route()
        if route:
            old_route = self.route
            self.route = route
            self.save()
            old_route.delete()
        return route

    def make_public(self):
        """
        Makes the navigation task public. If the contest is private or unvested, make it public as well.
        """
        self.is_public = True
        self.is_featured = True
        self.save()
        self.contest.make_public()

    def make_private(self):
        """
        Makes the navigation task private so that it is only viewable by viewers with view permissions on the contest.
        """
        self.is_public = False
        self.is_featured = False
        self.save()

    def create_results_service_test(self):
        """
        Creates a special Task and TaskTest  that is linked to the navigation task. Any scoring updates performed in
        the navigation tasks are automatically updated in the associated TaskTest.
        """
        from display.models import Task, TaskTest

        task, _ = Task.objects.get_or_create(
            contest=self.contest,
            name=f"Navigation task {self.name}",
            defaults={
                "summary_score_sorting_direction": self.scorecard.score_sorting_direction,
                "heading": self.name,
            },
        )
        TaskTest.objects.filter(task=task, name="Navigation").delete()
        test = TaskTest.objects.create(
            task=task,
            name="Navigation",
            heading="Navigation",
            sorting=self.scorecard.score_sorting_direction,
            index=0,
            navigation_task=self,
        )
        return test
