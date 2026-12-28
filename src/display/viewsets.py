import base64
import csv
import copy
import datetime
import hashlib
import json
import logging
import math
import uuid
from collections import OrderedDict
from typing import Optional
from urllib import parse

import dateutil.parser
import redis
import rest_framework.exceptions as drf_exceptions
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache, caches
from display.services.person_devices import ensure_pending_person_devices
from display.services.received_positions import last_received_position_time
from django.core.exceptions import ObjectDoesNotExist
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.base import ContentFile
from django.core.serializers.json import DjangoJSONEncoder
import pytz
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Prefetch, Q
from django.core.files.uploadhandler import FileUploadHandler, StopUpload
from django.http import Http404, HttpResponse, StreamingHttpResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import add_never_cache_headers, patch_response_headers
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view, inline_serializer
from guardian.models import UserObjectPermission
from guardian.shortcuts import get_objects_for_user, get_user_perms
from rest_framework import permissions, serializers, status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.pagination import CursorPagination
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet, ModelViewSet, ReadOnlyModelViewSet, ViewSet

from display.contestant_scheduling.schedule_contestants import SchedulePlanChanged, run_schedule
from display.services import tracking_window
from display.filters import ContestFilter, NavigationTaskFilter
from display.flight_order_and_maps.effective_route_rendering import get_effective_route_waypoints
from display.flight_order_and_maps.map_plotter import build_effective_route_distance
from display.flight_order_and_maps.map_constants import LANDSCAPE
from display.flight_order_and_maps.map_plotter_shared_utilities import (
    get_available_map_source_definitions_for_navigation_task,
    get_builtin_map_source_definitions,
    map_source_definition_to_payload,
    source_definition_from_user_uploaded_map,
)
from display.models import (
    Aeroplane,
    Club,
    ClubManagerMembership,
    Contest,
    ContestAnnouncement,
    Contestant,
    ContestSummary,
    ContestTeam,
    EditableRoute,
    EmailMapLink,
    HighlightedContest,
    MyUser,
    NavigationTask,
    NewsletterSubscriber,
    Person,
    Photo,
    PlayingCard,
    Route,
    Scorecard,
    ScoreLogEntry,
    Task,
    TaskSummary,
    TaskTest,
    Team,
    TeamTestScore,
    UserUploadedMap,
)
from display.models.contestant_utility_models import ContestantReceivedPosition
from display.permissions import (
    ContestantDestroyPermissions,
    ContestantNavigationTaskContestPermissions,
    ContestantPublicPermissions,
    ContestModificationPermissions,
    ContestPermissions,
    ContestPublicModificationPermissions,
    ContestPublicPermissions,
    ContestTeamContestPermissions,
    EditableRoutePermission,
    IsSuperUser,
    NavigationTaskContestPermissions,
    NavigationTaskChangeContestPermissions,
    NavigationTaskManagerPermissions,
    NavigationTaskParticipantPermissions,
    NavigationTaskPublicPermissions,
    NavigationTaskSelfManagementPermissions,
    OrganiserPermission,
    PhotoPermissions,
    RoutePermissions,
    TaskContestPermissions,
    TaskContestPublicPermissions,
    TaskTestContestPermissions,
    TaskTestContestPublicPermissions,
    TeamPermissions,
)
from display.serialisers import (
    AdminTeamRegistrationSerialiser,
    AeroplaneSerialiser,
    ApplyQuarantinePenaltySerialiser,
    AssignPlayingCardSerialiser,
    BatchUpdateContestantsSerialiser,
    FlightRulesCheckSerialiser,
    ClubManagerMembershipCreateSerializer,
    ClubManagerMembershipSerializer,
    ClubSerialiser,
    ContestantNestedTeamSerialiser,
    ContestantNestedTeamSerialiserWithContestantTrack,
    ContestantSerialiser,
    ContestantTickerSerialiser,
    ContestantTrackSerialiser,
    ContestantTrackWithTrackPointsSerialiser,
    ContestPermissionGrantCreateSerialiser,
    ContestResultsDetailsSerialiser,
    ContestSerialiser,
    ContestSummaryWithoutReferenceSerialiser,
    ContestTeamManagementSerialiser,
    ContestTeamNestedSerialiser,
    ContestTeamSerialiser,
    ContestTeamWithTeamSerialiser,
    EditableRouteLightSerialiser,
    EditableRouteSerialiser,
    ExternalNavigationTaskNestedTeamSerialiser,
    ExternalNavigationTaskTeamIdSerialiser,
    FlightOrderConfigurationSerialiser,
    FutureContestantNestedTeamSerialiser,
    OwnFlightSerialiser,
    OwnFutureFlightSerialiser,
    GateCumulativeScoreSerialiser,
    GenerateNavigationTaskMapSerialiser,
    SpeedMapsSerialiser,
    TestFlightsRequestSerialiser,
    GpxTrackSerialiser,
    HighlightedContestSerialiser,
    DuplicateNavigationTaskSerialiser,
    NavigationTaskDetailsUpdateSerialiser,
    NavigationTaskEditableRoutReferenceSerialiser,
    NavigationTaskNestedTeamRouteSerialiser,
    NavigationTaskNestedTeamRouteSerialiserNestedContest,
    NavigationTasksSummarySerialiser,
    NewsletterSubscriberSerialiser,
    OngoingNavigationSerialiser,
    PersonSerialiser,
    OwnPersonSerialiser,
    PhotoObservationRegistrationSerialiser,
    PhotoObservationCrewSerialiser,
    PhotoObservationSerialiser,
    PhotoPublicSerialiser,
    PhotoSerialiser,
    PlayingCardSerialiser,
    PositionSerialiser,
    QuickAddContestantSerialiser,
    RecalculateWithStartTimeSerialiser,
    RouteSerialiser,
    ScorecardNestedSerialiser,
    ScoreLogEntrySerialiser,
    SelfManagementSerialiser,
    SharingSerialiser,
    SignupSerialiser,
    TaskSerialiser,
    TaskSummaryWithoutReferenceSerialiser,
    TaskTestSerialiser,
    TeamNestedSerialiser,
    TeamTestScoreWithoutReferenceSerialiser,
    TodaysNavigationSerialiser,
    TrackAnnotationSerialiser,
)
from display.services.flight_order_status import flight_order_status
from display.services.gate_results import gate_results_for
from display.services.hidden_route_data import (
    ORGANISER_VIEW,
    TRACKER_DEVICE_ID_FOR_MANAGERS,
    contestant_hidden_names,
    organiser_view_requested,
    public_compiled_payload,
    public_observation_text,
    public_photo_observation,
    public_photo_observations,
    public_photos,
    visible_route_waypoints,
)
from display.services.map_access import can_view_task_map, map_path_for
from display.services.people_search import user_identities
from display.services.access_resolver import resolve_contest_access
from display.services.admin_flight_stats import BIN_GRANULARITIES, build_admin_flight_stats
from display.services.admin_system_stats import (
    ACTIVITY_BIN_GRANULARITIES,
    get_activity_over_time,
    get_country_stats,
    get_overview_stats,
    get_retention_stats,
    get_task_type_popularity,
)
from display.services.admin_upcoming_contestants import get_upcoming_contestants
from display.services.administrative_penalties import (
    ADMINISTRATIVE_PENALTY_CATEGORIES,
    AdministrativePenaltyService,
)
from display.services.capacity_enforcement import (
    _assert_can_reserve_task_slot,
    assert_can_register_team,
    assert_can_self_register_contestant,
    scheduling_capacity_preview,
)
from display.services.contest_visibility import visible_contests, visible_navigation_tasks_q
from display.viewsets_squadrons import ContestSquadronsMixin
from display.viewsets_team_file_import import ContestTeamsFileImportMixin
from display.services.series import assert_contest_can_be_private
from display.services.contest_permissions import (
    list_contest_permission_grants,
    remove_contest_permission_grant,
    set_contest_permission_level,
)
from display.services.contestant_task_compiler import ContestantTaskCompiler
from display.services.photo_observations import (
    NotCurrentlyTracked,
    ObservationRegistrationDisabled,
    PhotoObservationError,
    PositionNotAvailable,
    check_crew_may_modify,
    check_crew_may_register,
    get_registration_grace_period,
    registration_closes_at,
    judging_is_hidden,
    delete_photo_observation,
    finalize_if_flight_over,
    get_contestant_observation_photos,
    is_tracked_now,
    register_photo_observation,
)
from display.services.photo_management import (
    PictureNotReadable,
    get_navigation_task_photo_targets,
    get_observation_photo_names,
    get_public_photo_names,
    get_unknown_leg_photo_names,
    ordered_observation_photos,
    photos_visible_to,
    picture_without_metadata,
    revert_photo_to_satellite,
    sync_navigation_task_photo_targets,
)
from display.services.route_compatibility import (
    effective_subtype_key,
    evaluate_route_requirements,
    extract_route_primitives,
    get_blocking_reasons,
    get_route_warnings,
)
from display.services.scorecard_gate_applicability import get_applicable_gate_types, get_applicable_scalar_groups
from display.services.scoring_explanation import (
    explain_navigation_task,
    explain_task_type,
    parse_preview_overrides,
)
from display.services.task_compiler import TaskCompiler
from display.services.task_scoring import (
    measure_text,
    quality_track_fields,
    score_measures,
    scoring_parameters,
    scoring_parameters_for,
    task_scores_are_provisional,
)
from display.services.task_templates import (
    no_compatible_task_types_message,
    normalize_task_template_selection,
    TASK_TEMPLATE_GROUP_LABELS,
    task_template_choices,
)
from display.services.token_assignment import assign_token_to_contest, replace_token_for_contest
from display.tasks import (
    generate_editable_route_thumbnail,
    generate_map_async,
    generate_speed_maps_async,
    generate_task_images_async,
    prepared_pdf_cache_key,
    import_gpx_track,
    person_picture_background_cache_key,
    recalculate_contestant_keeping_stored_positions,
    recalculate_existing_positions,
    remove_person_picture_background_task,
)
from display.utilities.calculator_running_utilities import is_calculator_running, is_dispatch_pending
from display.utilities.calculator_termination_utilities import cancel_termination_request
from display.utilities.task_types import (
    DEFAULT_SCORECARD_SHORTCUT_NAMES,
    SCORING_QUALITY,
    TASK_TYPE_REGISTRY,
    find_task_type,
    scorecard_suits_task_subtype,
    stored_task_type,
)
from display.utilities.show_slug_choices import ShowChoicesMetadata
from display.utilities.tracking_definitions import TrackingService
from live_tracking_map import settings
from playback_tools.playback import has_uploaded_track, summarise_gpx_points, tracker_track, validate_gpx_file
from websocket_channels import WebsocketFacade, generate_contestant_data_block


# See ContestantViewSet.slice: how long after finished_by_time a slice is trusted to be complete even if the
# calculator never reported finished.
SLICE_IMMUTABLE_GRACE_AFTER_FINISH = datetime.timedelta(hours=24)

logger = logging.getLogger(__name__)


def get_navigation_task_in_contest(contest_pk, navigation_task_pk) -> NavigationTask:
    """
    The navigation task of a nested URL (contests/<contest_pk>/navigationtasks/<navigationtask_pk>/...), only if it
    belongs to that contest: 404 otherwise. The permission classes check the contest in the URL, so a task loaded by its
    own pk alone could belong to a contest the permission check never looked at.
    """
    return get_object_or_404(NavigationTask, pk=navigation_task_pk, contest_id=contest_pk)


class NavigationTaskInContestMixin:
    """
    For the viewsets nested under contests/<contest_pk>/navigationtasks/<navigationtask_pk>/: a write answers 404 when the
    task is not one of the contest's (after the permission checks, which look at the contest, so only somebody who may
    change the contest of the URL gets that far), and the contestants are kept to the task and the contest of the URL.
    A read is only narrowed: a list is then empty and a detail 404, as for a task the caller may not see, so a read
    does not tell whether a private task exists. The same viewsets are also reached without those URL parts (the
    top-level contestant/ route); nothing is narrowed there.
    """

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if request.method in permissions.SAFE_METHODS:
            return
        contest_pk = self.kwargs.get("contest_pk")
        navigation_task_pk = self.kwargs.get("navigationtask_pk")
        if contest_pk is not None and navigation_task_pk is not None:
            get_navigation_task_in_contest(contest_pk, navigation_task_pk)

    def url_navigation_task(self) -> Optional[NavigationTask]:
        """The task of the URL, or None when the URL has none (or it is not one of the contest's)."""
        navigation_task_pk = self.kwargs.get("navigationtask_pk")
        if navigation_task_pk is None:
            return None
        try:
            return get_navigation_task_in_contest(self.kwargs.get("contest_pk"), navigation_task_pk)
        except Http404:
            return None

    def scope_contestants_to_url(self, queryset):
        navigation_task_pk = self.kwargs.get("navigationtask_pk")
        contest_pk = self.kwargs.get("contest_pk")
        if navigation_task_pk:
            queryset = queryset.filter(navigation_task_id=navigation_task_pk)
        if contest_pk:
            queryset = queryset.filter(navigation_task__contest_id=contest_pk)
        return queryset


class AssignContestTokenSerializer(serializers.Serializer):
    token_grant_id = serializers.IntegerField()


def _normalize_contest_team_ids(values):
    if values in (None, "", []):
        return []

    iterable = values.split(",") if isinstance(values, str) else values
    normalized_ids = []
    for item in iterable:
        if item in (None, ""):
            continue
        try:
            normalized_ids.append(int(item))
        except (TypeError, ValueError):
            raise ValidationError("contest_teams must be a comma-separated list of integer ContestTeam IDs.")

    return list(OrderedDict.fromkeys(normalized_ids))


def _ensure_plausible_schedule_datetime(
    value: datetime.datetime, navigation_task: "NavigationTask", field_name: str
) -> None:
    """
    A native <input type="datetime-local"> widget can commit an incomplete year sub-field
    (e.g. typing "26" into the year and clicking away commits "0026", not "2026") with no
    client-side validation, and dateutil.parser.parse accepts the result without complaint.
    That produced a takeoff time in the year 26 in production (Sentry PYTHON-DJANGO-1F),
    which silently corrupted a contestant's schedule/compiled gate times and later crashed
    the navigation task detail API for every viewer. Reject anything implausibly far from
    the task's own scheduled window instead of persisting it.
    """
    if abs((value - navigation_task.start_time).days) > 366:
        raise ValidationError(
            f"{field_name} ({value.isoformat()}) is implausibly far from the navigation task's scheduled start time."
        )


def _whole_minutes_field(minimum: int, maximum: int, default: int, unit: str = "minutes"):
    """
    A whole number of minutes for the scheduler (its solver works in whole-minute slots, so 7.5 is refused rather than
    silently cut to 7). An empty value is an error, never 0.
    """
    return serializers.IntegerField(
        required=False,
        default=default,
        min_value=minimum,
        max_value=maximum,
        error_messages={
            "invalid": f"Enter a whole number of {unit}; the scheduler works in whole minutes.",
            "null": f"Enter a number of {unit}.",
            "min_value": f"Must be at least {minimum}.",
            "max_value": f"Must be at most {maximum}.",
        },
    )


class ScheduleContestantsSerializer(serializers.Serializer):
    """
    Every input of NavigationTaskViewSet.schedule_contestants, checked before any work or database write. Missing
    interval/switch values take the defaults the form shows; the times are required. An old client may still send
    ``optimise``; it is ignored.
    """

    contest_teams = serializers.JSONField(required=False, default=list)
    first_takeoff_time = serializers.CharField(error_messages={"required": "Enter the time to reschedule from."})
    next_takeoff_time = serializers.CharField(error_messages={"required": "Enter the take-off time of the first flight."})
    minutes_between_contestants_at_start = _whole_minutes_field(1, 240, 5)
    minutes_between_contestants_at_finish = _whole_minutes_field(1, 240, 2)
    minutes_for_aircraft_switch = _whole_minutes_field(0, 1440, 30)
    minutes_for_tracker_switch = _whole_minutes_field(0, 1440, 15)
    minutes_for_crew_switch = _whole_minutes_field(0, 1440, 15)
    tracker_lead_time_minutes = _whole_minutes_field(0, 1440, 15)
    include_self_booked = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Also reschedule (and, when its team is not ticked, delete) flights the pilots booked themselves. "
        "Without it they are kept and count as fixed flights. Navigation tasks only: a landing task ignores it.",
    )
    dry_run = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Navigation tasks: do not write anything, return what the run would delete, re-time and create, with its "
        "fingerprint. A landing task has no preview: a dry run writes nothing and returns no plan.",
    )
    fingerprint = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="Navigation tasks: the fingerprint of the plan a dry run returned. A run that deletes or re-times flights is "
        "refused (409) without it, and any run is refused when the plan it makes is not the one that was checked. A landing "
        "task ignores it and is run at once.",
    )

    def validate_contest_teams(self, value):
        return _normalize_contest_team_ids(value)

    def _parse_time(self, value: str, field_name: str) -> datetime.datetime:
        navigation_task = self.context["navigation_task"]
        try:
            parsed = dateutil.parser.parse(value)
        except (TypeError, ValueError, OverflowError, dateutil.parser.ParserError):
            raise ValidationError("Enter a valid date and time.")
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=navigation_task.contest.time_zone)
        _ensure_plausible_schedule_datetime(parsed, navigation_task, field_name)
        return parsed

    def validate_first_takeoff_time(self, value):
        return self._parse_time(value, "first_takeoff_time")

    def validate_next_takeoff_time(self, value):
        return self._parse_time(value, "next_takeoff_time")

    def validate(self, attrs):
        errors = {}
        if attrs["next_takeoff_time"] < attrs["first_takeoff_time"]:
            errors["next_takeoff_time"] = (
                "Take-off time must not be earlier than Reschedule From; flights before Reschedule From are not "
                "managed by the scheduler."
            )
        # Equal is fine: the solver keeps the larger of the two apart.
        if attrs["tracker_lead_time_minutes"] > attrs["minutes_for_tracker_switch"]:
            errors["tracker_lead_time_minutes"] = (
                f"Tracker lead time must be at most the tracker switch time ({attrs['minutes_for_tracker_switch']} "
                "minutes): the tracker is needed from the lead time before take-off."
            )
        if errors:
            raise ValidationError(errors)
        return attrs


class ScheduleCapacityPreviewQuerySerializer(serializers.Serializer):
    contest_teams = serializers.CharField(required=False, allow_blank=True, default="")
    first_takeoff_time = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    def validate_contest_teams(self, value):
        return _normalize_contest_team_ids(value)

    def validate_first_takeoff_time(self, value):
        if value in (None, ""):
            return None
        try:
            return dateutil.parser.parse(value)
        except (TypeError, ValueError, dateutil.parser.ParserError) as exc:
            raise ValidationError(str(exc))


def _contest_metadata(contestant, request) -> dict:
    data = OwnFlightSerialiser(contestant, context={"request": request}).data
    keys = ("contest_name", "task_type", "contest_logo", "contest_header_image", "contest_location", "contest_country", "contest_website")
    return {key: data[key] for key in keys}


class UserPersonViewSet(GenericViewSet):
    permission_classes = [permissions.IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        # The mobile app talks to this viewset at start-up and while tracking: note its version (admin statistics).
        from display.services.mobile_app_activity import record_app_activity

        try:
            record_app_activity(request)
        except Exception:
            logger.exception("Could not record the mobile app activity")  # never let statistics break the app
    serializer_classes = {
        "get_current_app_navigation_task": NavigationTasksSummarySerialiser,
        "get_current_sim_navigation_task": NavigationTasksSummarySerialiser,
        "my_contests": ContestTeamManagementSerialiser,
    }
    default_serialiser_class = OwnPersonSerialiser

    def get_serializer_class(self):
        return self.serializer_classes.get(self.action, self.default_serialiser_class)

    def get_object(self):
        instance = self.get_queryset()
        if instance is None:
            raise Http404
        return instance

    def get_queryset(self):
        try:
            return Person.objects.get_or_create(
                email=self.request.user.email,
                defaults={
                    "first_name": (
                        self.request.user.first_name
                        if self.request.user.first_name and len(self.request.user.first_name) > 0
                        else ""
                    ),
                    "last_name": (
                        self.request.user.last_name
                        if self.request.user.last_name and len(self.request.user.last_name) > 0
                        else ""
                    ),
                    "validated": False,
                },
            )[0]
        except Person.MultipleObjectsReturned:
            # email has no DB-level uniqueness constraint, so a prior race (concurrent
            # get_or_create calls both missing the row and both inserting) can leave two Person
            # rows sharing an email. Fall back to the oldest one deterministically instead of
            # 500ing on every request for this account; the duplicate still needs manual
            # cleanup/merging in the admin.
            logger.warning(
                "Multiple Person rows found for email %s; using the oldest. These need manual deduplication.",
                self.request.user.email,
            )
            return Person.objects.filter(email=self.request.user.email).order_by("pk").first()

    # def create(self, request, *args, **kwargs):
    #     if request.user.person is not None:
    #         raise ValidationError("The user already has a profile")
    #     return super().create(request, *args, **kwargs)
    #
    # def perform_create(self, serializer):
    #     person = serializer.save()
    #     self.request.user.person = person
    #     self.request.user.save()
    #     return person

    def perform_update(self, serializer):
        serializer.save()

    @action(detail=False, methods=["post"])
    def register_device(self, request, *args, **kwargs):
        """
        Registers (or refreshes) the phone's FCM push token for the signed-in person. A token belongs to one person at
        a time, so signing in with another account on the same phone moves it.
        Body: ``{"platform": "android"|"ios", "push_token": "...", "app_version": "100"}``.
        """
        from display.models.mobile_device import MOBILE_PLATFORMS, MobileDevice

        platform = request.data.get("platform")
        token = str(request.data.get("push_token", "")).strip()
        if platform not in {key for key, _ in MOBILE_PLATFORMS}:
            return Response({"detail": "platform must be 'android' or 'ios'."}, status=status.HTTP_400_BAD_REQUEST)
        if not token or len(token) > 512:
            return Response({"detail": "push_token is required (max 512 characters)."}, status=status.HTTP_400_BAD_REQUEST)
        person = self.get_object()
        for attempt in range(2):
            try:
                with transaction.atomic():
                    MobileDevice.objects.update_or_create(
                        token_hash=MobileDevice.hash_token(token),
                        defaults={
                            "push_token": token,
                            "person": person,
                            "platform": platform,
                            "app_version": str(request.data.get("app_version", ""))[:40],
                        },
                    )
                break
            except IntegrityError:
                # A concurrent registration of the same token won the race; the retry updates that row.
                if attempt:
                    raise
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["post"])
    def unregister_device(self, request, *args, **kwargs):
        """Forgets a push token (called on sign-out). Only removes tokens that belong to the signed-in person."""
        from display.models.mobile_device import MobileDevice

        person = self.get_object()
        token = str(request.data.get("push_token", "")).strip()
        MobileDevice.objects.filter(person=person, token_hash=MobileDevice.hash_token(token)).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["delete"])
    def delete_account(self, request, *args, **kwargs):
        """
        Permanently deletes the signed-in user's account (login, profile and Firebase account); the profile is
        anonymized instead of deleted when it is part of a team. The body must contain the account's email as
        confirmation. Required by the App Store / Google Play for apps with account creation.

        Organizers can delete too: their contests and all results are kept (they lose their management rights, and
        support is told about contests that nobody else manages). Only staff and superusers are refused (409).
        204: deleted. 400: the confirmation does not match. 409: refused, ``detail`` says why. 503: nothing was changed,
        try again later.
        """
        from display.services.account_deletion import (
            AccountDeletionBlocked,
            AccountDeletionFailed,
            blocked_reason,
            delete_account,
        )

        user = request.user
        reason = blocked_reason(user)
        if reason:
            return Response({"detail": reason}, status=status.HTTP_409_CONFLICT)
        confirmation = str(request.data.get("email", "")).strip().lower()
        if not user.email or confirmation != user.email.lower():
            return Response({"detail": "Confirm by sending your account email."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            delete_account(user.email)
        except AccountDeletionBlocked as e:
            return Response({"detail": str(e)}, status=status.HTTP_409_CONFLICT)
        except AccountDeletionFailed as e:
            # Nothing was changed (the whole deletion is rolled back): the pilot can simply try again
            return Response({"detail": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["get"])
    def my_contest_teams(self, request, *args, **kwargs):
        # for authorisation
        person = self.get_object()
        contest_teams = ContestTeam.objects.filter(
            Q(team__crew__member1=person) | Q(team__crew__member2=person),
        )
        return Response(ContestTeamSerialiser(contest_teams, many=True, context={"request": request}).data)

    @action(detail=False, methods=["get"])
    def my_future_flights(self, request, *args, **kwargs):
        """
        The person's own flights that are not over, whatever the visibility of the contest: being the crew is enough to
        know the flight exists. Slim by default (schedule and contest/task metadata, see OwnFlightSerialiser); the old
        full contestant payload, restricted to contests the user may view as before, is ``?detail=full``.
        """
        # for authorisation
        person = self.get_object()
        now = datetime.datetime.now(datetime.timezone.utc)
        contestants = Contestant.objects.filter(
            Q(team__crew__member1=person) | Q(team__crew__member2=person), finished_by_time__gt=now
        )
        if request.query_params.get("detail") == "full":
            contestants = (
                contestants.filter(navigation_task__contest__in=Contest.visible_contests_for_user(request.user))
                .order_by("takeoff_time")
                .distinct()
                .select_related("navigation_task__contest", "team__crew__member1")
                .prefetch_related(
                    Prefetch("emailmaplink_set", queryset=EmailMapLink.objects.only("id", "contestant_id", "created_at"))
                )
            )
            return Response(
                FutureContestantNestedTeamSerialiser(contestants, many=True, context={"request": request}).data
            )
        contestants = (
            contestants.order_by("takeoff_time")
            .distinct()
            .select_related(
                "navigation_task__contest", "team__crew__member1", "team__crew__member2", "contestanttaskconfiguration"
            )
            # The orders PDF itself (a binary column) is not needed for the list, only that one exists and which is newest.
            .prefetch_related(Prefetch("emailmaplink_set", queryset=EmailMapLink.objects.only("id", "contestant_id", "created_at")))
        )
        return Response(OwnFutureFlightSerialiser(contestants, many=True, context={"request": request}).data)

    @action(detail=False, methods=["get"])
    def my_previous_flights(self, request, *args, **kwargs):
        """
        The person's own flights that are over, whatever the visibility of the contest. Slim by default (see
        OwnFlightSerialiser: it says whether the user may open the results, with ``map_viewable``); the old payload with
        the team, track and route, restricted to contests the user may view as before, is ``?detail=full`` (and slow).
        """
        # for authorisation
        person = self.get_object()
        contestants = Contestant.objects.filter(
            Q(team__crew__member1=person) | Q(team__crew__member2=person),
            finished_by_time__lt=datetime.datetime.now(datetime.timezone.utc),
        )
        if request.query_params.get("detail") == "full":
            contestants = (
                contestants.filter(navigation_task__contest__in=Contest.visible_contests_for_user(request.user))
                .select_related("navigation_task__contest")
                .prefetch_related(
                    "team__aeroplane",
                    "team__club",
                    "team__crew__member1",
                    "team__crew__member2",
                    "team__contestsummary_set",
                    "contestanttrack",
                )
                .order_by("navigation_task__contest__start_time")
                .distinct()
            )
            return Response(
                ContestantNestedTeamSerialiserWithContestantTrack(
                    contestants, many=True, context={"request": request, "exclude_overlaps": True}
                ).data
            )
        contestants = (
            contestants.select_related(
                "navigation_task__contest", "team__crew__member1", "team__crew__member2", "contestanttaskconfiguration"
            )
            .prefetch_related(Prefetch("emailmaplink_set", queryset=EmailMapLink.objects.only("id", "contestant_id", "created_at")))
            .order_by("-takeoff_time")
            .distinct()
        )
        return Response(OwnFlightSerialiser(contestants, many=True, context={"request": request}).data)

    @action(detail=False, methods=["get"])
    def announcements(self, request, *args, **kwargs):
        """The organizers' announcements that concern this user and are still showing, newest first (mobile app)."""
        from display.services.announcements import announcements_for

        return Response(
            [
                {
                    "id": a.pk,
                    "contest_id": a.contest_id,
                    "contest_name": a.contest.name,
                    "task_name": a.navigation_task.name if a.navigation_task else None,
                    "message": a.message,
                    "created_at": a.created_at,
                }
                for a in announcements_for(self.get_object())
            ]
        )

    @action(detail=False, methods=["get"])
    def msfs_quickstart(self, request, *args, **kwargs):
        """
        The practice flight the MSFS client offers new pilots: the task, where to start in the simulator, the registration
        page and whether this pilot has registered. 404 when none is offered.
        """
        from display.services.simulator_quickstart import quickstart_for

        quickstart = quickstart_for(self.get_object(), user=request.user)
        if quickstart is None:
            raise Http404
        return Response(quickstart)

    @action(detail=False, methods=["post"])
    def msfs_quickstart_register(self, request, *args, **kwargs):
        """
        One-press registration for the practice flight, with the quickstart's aircraft, club and speed, no wind and an
        adaptive start. Answers like msfs_quickstart, now with registered_flight. 400 when nothing is offered or the pilot
        cannot register.
        """
        from display.services.simulator_quickstart import quickstart_for, register

        # The person first: a pilot who has never made a profile request has none yet (get_object makes it)
        person = self.get_object()
        register(request.user, person)
        return Response(quickstart_for(person, user=request.user), status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["get"])
    def client_notifications(self, request, *args, **kwargs):
        """
        The MSFS client's flight notifications (it has no push): the pilot's notifications of the last 24 hours, newest
        first, at most 20. ``?after=<id>`` returns only newer ones; the client remembers the newest id it has seen.
        """
        from display.models import ClientNotification

        try:
            after = int(request.query_params.get("after") or 0)
        except ValueError:
            raise drf_exceptions.ValidationError({"after": "Must be a notification id."})
        rows = ClientNotification.objects.filter(
            person=self.get_object(), id__gt=after, created_at__gte=timezone.now() - datetime.timedelta(hours=24)
        ).order_by("-id")[:20]
        return Response(
            [
                {
                    "id": row.pk,
                    "kind": row.kind,
                    "title": row.title,
                    "body": row.body,
                    "contestant_id": row.contestant_id,
                    "navigation_task_id": row.navigation_task_id,
                    "created_at": row.created_at,
                }
                for row in rows
            ]
        )

    @action(detail=False, methods=["patch"])
    def partial_update_profile(self, request, *args, **kwargs):
        kwargs["partial"] = True
        logger.info(f"Updating profile for {self.get_object()} with data {request.data}")
        return self.update_profile(request, *args, **kwargs)

    @action(detail=False, methods=["get"])
    def retrieve_profile(self, request, *args, **kwargs):
        instance = self.get_object()
        # The app learns its tracking id here; register its Traccar devices now if that could not be done earlier.
        ensure_pending_person_devices([instance])
        serializer = self.get_serializer(instance)
        return Response(serializer.data)

    @action(detail=False, methods=["get"])
    def get_current_sim_navigation_task(self, request, *args, **kwargs):
        person = self.get_object()
        ensure_pending_person_devices([person])
        contestants_data = Contestant.get_contestant_for_device_at_time(
            TrackingService.TRACCAR, person.simulator_tracking_id, datetime.datetime.now(datetime.timezone.utc)
        )
        return self._format_navigation_tasks_response(request, contestants_data, person.simulator_tracking_id)

    @action(detail=False, methods=["get"])
    def get_current_app_navigation_task(self, request, *args, **kwargs):
        person = self.get_object()
        ensure_pending_person_devices([person])
        contestants_data = Contestant.get_contestant_for_device_at_time(
            TrackingService.TRACCAR, person.app_tracking_id, datetime.datetime.now(datetime.timezone.utc)
        )
        return self._format_navigation_tasks_response(request, contestants_data, person.app_tracking_id)

    def _format_navigation_tasks_response(self, request, contestants_data, device_name=None):
        if not contestants_data:
            raise Http404
        last_received = last_received_position_time(device_name)

        tasks_map = {}
        task_score_context = {}  # per task: the scale and provisional state of the score (one query at most)
        map_viewable = {}  # per task: the permission check can hit the database
        for contestant, is_simulator in contestants_data:
            task = contestant.navigation_task
            if task.pk not in map_viewable:
                map_viewable[task.pk] = can_view_task_map(request.user, task)
            if task.pk not in tasks_map:
                tasks_map[task.pk] = {
                    "navigation_task": NavigationTasksSummarySerialiser(
                        task, context={"request": request, "exclude_route": True}
                    ).data,
                    "active_contestants": [],
                }
            tasks_map[task.pk]["active_contestants"].append(
                {
                    **ContestantSerialiser(contestant, context={"request": request}).data,
                    # Same definition as the organizer endpoint (views_api.get_running_calculators): the live calculator
                    # is started by the first received position, so "running" proves the pilot's positions are scored.
                    "calculator_running": is_calculator_running(contestant.pk) or is_dispatch_pending(contestant.pk),
                    # Whether the pilot may open the live map of this task (so the app can offer "View your flight" or
                    # explain that the results must be awaited) and the page that shows their own flight.
                    "map_viewable": map_viewable[task.pk],
                    "map_path": map_path_for(contestant),
                    # Contest and task METADATA for a pilot who may not view the (private) contest and so cannot look it up
                    # (never the route): the same fields as the flight lists.
                    **_contest_metadata(contestant, request),
                    # The crew may register photo observations from the app (then GET contestant/<id>/observation_photos/).
                    "observation_registration": task.allow_observation_registration,
                    # When the server last received a position from this device. Unlike last_position_time (the stored
                    # positions, which the task's calculation delay holds back) this is not delayed.
                    "last_received_time": last_received.isoformat() if last_received else None,
                    "calculation_delay_minutes": task.calculation_delay_minutes,
                    "score": (score := own_score_for(contestant, task, map_viewable[task.pk])),
                    **score_context_for(contestant, score, task_score_context),
                    "flight_order_path": flight_order_path_for(contestant),
                    "flight_order_status": flight_order_status(contestant, request.user),
                    "training_available": training_available_for(contestant),
                    "training_feedback": training_feedback_for(contestant),
                    # Whether the positions of this device are used for the flight (the task's simulator policy and the flight
                    # mode the pilot declared) and, if not, why: the app tells the pilot instead of silently showing nothing.
                    "positions_accepted": contestant.accepts_positions_from(is_simulator),
                    "positions_ignored_reason": contestant.positions_ignored_reason(is_simulator),
                }
            )

        return Response(list(tasks_map.values()))

    @action(detail=False, methods=["put", "patch"])
    def update_profile(self, request, *args, **kwargs):
        if self.request.method == "PATCH":
            partial = True
        else:
            partial = False
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        instance.refresh_from_db()
        request.user.first_name = instance.first_name
        request.user.last_name = instance.last_name
        request.user.save()

        if getattr(instance, "_prefetched_objects_cache", None):
            # If 'prefetch_related' has been applied to a queryset, we need to
            # forcibly invalidate the prefetch cache on the instance.
            instance._prefetched_objects_cache = {}

        return Response(serializer.data)


def own_score_for(contestant, task, may_view):
    """
    The contestant's score so far, for the pilot's own app: only where the organizer allows a running score in the app
    (``show_live_score_in_app``) and the results are visible. While the organizer holds
    scores back (calculation delay) it is shown only once the flight is over and the delay has passed.
    """
    if not may_view or not task.show_live_score_in_app:
        return None
    delay = datetime.timedelta(minutes=task.calculation_delay_minutes)
    if delay > datetime.timedelta(0) and datetime.datetime.now(datetime.timezone.utc) < contestant.finished_by_time + delay:
        return None
    track = getattr(contestant, "contestanttrack", None)
    return track.score if track is not None else None


def score_context_for(contestant, score, cache: dict) -> dict:
    """
    What the pilot's app needs to read ``score``: ``score_scale`` (what it is out of; null for a legacy task and where there
    is no score), ``scores_provisional`` (a better flight of another pilot can still lower it) and
    ``provisional_explanation`` (the short text of the scoring explanation, only while provisional). The same functions as the
    contest results' ``scoring`` block. ``cache`` is per request and task: a legacy task or a flight without a score costs no
    query, any other task one (the unfinished flights) and, while provisional, the explanation.
    """
    empty = {"score_scale": None, "scores_provisional": False, "provisional_explanation": None}
    if score is None:
        return empty
    task = contestant.navigation_task
    if task.pk not in cache:
        parameters = scoring_parameters(task)
        if not parameters.is_quality:
            cache[task.pk] = empty
        else:
            provisional = task_scores_are_provisional(task)
            cache[task.pk] = {
                "score_scale": parameters.score_scale,
                "scores_provisional": provisional,
                "provisional_explanation": explain_navigation_task(task)["provisional"]["short"] if provisional else None,
            }
    return cache[task.pk]


def flight_order_path_for(contestant):
    """The download page of the newest generated flight order (map and orders PDF), or None when none has been made."""
    uid = contestant.newest_flight_order_link_uid
    return f"/display/maplink/{uid}/" if uid else None


def training_available_for(contestant):
    """
    Whether the app may offer training mode for this flight: the organizer shows live feedback in the app
    (``show_live_score_in_app``, the same switch as the running score) and the scores are not held back by a calculation delay.
    """
    task = contestant.navigation_task
    return bool(task.show_live_score_in_app and task.calculation_delay_minutes <= 0)


def training_feedback_for(contestant):
    """
    Live gate timing for the app's training mode: the last gate with a time check that the calculator passed and how far
    from its required time (seconds, positive is late), and the next such gate the pilot is shown with its required time,
    which the app counts down to (never a secret gate, unknown leg or curve point). Gates without a time check give no
    feedback. Only where the organizer allows live feedback (the pilot set up their own flight), and never when the
    organizer holds scores back with a calculation delay.
    """
    if not training_available_for(contestant):
        return None
    track = getattr(contestant, "contestanttrack", None)
    if track is None or not (track.last_timed_gate or track.next_timed_gate):
        return None
    return {
        "last_gate": track.last_timed_gate or None,
        "last_gate_time_offset": track.last_timed_gate_time_offset if track.last_timed_gate else None,
        "next_gate": track.next_timed_gate or None,
        "next_gate_time": track.next_timed_gate_time.isoformat()
        if track.next_timed_gate and track.next_timed_gate_time
        else None,
    }


class EditableRouteViewSet(ModelViewSet):
    queryset = EditableRoute.objects.all()
    permission_classes = [EditableRoutePermission]
    serializer_class = EditableRouteSerialiser

    @staticmethod
    def _build_map_sources_for_user(user):
        sources = []
        for definition in get_builtin_map_source_definitions():
            sources.append(map_source_definition_to_payload(definition))

        uploaded_maps = (
            get_objects_for_user(
                user,
                "display.view_useruploadedmap",
                klass=UserUploadedMap,
                accept_global_perms=False,
                with_superuser=False,
            )
            .filter(processing_status=UserUploadedMap.PROCESSING_READY)
            .exclude(published_service_key="")
        )

        for uploaded_map in uploaded_maps:
            sources.append(
                map_source_definition_to_payload(
                    source_definition_from_user_uploaded_map(uploaded_map),
                    origin="user_upload",
                )
            )

        return sources

    def get_serializer_class(self):
        if self.action == "list":
            return EditableRouteLightSerialiser
        return super().get_serializer_class()

    def get_queryset(self):
        queryset = get_objects_for_user(
            self.request.user,
            "display.view_editableroute",
            klass=self.queryset,
            accept_global_perms=False,
        ).order_by("name")

        if self.action == "list":
            # Defer large JSON fields that are not needed for the list view
            return queryset.defer("route", "settings")
        return queryset

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if self.request.user.is_authenticated:
            # Optimize is_editor check
            # For superusers, we use with_superuser=False so they can still distinguish
            # between routes they are explicitly editors of and all other routes.
            editable_route_ids = set(
                get_objects_for_user(
                    self.request.user,
                    "display.change_editableroute",
                    klass=EditableRoute,
                    accept_global_perms=False,
                    with_superuser=False,
                ).values_list("id", flat=True)
            )
            context["editable_route_ids"] = editable_route_ids

            # Optimize editors list (Bulk fetch UserObjectPermission)
            # Only do this for list action to avoid unnecessary overhead in other actions
            if self.action == "list":
                try:
                    queryset = self.get_queryset()
                    route_ids = [obj.id for obj in queryset]
                    ct = ContentType.objects.get_for_model(EditableRoute)

                    user_perms = UserObjectPermission.objects.filter(
                        content_type=ct,
                        object_pk__in=[str(rid) for rid in route_ids],
                        permission__codename="change_editableroute",
                    ).select_related("user")

                    editors_map = {}
                    for up in user_perms:
                        rid = int(up.object_pk)
                        if rid not in editors_map:
                            editors_map[rid] = []
                        editors_map[rid].append(up.user)

                    context["editors_map"] = editors_map
                except Exception as e:
                    logger.error(f"Failed to bulk fetch editors: {e}")

        return context

    def perform_update(self, serializer):
        super().perform_update(serializer)
        editable_route = serializer.instance
        transaction.on_commit(lambda: generate_editable_route_thumbnail.delay(editable_route.pk))

    def perform_create(self, serializer):
        super().perform_create(serializer)
        editable_route = serializer.instance
        transaction.on_commit(lambda: generate_editable_route_thumbnail.delay(editable_route.pk))

    @action(detail=False, methods=["post"], url_path="task_compatibility")
    def task_compatibility(self, request, *args, **kwargs):
        """
        Dry-run compatibility check: given the current (possibly unsaved) route feature
        collection, report which task subtypes it satisfies the requirements of and, for the
        rest, why not. Used by the route editor to give live feedback on the intended-task-types
        picker without persisting anything - display.services.route_compatibility remains the
        single source of truth for the ruleset itself.
        """
        route_payload = request.data.get("route")
        if not isinstance(route_payload, dict):
            raise ValidationError({"route": "This field is required and must be a GeoJSON feature collection object."})
        unsaved_route = EditableRoute(route=route_payload)
        primitives = extract_route_primitives(unsaved_route)
        subtypes = []
        compatible_task_types = []
        for definition in TASK_TYPE_REGISTRY.values():
            missing_reasons = get_blocking_reasons(primitives, definition.key, unsaved_route)
            requirements = evaluate_route_requirements(primitives, definition, unsaved_route)
            if not missing_reasons:
                compatible_task_types.append(definition.key)
            subtypes.append(
                {
                    "key": definition.key,
                    "display_name": definition.display_name,
                    "group": "Legacy" if definition.is_legacy else "CIMA",
                    "coarse_family": definition.coarse_family,
                    "compatible": not missing_reasons,
                    "missing_reasons": missing_reasons,
                    # Every route requirement of the task type with what the route has, for the route editor guide.
                    "requirements": [requirement.as_dict() for requirement in requirements],
                    # What the route editor reads from the task type instead of testing for one.
                    "flags": definition.route_editor_flags,
                    # What the guide says about a hidden gate with a time check where hidden gates are not timed
                    "timed_hidden_gate_note": definition.timed_hidden_gate_note,
                }
            )
        # Not requirements: the route is still valid for these task types (see display.services.unknown_leg_bend)
        warnings = [warning.as_dict() for warning in get_route_warnings(unsaved_route)]
        return Response({"compatible_task_types": compatible_task_types, "subtypes": subtypes, "warnings": warnings})

    @action(detail=False, methods=["get"], url_path="task_templates")
    def task_templates(self, request, *args, **kwargs):
        """
        Grouped (Legacy/CIMA keys, with a `group_label` for display) task-template choices for the task-type picker, filtered by the
        requesting user's own CIMA visibility and, when ?editable_route=<id> is given, further
        hard-filtered to task subtypes that route's authored content actually satisfies (the same
        canonical ruleset task_compatibility above reports on, and the one create() re-checks
        server-side regardless of what this endpoint returns).
        """
        editable_route = None
        editable_route_id = request.query_params.get("editable_route")
        if editable_route_id:
            editable_route = get_object_or_404(EditableRoute.get_for_user(request.user), pk=editable_route_id)

        def _describe_template(value):
            task_type, task_subtype = normalize_task_template_selection(value)
            return {
                "value": value,
                "task_type": task_type,
                "task_subtype": task_subtype,
                # Precomputed so the frontend never needs to duplicate effective_subtype_key()'s
                # legacy-shim mapping just to client-side-filter the route picker by compatibility.
                "subtype_key": effective_subtype_key(task_type, task_subtype),
            }

        groups = [
            {
                "group": group,
                "group_label": TASK_TEMPLATE_GROUP_LABELS.get(group, group),
                "templates": [{"label": label, **_describe_template(value)} for value, label in choices],
            }
            for group, choices in task_template_choices(request.user, editable_route=editable_route)
        ]
        message = None
        if not groups and editable_route is not None:
            message = no_compatible_task_types_message(request.user, editable_route)
        return Response({"groups": groups, "no_compatible_task_types_message": message})

    @action(detail=False, methods=["get"], url_path="global-map-sources")
    def global_map_sources(self, request, *args, **kwargs):
        return Response(self._build_map_sources_for_user(request.user))

    @action(detail=True, methods=["get"])
    def map_sources(self, request, *args, **kwargs):
        self.get_object()
        return Response(self._build_map_sources_for_user(request.user))


TRACK_DATA_PAGE_SIZE_MINUTES = 30


class MyCursorPagination(CursorPagination):
    page_size = TRACK_DATA_PAGE_SIZE_MINUTES * 60
    ordering = ["time", "id"]

    def encode_cursor(self, cursor):
        """
        Given a Cursor instance, return an url with encoded cursor.
        """
        tokens = {}
        if cursor.offset != 0:
            tokens["o"] = str(cursor.offset)
        if cursor.reverse:
            tokens["r"] = "1"
        if cursor.position is not None:
            tokens["p"] = cursor.position

        querystring = parse.urlencode(tokens, doseq=True)
        return base64.b64encode(querystring.encode("ascii")).decode("ascii")

    def get_paginated_response(self, data):
        return Response(
            OrderedDict(
                [
                    ("next", self.get_next_link()),
                    ("previous", self.get_previous_link()),
                    ("results", data),
                ]
            )
        )


def get_contest_list_version():
    """
    Retrieve the current version of the contest list.
    If it doesn't exist, initialize it with a timestamp to prevent ETag collisions.

    If Redis itself is unavailable, fall back to a fresh timestamp on every call rather than
    raising and 500ing the request: this just means ETags won't match until Redis recovers (the
    CDN/browser will revalidate every time), which is a strictly better failure mode than an
    outage.
    """
    try:
        version = cache.get("contest_list_version")
        if version is None:
            # add, not set: a bump (display.signals.bump_contest_list_version) that created the key in the meantime
            # must not be overwritten with a possibly lower number.
            fresh = int(timezone.now().timestamp())
            cache.add("contest_list_version", fresh, timeout=None)
            version = cache.get("contest_list_version") or fresh
        return version
    except redis.exceptions.RedisError:
        logger.warning("Redis unavailable while fetching contest_list_version, falling back to a fresh version")
        return int(timezone.now().timestamp())


def _parse_points_from_request(request):
    """
    Coerce request.data["points"] to a float - every points field it ends up in
    (ContestSummary/TaskSummary/TeamTestScore) is a FloatField, not an int, so scores with a
    fractional part are legitimate. Raises a DRF ValidationError (-> 400) on anything that isn't
    a valid number, rather than letting it crash into an unhandled 500: the results table used to
    seed an ungraded cell's editable value with the literal string "-" (not an empty value with a
    placeholder), so merely clicking into and back out of it - no typing at all - sent "-" as the
    edit. Kept as a general guard (not just for that one case) since EditableCell.tsx's own fix
    for it is a UX improvement on the frontend, not a substitute for backend validation.
    """
    try:
        points = float(request.data["points"])
    except (TypeError, ValueError, KeyError):
        raise drf_exceptions.ValidationError({"points": "Points must be a number."})
    if not math.isfinite(points):
        # float() itself accepts "inf"/"-inf"/"nan" (case-insensitively) as valid input - reject
        # them explicitly, since a stored NaN/Infinity corrupts score sums/rankings and produces
        # invalid (non-JSON) literals when re-serialized to API consumers.
        raise drf_exceptions.ValidationError({"points": "Points must be a finite number."})
    return points


class ContestPagination(MyCursorPagination):
    page_size = 50
    ordering = ["-start_time", "-finish_time", "id"]
    max_page_size = 200


class DeleteWhileCalculatorsRunMixin:
    """DELETE says why (409) when the live calculators of what is deleted did not stop in time, instead of failing."""

    def destroy(self, request, *args, **kwargs):
        from display.utilities.calculator_termination_utilities import CalculatorsStillRunning

        try:
            return super().destroy(request, *args, **kwargs)
        except CalculatorsStillRunning as error:
            return Response({"detail": str(error)}, status=status.HTTP_409_CONFLICT)


TRACKING_SERVICE_UNREACHABLE_NOTICE = (
    "The tracking service is not reachable right now. The pilot was added; tracking is set up automatically when "
    "the service is back."
)


class ContestViewSet(DeleteWhileCalculatorsRunMixin, ContestSquadronsMixin, ContestTeamsFileImportMixin, ModelViewSet):
    """
    A contest is a high level wrapper for multiple tasks. It provides a lightweight view of a contest and is used by
    the front end to display the contest list.
    """

    queryset = Contest.objects.all()
    serializer_classes = {
        "teams": ContestTeamNestedSerialiser,
        "update_contest_summary": ContestSummaryWithoutReferenceSerialiser,
        "update_task_summary": TaskSummaryWithoutReferenceSerialiser,
        "update_test_result": TeamTestScoreWithoutReferenceSerialiser,
        "results_details": ContestResultsDetailsSerialiser,
        "ongoing_navigation": OngoingNavigationSerialiser,
        "signup": SignupSerialiser,
        "share": SharingSerialiser,
    }
    default_serialiser_class = ContestSerialiser
    lookup_url_kwarg = "pk"
    pagination_class = ContestPagination

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        version = get_contest_list_version()

        # ETag from the global version, the contest and who is asking. ContestSerialiser has fields that depend on the
        # viewer (is_editor, can_delete, registered, access_status, available_token_grants, ...): with one ETag for
        # everyone, a browser that fetched the contest signed out and then signed in got a 304 and kept the anonymous
        # body, and a CDN revalidating its public copy for a signed-in request could serve it the anonymous one. The
        # anonymous body is the same for every anonymous viewer, so it alone may be shared ("public"); a signed-in
        # body has its own ETag and stays private.
        viewer = f"u{request.user.id}" if request.user.is_authenticated else "anon"
        etag = f'"{version}-contest-{instance.pk}-{viewer}"'
        if request.META.get("HTTP_IF_NONE_MATCH") == etag:
            return Response(status=status.HTTP_304_NOT_MODIFIED)

        response = super().retrieve(request, *args, **kwargs)

        response["ETag"] = etag
        if instance.is_public and not request.user.is_authenticated:
            # Public anonymous data can be cached by CDN but MUST be revalidated via ETag.
            # stale-while-revalidate=86400: Serve stale data while fetching fresh in background
            response["Cache-Control"] = "public, no-cache, stale-while-revalidate=86400"
            if "Vary" in response:
                del response["Vary"]
        else:
            response["Cache-Control"] = "private, no-cache"
        return response

    permission_classes = [ContestPublicPermissions | (permissions.IsAuthenticated & ContestPermissions)]
    filter_backends = [DjangoFilterBackend]
    filterset_class = ContestFilter

    def list(self, request, *args, **kwargs):
        public_only = request.query_params.get("public_only", "false").lower() == "true"
        # ContestSerialiser output is per-user (available_token_grants, is_editor, registered,
        # access_status all vary by requester), so only an actually-anonymous public_only request
        # is safe to serve from the shared "global" cache entry / CDN-shareable response. An
        # authenticated request must always get its own cache key, ETag, and a private
        # Cache-Control, even with public_only=true - otherwise one user's personalized response
        # (including their own token inventory) gets cached and served to every other caller.
        is_anonymous_public_request = public_only and not request.user.is_authenticated
        user_id = (
            "global" if is_anonymous_public_request else (request.user.id if request.user.is_authenticated else "anon")
        )
        params = request.query_params.dict()
        sorted_params = json.dumps(params, sort_keys=True)
        params_hash = hashlib.md5(sorted_params.encode("utf-8")).hexdigest()

        version = get_contest_list_version()

        # 1. ETag check (Browser/CDN level validation)
        # The ETag represents a specific version of a specific query, for a specific user.
        etag = f'"{version}-{user_id}-{params_hash}"'
        if request.META.get("HTTP_IF_NONE_MATCH") == etag:
            return Response(status=status.HTTP_304_NOT_MODIFIED)

        # 2. Django-level cache check
        cache_key = f"contest_list_v{version}_u{user_id}_{params_hash}"
        cached_data = cache.get(cache_key)

        if cached_data:
            response = Response(cached_data)
        else:
            response = super().list(request, *args, **kwargs)
            if response.status_code == 200:
                cache.set(cache_key, response.data, timeout=60 * 60 * 24)

        # 3. Set Caching Headers
        response["ETag"] = etag
        if is_anonymous_public_request:
            # Public data can be cached by CDN and shared between anonymous users,
            # but MUST be revalidated via ETag to ensure the list is fresh.
            # stale-while-revalidate=86400: Serve stale data while fetching fresh in background
            response["Cache-Control"] = "public, no-cache, stale-while-revalidate=86400"
            if "Vary" in response:
                del response["Vary"]
        else:
            # Private/personalized data must NOT be cached by CDN or shared.
            response["Cache-Control"] = "private, no-cache"

        return response

    def get_serializer_class(self):
        return self.serializer_classes.get(self.action, self.default_serialiser_class)

    def get_queryset(self):
        user = self.request.user
        queryset = Contest.objects.all()

        # The actual filtering is now primarily handled by ContestFilter (in filters.py).
        # This method defines the 'base' visibility for the user: the public contests and those of the user's audiences.
        if not user.is_superuser:
            queryset = visible_contests(user)

        now = datetime.datetime.now(datetime.timezone.utc)
        queryset = queryset.annotate(
            navigation_task_count=Count("navigationtask", distinct=True),
            has_open_tasks_count=Count(
                "navigationtask",
                filter=Q(
                    navigationtask__allow_self_management=True,
                    navigationtask__start_time__lte=now,
                    navigationtask__finish_time__gte=now,
                ),
                distinct=True,
            ),
            has_flown_contestants_count=Count(
                "navigationtask__contestant",
                filter=Q(navigationtask__contestant__contestanttrack__calculator_started=True),
                distinct=True,
            ),
        )

        if self.action == "list":
            return queryset.order_by("-start_time")

        return queryset.prefetch_related(
            "navigationtask_set__route__prohibited_set",
            "contestteam_set__team__crew__member1",
        ).order_by("-start_time")

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="team_id",
                type=OpenApiTypes.INT,
                location=OpenApiParameter.PATH,
                description="Team primary key",
            )
        ]
    )
    @action(detail=True, methods=["get"], url_path=r"contest_team_for_team/(?P<team_id>\d+)")
    def contest_team_for_team(self, request, team_id, **kwargs):
        """Get the ContestTeam that matches the Team id"""
        return Response(
            ContestTeamSerialiser(instance=ContestTeam.objects.get(contest=self.get_object(), team=team_id)).data
        )

    @action(detail=True, methods=["get"])
    def get_current_time(self, request, *args, **kwargs):
        """
        Return the current time for the appropriate time zone. It does not seem to be used by the front end anywhere.
        """
        contest = self.get_object()
        return Response(datetime.datetime.now(datetime.timezone.utc).astimezone(contest.time_zone).strftime("%H:%M:%S"))

    @action(detail=True, methods=["put"])
    def share(self, request, *args, **kwargs):
        """
        Change the visibility of the navigation task to public or private
        """
        contest = self.get_object()
        serialiser = self.get_serializer(data=request.data)  # type: SharingSerialiser
        serialiser.is_valid(raise_exception=True)
        if serialiser.validated_data["visibility"] == serialiser.PUBLIC:
            contest.make_public()
        elif serialiser.validated_data["visibility"] == serialiser.PRIVATE:
            assert_contest_can_be_private(contest)
            contest.make_private()
        return Response(serialiser.data, status=status.HTTP_200_OK)

    @action(detail=False, methods=["get"])
    def ongoing_navigation(self, request, *args, **kwargs):
        # version = cache.get("contest_list_version", 1)
        # etag = f'"{version}-ongoing"'
        # if request.META.get("HTTP_IF_NONE_MATCH") == etag:
        #     return Response(status=status.HTTP_304_NOT_MODIFIED)

        # This DB-level filter is a cheap, deliberately loose narrowing pass (calculator
        # started, not finished, not yet past nominal finish time) - it does not account for
        # calculation_delay_minutes, since that requires adding a duration derived from a
        # FloatField to a datetime, which isn't portable SQL. The stricter "is this contestant's
        # delayed position data actually visible on the map yet" check
        # (Contestant.is_currently_visible_on_live_map) is applied in Python below, on this
        # already-small candidate set. Synchronize with OngoingNavigationSerialiser's own
        # get_active_contestants, which applies the same method.
        navigation_tasks = (
            NavigationTask.get_visible_navigation_tasks(self.request.user)
            .filter(
                contestant__contestanttrack__calculator_started=True,
                contestant__contestanttrack__calculator_finished=False,
                contestant__finished_by_time__gt=datetime.datetime.now(datetime.timezone.utc),
            )
            .distinct()
        )

        # Optimize N+1
        active_contestants_prefetch = Prefetch(
            "contestant_set",
            queryset=Contestant.objects.filter(
                finished_by_time__gt=datetime.datetime.now(datetime.timezone.utc),
                contestanttrack__calculator_started=True,
                contestanttrack__calculator_finished=False,
            ).select_related("team__crew__member1", "team__aeroplane", "contestanttrack", "navigation_task"),
            to_attr="prefetched_active_contestants",
        )

        navigation_tasks = navigation_tasks.prefetch_related("contest", active_contestants_prefetch)

        # A task whose contestants are all still within their calculation_delay_minutes window
        # has nothing visibly live yet - drop it entirely rather than showing a "live" task with
        # zero active contestants.
        visibly_live_tasks = []
        for task in navigation_tasks:
            task.prefetched_active_contestants = [
                contestant
                for contestant in task.prefetched_active_contestants
                if contestant.is_currently_visible_on_live_map()
            ]
            if task.prefetched_active_contestants:
                visibly_live_tasks.append(task)

        data = self.get_serializer_class()(visibly_live_tasks, many=True, context={"request": self.request}).data
        response = Response(data)
        if request.user.is_authenticated:
            # A signed-in user's list includes the private tasks of their audiences, and the CDN does not key on the
            # session: shared-caching it would show those tasks to everybody.
            response["Cache-Control"] = "private, no-cache"
        else:
            # This is a public-facing list of live tasks. No ETag available.
            # s-maxage=120: CDN shields origin by caching for 2 minutes.
            # max-age=0: Browser always checks CDN (no disk cache).
            response["Cache-Control"] = "public, max-age=0, s-maxage=120"
        return response

    @action(detail=False, methods=["get"])
    def open_registration_today(self, request, *args, **kwargs):
        """
        Tasks happening today that pilots can register a flight for themselves (self registration), with the contest's
        name and location so a pilot can find the place to register before flying. Public tasks for everybody, plus the
        private ones a signed-in user may register for (change permission).
        Query: ``timezone`` (IANA name; the calendar day to use, default UTC).
        """
        from display.services.open_registration import describe, open_registration_tasks_today

        now = datetime.datetime.now(datetime.timezone.utc)
        timezone_name = request.query_params.get("timezone")
        if timezone_name and timezone_name not in pytz.all_timezones_set:
            return Response({"detail": "Unknown timezone."}, status=status.HTTP_400_BAD_REQUEST)
        tasks = open_registration_tasks_today(timezone_name, now, request.user)
        # The MSFS client and the phone apps only list the tasks that accept their kind of flight
        from display.services.self_registration import implied_flight_mode
        from display.utilities.simulator_policy import FLIGHT_MODE_SIMULATOR, policy_allows

        mode = implied_flight_mode(request)
        if mode:
            tasks = [task for task in tasks if policy_allows(task.simulator_policy, mode == FLIGHT_MODE_SIMULATOR)]
        response = Response([describe(task, now) for task in tasks])
        # The list depends on who asks and on settings an organizer may have changed a moment ago, and the CDN does not
        # key on the session, so it must never be shared-cached.
        response["Cache-Control"] = "private, no-store"
        return response

    @action(detail=False, methods=["get"])
    def todays_navigation(self, request, *args, **kwargs):
        # version = cache.get("contest_list_version", 1)
        # etag = f'"{version}-todays-nav"'
        # if request.META.get("HTTP_IF_NONE_MATCH") == etag:
        #     return Response(status=status.HTTP_304_NOT_MODIFIED)

        timezone_name = request.query_params.get("timezone")

        # Public navigation tasks with at least one valid contestant scheduled today
        navigation_tasks = (
            NavigationTask.objects.filter(
                is_public=True, contest__is_public=True, contestant__in=Contestant.objects.valid_today(timezone_name)
            )
            .distinct()
            .select_related("contest")
        )

        # Prefetch valid today's contestants to avoid N+1
        todays_contestants_prefetch = Prefetch(
            "contestant_set",
            queryset=Contestant.objects.valid_today(timezone_name).select_related(
                "team__crew__member1", "team__aeroplane", "contestanttrack"
            ),
            to_attr="prefetched_todays_contestants",
        )

        navigation_tasks = navigation_tasks.prefetch_related(todays_contestants_prefetch)

        data = TodaysNavigationSerialiser(
            navigation_tasks, many=True, context={"request": self.request, "timezone": timezone_name}
        ).data
        response = Response(data)
        # Public list scheduled for today. No ETag available.
        # s-maxage=120: CDN shields origin by caching for 2 minutes.
        # max-age=0: Browser always checks CDN (no disk cache).
        response["Cache-Control"] = "public, max-age=0, s-maxage=120"
        return response

    @action(
        detail=True,
        methods=["post"],
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def assign_token(self, request, *args, **kwargs):
        contest = self.get_object()
        serializer = AssignContestTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            assignment = assign_token_to_contest(contest, request.user, serializer.validated_data["token_grant_id"])
        except ValidationError as exc:
            raise drf_exceptions.ValidationError(exc.messages)
        return Response(
            {
                "contest": contest.id,
                "token_grant": assignment.token_grant_id,
                "token_type": assignment.token_type_id,
            },
            status=status.HTTP_200_OK,
        )

    @action(
        detail=True,
        methods=["post"],
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def replace_token(self, request, *args, **kwargs):
        contest = self.get_object()
        serializer = AssignContestTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            assignment = replace_token_for_contest(contest, request.user, serializer.validated_data["token_grant_id"])
        except ValidationError as exc:
            raise drf_exceptions.ValidationError(exc.messages)
        return Response(
            {
                "contest": contest.id,
                "token_grant": assignment.token_grant_id,
                "token_type": assignment.token_type_id,
            },
            status=status.HTTP_200_OK,
        )

    @action(
        detail=True,
        methods=["get", "post"],
        url_path="permissions",
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def permission_grants(self, request, *args, **kwargs):
        contest = self.get_object()
        if request.method == "GET":
            return Response(list_contest_permission_grants(contest))
        serialiser = ContestPermissionGrantCreateSerialiser(data=request.data)
        serialiser.is_valid(raise_exception=True)
        target_user = serialiser.context["target_user"]
        set_contest_permission_level(contest, target_user, serialiser.validated_data["level"], request.user)
        return Response(
            {
                "user_id": target_user.pk,
                **user_identities([target_user])[target_user.pk],
                "level": serialiser.validated_data["level"],
            },
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=True,
        methods=["put", "delete"],
        url_path=r"permissions/(?P<user_pk>\d+)",
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def permission_detail(self, request, user_pk=None, *args, **kwargs):
        contest = self.get_object()
        target_user = get_object_or_404(MyUser, pk=user_pk)
        if request.method == "DELETE":
            remove_contest_permission_grant(contest, target_user, request.user)
            return Response(status=status.HTTP_204_NO_CONTENT)
        serialiser = ContestPermissionGrantCreateSerialiser(data={**request.data, "identifier": str(user_pk)})
        serialiser.is_valid(raise_exception=True)
        set_contest_permission_level(contest, target_user, serialiser.validated_data["level"], request.user)
        return Response(
            {
                "user_id": target_user.pk,
                **user_identities([target_user])[target_user.pk],
                "level": serialiser.validated_data["level"],
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["get"])
    def my_permissions(self, request, *args, **kwargs):
        """
        What the requesting user may do with the contest. Kept out of the shared (CDN-cached) responses such as
        results_details, which are the same for everyone.
        """
        contest = self.get_object()
        response = Response({"change_contest": request.user.has_perm("display.change_contest", contest)})
        # Depends on who asks, and the CDN does not key on the session
        response["Cache-Control"] = "private, no-store"
        return response

    @action(detail=True, methods=["get"])
    def results_details(self, request, *args, **kwargs):
        """
        Retrieve the full list of contest summaries, tasks summaries, and individual test results for the contest
        """
        contest = self.get_object()

        # The same for every viewer, so the CDN can share it: what the viewer may do is in my_permissions
        serialiser = ContestResultsDetailsSerialiser(contest)
        response = Response(serialiser.data)

        if contest.is_public:
            # Results change whenever scoring updates.
            # s-maxage=60: CDN shields origin by caching for 1 minute.
            # max-age=0: Browser always checks CDN (no disk cache).
            response["Cache-Control"] = "public, max-age=0, s-maxage=60, stale-while-revalidate=600"
        else:
            response["Cache-Control"] = "private, no-cache"
        return response

    @action(detail=True, methods=["get"])
    def results_csv(self, request, *args, **kwargs):
        """
        Download contest results as CSV
        """
        contest = self.get_object()

        tasks = contest.task_set.all().order_by("index")
        tests_by_task = {}
        for task in tasks:
            tests_by_task[task.id] = list(task.tasktest_set.all().order_by("index"))

        summaries = contest.contestsummary_set.select_related(
            "team", "team__crew__member1", "team__crew__member2"
        ).order_by("points")

        if contest.overall_sorting_direction == Contest.DESCENDING:
            summaries = summaries.order_by("-points")
        else:
            summaries = summaries.order_by("points")

        headers = ["Rank", "Crew", "Total Score"]

        for task in tasks:
            headers.append(f"Task: {task.heading}")
            for test in tests_by_task[task.id]:
                headers.append(f"Test: {test.heading}")

        response = HttpResponse(
            content_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{contest.name}_results.csv"'},
        )
        if contest.is_public:
            # Results change whenever scoring updates.
            # s-maxage=60: CDN shields origin by caching for 1 minute.
            # max-age=0: Browser always checks CDN (no disk cache).
            response["Cache-Control"] = "public, max-age=0, s-maxage=60, stale-while-revalidate=600"
        else:
            response["Cache-Control"] = "private, no-cache"

        writer = csv.writer(response)
        writer.writerow(headers)

        task_summaries = TaskSummary.objects.filter(task__contest=contest)
        test_scores = TeamTestScore.objects.filter(task_test__task__contest=contest)

        task_points = {(s.team_id, s.task_id): s.points for s in task_summaries}
        test_points = {(s.team_id, s.task_test_id): s.points for s in test_scores}

        rank = 1
        for summary in summaries:
            team = summary.team
            parts = []
            if team and team.crew:
                m1 = team.crew.member1
                m2 = team.crew.member2
                if m1:
                    parts.append(f"{m1.first_name} {m1.last_name}")
                if m2:
                    parts.append(f"{m2.first_name} {m2.last_name}")
            crew_name = " / ".join(parts) if parts else "N/A"

            row = [rank, crew_name, summary.points]

            for task in tasks:
                t_points = task_points.get((team.id, task.id), "-")
                row.append(t_points)

                for test in tests_by_task[task.id]:
                    tt_points = test_points.get((team.id, test.id), "-")
                    row.append(tt_points)

            writer.writerow(row)
            rank += 1

        return response

    @action(["GET"], detail=True)
    def teams(self, request, pk=None, **kwargs):
        """
        Get the list of teams in the contest
        """
        contest = self.get_object()
        contest_teams = ContestTeam.objects.filter(contest=contest)
        response = Response(ContestTeamNestedSerialiser(contest_teams, many=True, context={"request": request}).data)

        if contest.is_public and not request.user.is_authenticated:
            # Team lists can change during signup/withdrawal.
            # s-maxage=60: CDN shields origin by caching for 1 minute.
            # max-age=0: intended to always force the BROWSER to revalidate (no disk cache) - but
            # stale-while-revalidate is honored by modern browsers' own HTTP cache, not just
            # shared/CDN caches, so pairing it with max-age=0 does NOT actually prevent a disk-
            # cache hit: the browser is explicitly permitted to serve the stale cached body
            # immediately and revalidate in the background. That's fine for an anonymous
            # spectator, but it broke read-your-writes for an authenticated organizer polling
            # this same URL right after editing a team (TeamRegistrationFlow's onSaved) - they'd
            # get served their own pre-edit response back from disk cache. Gating this on
            # anonymity (same check retrieve() already uses for the same is_public
            # personalization concern) keeps the CDN-friendly caching for public spectators only;
            # every authenticated request now always gets a real network round-trip.
            response["Cache-Control"] = "public, max-age=0, s-maxage=60, stale-while-revalidate=600"
        else:
            response["Cache-Control"] = "private, no-cache"
        return response

    @action(
        detail=True,
        methods=["post"],
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def announce(self, request, *args, **kwargs):
        """
        Send a message to the pilots of the contest (or of one task: ``navigation_task``) as a push notification and as a
        notice in the mobile app.
        """
        from display.services.announcements import send_announcement

        contest = self.get_object()
        message = str(request.data.get("message", "")).strip()
        if not message or len(message) > 500:
            return Response({"message": "Write a message of 1 to 500 characters."}, status=status.HTTP_400_BAD_REQUEST)
        task = None
        task_id = request.data.get("navigation_task")
        if task_id not in (None, ""):
            task = NavigationTask.objects.filter(pk=task_id, contest=contest).first()
            if task is None:
                return Response({"navigation_task": "Not a task of this contest."}, status=status.HTTP_400_BAD_REQUEST)
        announcement = ContestAnnouncement.objects.create(
            contest=contest, navigation_task=task, message=message, created_by=request.user
        )
        reached = send_announcement(announcement)
        return Response(
            {"id": announcement.pk, "people_reached": reached, "created_at": announcement.created_at},
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=True,
        methods=["put"],
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def update_contest_summary(self, request, *args, **kwargs):
        """
        Update the total score for the contest for a team.
        """
        # I think this is required for the permissions to work
        contest = self.get_object()
        points = _parse_points_from_request(request)
        summary, created = ContestSummary.objects.get_or_create(
            team_id=request.data["team"],
            contest=contest,
            defaults={"points": points},
        )
        if not created:
            summary.points = points
            summary.save()

        return Response(status=status.HTTP_200_OK)

    @action(
        detail=True,
        methods=["put"],
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def update_task_summary(self, request, *args, **kwargs):
        """
        Update the total score for a task for a team.
        """
        # I think this is required for the permissions to work
        contest = self.get_object()
        # Task has no direct FK back to the authorised contest to pin like
        # update_contest_summary does for ContestSummary - scope the lookup
        # itself instead, so a task id from another contest 404s rather than
        # letting an organiser overwrite another contest's published results.
        task = get_object_or_404(Task, pk=request.data["task"], contest=contest)
        points = _parse_points_from_request(request)
        summary, created = TaskSummary.objects.get_or_create(
            team_id=request.data["team"],
            task=task,
            defaults={"points": points},
        )
        if not created:
            summary.points = points
            summary.save()
        return Response(status=status.HTTP_200_OK)

    @action(
        detail=True,
        methods=["put"],
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def update_test_result(self, request, *args, **kwargs):
        """
        Update the school for an individual test for a team.
        """
        # I think this is required for the permissions to work
        contest = self.get_object()
        # Same cross-contest scoping as update_task_summary above - TaskTest
        # only reaches the authorised contest via task__contest.
        task_test = get_object_or_404(TaskTest, pk=int(request.data["task_test"]), task__contest=contest)
        points = _parse_points_from_request(request)
        results, created = TeamTestScore.objects.get_or_create(
            team_id=int(request.data["team"]),
            task_test=task_test,
            defaults={"points": points},
        )
        if not created:
            results.points = points
            results.save()
        return Response(status=status.HTTP_200_OK)

    @action(
        detail=True,
        methods=["post"],
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def team_results_delete(self, request, *args, **kwargs):
        contest = self.get_object()
        team_id = request.data["team_id"]
        ContestTeam.objects.filter(contest=contest, team__pk=team_id).delete()
        ContestSummary.objects.filter(contest=contest, team__pk=team_id).delete()
        # TaskSummary/TeamTestScore used to survive this call (they're keyed on team, not
        # ContestTeam/Contestant, per the results service's intentional decoupling - see
        # scoring_table_models.py's module docstring), leaving orphaned rows that didn't
        # display anywhere by themselves but meant a re-added team could inherit a stale
        # prior score, and required manual DB cleanup to fully remove a team's history.
        TaskSummary.objects.filter(task__contest=contest, team__pk=team_id).delete()
        TeamTestScore.objects.filter(task_test__task__contest=contest, team__pk=team_id).delete()
        ws = WebsocketFacade()
        ws.transmit_contest_results(contest)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(
        detail=True,
        methods=["POST", "PUT"],
        permission_classes=[permissions.IsAuthenticated & ContestPublicModificationPermissions],
    )
    def signup(self, request, *args, **kwargs):
        contest = self.get_object()
        if request.method == "POST":
            contest = None
        serialiser = self.get_serializer(instance=contest, data=request.data)
        serialiser.is_valid(raise_exception=True)
        contest_team = serialiser.save()
        return Response(ContestTeamSerialiser(contest_team).data, status=status.HTTP_201_CREATED)

    @action(
        detail=True,
        methods=["DELETE"],
        permission_classes=[permissions.IsAuthenticated & ContestPublicModificationPermissions],
    )
    def withdraw(self, request, *args, **kwargs):
        contest = self.get_object()
        teams = ContestTeam.objects.filter(
            Q(team__crew__member1__email=self.request.user.email)
            | Q(team__crew__member2__email=self.request.user.email),
            contest=contest,
        )
        contestants = Contestant.objects.filter(
            navigation_task__contest=contest,
            team__in=[item.team for item in teams],
            finished_by_time__gt=datetime.datetime.now(datetime.timezone.utc),
        )
        if contestants.exists():
            raise drf_exceptions.ValidationError(
                "You are currently participating in at least one navigation task. Cancel all flights before you can withdraw from the contest"
            )
        teams.delete()
        return Response({}, status=status.HTTP_204_NO_CONTENT)

    @action(
        detail=True,
        methods=["POST"],
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def register_team(self, request, *args, **kwargs):
        """
        Admin team registration/edit - replaces RegisterTeamWizard. Pass "contest_team" in the
        payload to edit an existing registration (replaces that team rather than creating a new
        ContestTeam); omit it to register a new team.

        A plain JSON body is the common case. When the SPA form has an optional pilot/copilot/
        aeroplane/club picture to attach, it instead sends multipart/form-data: the non-file
        fields as a single JSON-encoded "payload" field, plus the files under fixed keys
        (pilot_picture/copilot_picture/aeroplane_picture/club_logo) - DRF's multipart parser has
        no way to nest bracket-style keys into the pilot/aeroplane/club sub-dicts on its own, so
        this stitches the files back into the right nested dict before validation.
        """
        contest = self.get_object()
        if "payload" in request.data:
            try:
                payload = json.loads(request.data["payload"])
            except (TypeError, json.JSONDecodeError):
                raise drf_exceptions.ValidationError({"payload": "Must be a JSON object"})
            if not isinstance(payload, dict):
                raise drf_exceptions.ValidationError({"payload": "Must be a JSON object"})
            for nested_key, file_key, image_field in (
                ("pilot", "pilot_picture", "picture"),
                ("copilot", "copilot_picture", "picture"),
                ("aeroplane", "aeroplane_picture", "picture"),
                ("club", "club_logo", "logo"),
            ):
                if file_key in request.FILES:
                    payload.setdefault(nested_key, {})[image_field] = request.FILES[file_key]
        else:
            payload = request.data
        serialiser = AdminTeamRegistrationSerialiser(data=payload, context={"contest": contest})
        serialiser.is_valid(raise_exception=True)
        contest_team = serialiser.save()
        data = dict(ContestTeamSerialiser(contest_team, context={"request": request}).data)
        crew = contest_team.team.crew
        if any(person is not None and not person.traccar_devices_registered for person in (crew.member1, crew.member2)):
            # Additive and non-blocking: the team was registered, only the tracking set-up is pending.
            data["tracking_notice"] = TRACKING_SERVICE_UNREACHABLE_NOTICE
        return Response(data, status=status.HTTP_200_OK)

    @action(
        detail=True,
        methods=["POST"],
        url_path=r"remove-person-picture-background/(?P<person_pk>\d+)",
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def remove_person_picture_background(self, request, person_pk=None, *args, **kwargs):
        """
        Strips the background from a person's profile picture with our own model in the Celery
        worker (display.services.picture_background) - ported from the classic
        clear_profile_image_background view (deleted as seemingly-orphaned in the
        RegisterTeamWizard->SPA migration, before this admin team registration flow grew its own
        picture upload and needed it back). Gated by change_contest on *this* contest, same as
        the classic view, since Person has no contest of its own to check permissions against -
        being able to manage a contest is what lets you clean up any pilot's photo for use in
        that contest's flight documents.

        Answers at once with 202 and ``status_check_url``; poll that (see
        remove_person_picture_background_status) for the result.
        """
        self.get_object()  # Enforces ContestModificationPermissions on this contest.
        person = get_object_or_404(Person, pk=person_pk)
        if not person.picture:
            raise drf_exceptions.ValidationError("This person has no profile picture to process")
        job_id = uuid.uuid4().hex
        remove_person_picture_background_task.delay(person.pk, job_id)
        status_url = reverse(
            "contests-remove-person-picture-background-status",
            kwargs={"pk": self.kwargs["pk"], "person_pk": person.pk},
        )
        return Response(
            {"job_id": job_id, "status_check_url": f"{status_url}?job={job_id}"},
            status=status.HTTP_202_ACCEPTED,
        )

    @action(
        detail=True,
        methods=["GET"],
        url_path=r"remove-person-picture-background/(?P<person_pk>\d+)/status",
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def remove_person_picture_background_status(self, request, person_pk=None, *args, **kwargs):
        """
        Where the ``?job=`` that remove_person_picture_background started stands: ``pending``, or
        ``complete`` with the ``picture`` url, or ``error`` with a ``message`` for the user (the
        same contract as prepared_pdf_status).
        """
        self.get_object()  # Enforces ContestModificationPermissions on this contest.
        job_id = request.query_params.get("job", "")
        if not job_id or len(job_id) > 64:
            raise drf_exceptions.ValidationError({"job": "The job from the request that started the work is required."})
        result = caches["durable"].get(person_picture_background_cache_key(int(person_pk), job_id)) or {"status": "pending"}
        if result.get("status") == "complete":
            result = {**result, "picture": request.build_absolute_uri(result["picture"])}
        elif result.get("status") == "error":
            result = {**result, "message": f"The background could not be removed: {result.get('message', '')}"}
        return Response(result)

    @action(
        detail=True,
        methods=["POST"],
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def import_teams(self, request, *args, **kwargs):
        """
        Copy every ContestTeam registered in `source_contest` (or only `team_ids`, if given) into
        this contest. Port of the legacy import_contest_team_from_contest view (views.py), but
        unlike that view every imported team goes through commit_team_registration - the same
        capacity/duplicate/cross-team invariants and contest row lock display.register_team
        enforces - and the whole import is one transaction, so a capacity rejection leaves none of
        it committed rather than a partial import.

        Teams that are already registered here are skipped, and so are teams with a pilot who is
        already in another team of this contest (a pilot can be in only one team per contest);
        both are reported by name in the response rather than failing the import:
        {"imported": [...], "already_registered": [team names], "not_imported": [{"team", "reason"}]}.
        """
        from display.services.team_registration import _assert_no_conflicting_registration, commit_team_registration

        target_contest = self.get_object()
        source_contest_id = request.data.get("source_contest")
        if not source_contest_id:
            raise drf_exceptions.ValidationError("'source_contest' is required")
        source_contest = get_object_or_404(visible_contests(request.user), pk=source_contest_id)

        contest_teams = ContestTeam.objects.filter(contest=source_contest).select_related(
            "team__crew__member1", "team__crew__member2", "team__aeroplane", "team__club"
        )
        team_ids = request.data.get("team_ids")
        if team_ids is not None:
            contest_teams = contest_teams.filter(team_id__in=team_ids)

        imported = []
        already_registered = []
        not_imported = []
        try:
            with transaction.atomic():
                for contest_team in contest_teams:
                    team = contest_team.team
                    if ContestTeam.objects.filter(contest=target_contest, team=team).exists():
                        already_registered.append(str(team))
                        continue
                    try:
                        _assert_no_conflicting_registration(
                            target_contest,
                            team,
                            pilot=team.crew.member1,
                            copilot=team.crew.member2,
                        )
                    except DjangoValidationError as exc:
                        not_imported.append({"team": str(team), "reason": " ".join(exc.messages)})
                        continue
                    imported.append(
                        commit_team_registration(
                            target_contest,
                            pilot=team.crew.member1,
                            copilot=team.crew.member2,
                            aeroplane=team.aeroplane,
                            club=team.club,
                            tracking_data={
                                "air_speed": contest_team.air_speed,
                                "tracking_service": contest_team.tracking_service,
                                "tracking_device": contest_team.tracking_device,
                                "tracker_device_id": contest_team.tracker_device_id,
                            },
                        )
                    )
        except DjangoValidationError as exc:
            raise drf_exceptions.ValidationError(exc.messages if hasattr(exc, "messages") else str(exc))
        return Response(
            {
                "imported": ContestTeamNestedSerialiser(imported, many=True, context={"request": request}).data,
                "already_registered": already_registered,
                "not_imported": not_imported,
            },
            status=status.HTTP_201_CREATED,
        )

    def get_serializer_context(self):
        context = super().get_serializer_context()
        try:
            context.update({"contest": self.get_object(), "request": self.request})
        except AssertionError:
            # This is when we are creating a new contest
            pass
        if self.request:
            context["exclude_tasks"] = self.request.query_params.get("exclude_tasks", "false").lower() == "true"
            context["exclude_teams"] = self.request.query_params.get("exclude_teams", "false").lower() == "true"
            if self.request.user.is_authenticated:
                context["user_person"] = Person.objects.filter(email=self.request.user.email).first()
                context["editable_contest_ids"] = set(
                    get_objects_for_user(
                        self.request.user,
                        "display.change_contest",
                        klass=Contest,
                        accept_global_perms=False,
                        with_superuser=False,
                    ).values_list("id", flat=True)
                )
                # The "manage & delete" level, which removing a registered team needs (ContestTeamContestPermissions)
                context["deletable_contest_ids"] = set(
                    get_objects_for_user(
                        self.request.user,
                        "display.delete_contest",
                        klass=Contest,
                        accept_global_perms=False,
                        with_superuser=False,
                    ).values_list("id", flat=True)
                )

                context["registered_contest_ids"] = set(
                    ContestTeam.objects.filter(
                        Q(team__crew__member1__email=self.request.user.email)
                        | Q(team__crew__member2__email=self.request.user.email)
                    ).values_list("contest_id", flat=True)
                )
        return context


class TeamViewSet(ModelViewSet):
    queryset = Team.objects.all()
    serializer_class = TeamNestedSerialiser
    permission_classes = [permissions.IsAuthenticated & TeamPermissions]

    http_method_names = ["post", "put", "get"]

    def get_queryset(self):
        # TeamPermissions.has_permission allows any authenticated user for safe methods, and
        # (unlike PhotoViewSet/ContestViewSet) there was previously no queryset scoping at all -
        # TeamNestedSerialiser -> CrewSerialiser -> PersonSerialiserExcludingTracking includes
        # every pilot's name, email and phone number, so this dumped that PII for every team in
        # the system to any logged-in user. Scope to teams the requester can legitimately see:
        # their own team(s), teams registered in a contest they can view, or teams in a public
        # featured contest.
        queryset = super().get_queryset()
        user = self.request.user
        if user.is_superuser:
            return queryset
        return queryset.filter(
            Q(contestteam__contest__in=visible_contests(user))
            | Q(crew__member1__email=user.email)
            | Q(crew__member2__email=user.email)
        ).distinct()


class ContestTeamViewSet(ModelViewSet):
    queryset = ContestTeam.objects.all()
    serializer_class = ContestTeamSerialiser
    permission_classes = [permissions.IsAuthenticated & ContestTeamContestPermissions]

    def _nested_list(self) -> bool:
        """GET list with ?nested=true: every team in full, in one request (the scheduling page)."""
        return self.action == "list" and self.request.query_params.get("nested", "").lower() in ("1", "true")

    def get_serializer_class(self):
        return ContestTeamWithTeamSerialiser if self._nested_list() else super().get_serializer_class()

    def get_serializer_context(self):
        context = super().get_serializer_context()
        try:
            context.update({"contest": get_object_or_404(Contest, pk=self.kwargs.get("contest_pk"))})
        except Http404:
            # This has to be handled where we retrieve the context
            pass
        if self.action == "list" and self.request.user.is_authenticated:
            # is_user_pilot compares with the user's person: look it up once, not for every team
            context["user_person"] = Person.objects.filter(email=self.request.user.email).first()
        return context

    def _assert_contest_of_url(self, serializer):
        # contest is a writable field of ContestTeamSerialiser: a registration may only be created in, or moved to, the
        # contest of the URL (whose permissions were checked), never another one named in the body.
        contest = serializer.validated_data.get("contest")
        if contest is not None and contest.pk != int(self.kwargs["contest_pk"]):
            raise drf_exceptions.ValidationError({"contest": "The registration must belong to the contest of the URL."})

    def perform_create(self, serializer):
        self._assert_contest_of_url(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self._assert_contest_of_url(serializer)
        serializer.save()

    def get_queryset(self):
        contest_id = self.kwargs.get("contest_pk")
        contests = get_objects_for_user(
            self.request.user,
            "display.view_contest",
            klass=Contest,
            accept_global_perms=False,
        )
        try:
            contest = contests.get(pk=contest_id)
        except Contest.DoesNotExist:
            raise Http404("Contest does not exist")
        queryset = ContestTeam.objects.filter(contest=contest)
        if self._nested_list():
            queryset = queryset.select_related(
                "team__crew__member1", "team__crew__member2", "team__aeroplane", "team__club"
            )
        return queryset


class GetScorecardsViewSet(ReadOnlyModelViewSet):
    queryset = Scorecard.get_originals()
    serializer_class = ScorecardNestedSerialiser
    # The built-in scorecards (display/default_scorecards) are the published scoring rules, readable without signing in
    # as before the API denied by default. explanation needs a user (its own permission_classes).
    permission_classes = [permissions.AllowAny]

    @action(detail=False, methods=["get"], url_path="choices")
    def choices(self, request, *args, **kwargs):
        """
        Lightweight scorecard picker for the task-details step of navigation-task creation -
        {shortcut_name, name, task_type} only, not the full gate-score configuration payload.
        Optional ?task_type=<family> filters to scorecards that support it (Scorecard.task_type
        is a plain Python list, not a queryable JSON field, so this is filtered in Python - the
        same check the Django wizards make in get_context_data()). With it, optional
        ?task_subtype=<subtype> narrows a CIMA subtype to its own scorecard, and without one only
        the scorecards no subtype claims are offered (scorecard_suits_task_subtype).
        """
        task_type = request.query_params.get("task_type")
        task_subtype = request.query_params.get("task_subtype")
        scorecards = Scorecard.get_originals()
        if task_type:
            scorecards = [
                scorecard
                for scorecard in scorecards
                if task_type in scorecard.task_type
                and scorecard_suits_task_subtype(scorecard.shortcut_name, task_subtype)
            ]
            # The family's default scorecard first: the picker preselects the first entry.
            default_shortcut_name = DEFAULT_SCORECARD_SHORTCUT_NAMES.get(task_type)
            scorecards.sort(key=lambda scorecard: scorecard.shortcut_name != default_shortcut_name)
        return Response(
            [
                {"shortcut_name": scorecard.shortcut_name, "name": scorecard.name, "task_type": scorecard.task_type}
                for scorecard in scorecards
            ]
        )

    @action(detail=False, methods=["get"], url_path="explanation", permission_classes=[permissions.IsAuthenticated])
    def explanation(self, request, *args, **kwargs):
        """
        How a task of a type is scored with a scorecard, in plain language, before any task exists (the task creation
        flow). ?task_subtype=<task type key> is required; ?scorecard=<shortcut_name> defaults to the scorecard the task
        type is created from. The scoring values of the scorecard editor (?qmax_policy=...) preview unsaved choices.
        """
        task_subtype = request.query_params.get("task_subtype")
        definition = find_task_type(task_subtype)
        if definition is None:
            raise ValidationError({"task_subtype": "Choose a task type."})
        shortcut_name = request.query_params.get("scorecard") or definition.scorecard_shortcut_name
        if not shortcut_name:
            shortcut_name = DEFAULT_SCORECARD_SHORTCUT_NAMES.get(definition.coarse_family)
        scorecard = get_object_or_404(Scorecard.get_originals(), shortcut_name=shortcut_name) if shortcut_name else None
        if scorecard is None:
            raise ValidationError({"scorecard": "Choose a scorecard."})
        try:
            overrides = parse_preview_overrides(request.query_params)
        except ValueError as exc:
            raise ValidationError(str(exc))
        return Response(explain_task_type(definition.key, scorecard, overrides))


class AdminFlightStatsViewSet(ViewSet):
    """
    Platform-wide (cross-contest) operational view for site admins - not a contest resource, so
    it's a plain ViewSet rather than ModelViewSet/GenericViewSet.
    """

    permission_classes = [IsSuperUser]
    # Shorter than the other admin-stats caches: the awaiting_start/flying/finished split is
    # meant to reflect near-real-time status, not just historical counts.
    CACHE_TIMEOUT_SECONDS = 60

    def list(self, request):
        try:
            days = int(request.query_params.get("days", 30))
        except ValueError:
            raise ValidationError({"days": "Must be an integer."})
        if days <= 0 or days > 3660:
            raise ValidationError({"days": "Must be between 1 and 3660."})

        bin_granularity = request.query_params.get("bin", "day")
        if bin_granularity not in BIN_GRANULARITIES:
            raise ValidationError({"bin": f"Must be one of {sorted(BIN_GRANULARITIES)}."})

        end = timezone.now()
        start = end - datetime.timedelta(days=days)
        payload = cache.get_or_set(
            f"admin_flight_stats_v1_{days}_{bin_granularity}",
            lambda: build_admin_flight_stats(start, end, bin_granularity),
            timeout=self.CACHE_TIMEOUT_SECONDS,
        )
        return Response(payload)


class AdminMobileAppsViewSet(ViewSet):
    """Site-admin view of the mobile apps that have talked to the server recently, with their versions."""

    permission_classes = [IsSuperUser]

    def list(self, request):
        from display.services.mobile_app_activity import connected_apps

        try:
            minutes = int(request.query_params.get("minutes", 15))
        except ValueError:
            raise ValidationError({"minutes": "Must be an integer."})
        if minutes <= 0 or minutes > 60 * 24 * 30:
            raise ValidationError({"minutes": "Must be between 1 and 43200 (30 days)."})
        return Response(connected_apps(minutes))


class AdminUserFlightsViewSet(ViewSet):
    """Site-admin view of every flight one person has flown, as pilot or co-pilot (``?person=`` a Person id)."""

    permission_classes = [IsSuperUser]

    def list(self, request):
        from display.services.admin_user_flights import user_flights

        try:
            person_id = int(request.query_params.get("person", ""))
        except ValueError:
            raise ValidationError({"person": "Must be a person id."})
        return Response(user_flights(get_object_or_404(Person, pk=person_id)))


class AdminUpcomingContestantsViewSet(ViewSet):
    """
    Forward-looking companion to AdminFlightStatsViewSet - "what's coming up" rather than "what
    already happened," for the same site-admin capacity-planning purpose.
    """

    permission_classes = [IsSuperUser]

    def list(self, request):
        try:
            days = int(request.query_params.get("days", 14))
        except ValueError:
            raise ValidationError({"days": "Must be an integer."})
        if days <= 0 or days > 180:
            raise ValidationError({"days": "Must be between 1 and 180."})
        return Response(get_upcoming_contestants(days))


class AdminSystemStatsViewSet(ViewSet):
    """
    Utilization/adoption statistics that don't need a time-range control: headline overview
    numbers, country breakdown, task-type popularity, and team/pilot retention. See
    AdminActivityTrendsViewSet for the time-series companion.

    Cached: get_overview_stats() alone includes an 11M+ row approximate count plus several
    full-table aggregates, and none of this changes fast enough for an admin dashboard to need
    per-request freshness - repeatedly loading/switching tabs on this page shouldn't cost a fresh
    scan every time.
    """

    permission_classes = [IsSuperUser]
    CACHE_TIMEOUT_SECONDS = 600

    def list(self, request):
        payload = cache.get_or_set(
            "admin_system_stats_v1",
            lambda: {
                "overview": get_overview_stats(),
                "country": get_country_stats(),
                "task_type_popularity": get_task_type_popularity(),
                "retention": get_retention_stats(),
            },
            timeout=self.CACHE_TIMEOUT_SECONDS,
        )
        return Response(payload)


class AdminActivityTrendsViewSet(ViewSet):
    """Contests/tasks over time (by start_time) - the growth-trend companion to AdminSystemStatsViewSet."""

    permission_classes = [IsSuperUser]
    CACHE_TIMEOUT_SECONDS = 300

    def list(self, request):
        try:
            days = int(request.query_params.get("days", 90))
        except ValueError:
            raise ValidationError({"days": "Must be an integer."})
        if days <= 0 or days > 3660:
            raise ValidationError({"days": "Must be between 1 and 3660."})

        bin_granularity = request.query_params.get("bin", "month")
        if bin_granularity not in ACTIVITY_BIN_GRANULARITIES:
            raise ValidationError({"bin": f"Must be one of {sorted(ACTIVITY_BIN_GRANULARITIES)}."})

        end = timezone.now()
        start = end - datetime.timedelta(days=days)
        payload = cache.get_or_set(
            f"admin_activity_trends_v1_{days}_{bin_granularity}",
            lambda: get_activity_over_time(start, end, bin_granularity),
            timeout=self.CACHE_TIMEOUT_SECONDS,
        )
        return Response(payload)


class NavigationTaskViewSet(DeleteWhileCalculatorsRunMixin, ModelViewSet):
    """
    Main navigation task view set. Used by the front end to load the tracking map.
    """

    queryset = NavigationTask.objects.all()
    serializer_classes = {
        "share": SharingSerialiser,
        "contestant_self_registration": SelfManagementSerialiser,
        "scorecard": ScorecardNestedSerialiser,
        "create": NavigationTaskEditableRoutReferenceSerialiser,
        "batch_update_contestants": BatchUpdateContestantsSerialiser,
        "check_flight_rules": FlightRulesCheckSerialiser,
        "quick_add_contestant": QuickAddContestantSerialiser,
        "update_details": NavigationTaskDetailsUpdateSerialiser,
        "flight_order_configuration": FlightOrderConfigurationSerialiser,
        "update_flight_order_configuration": FlightOrderConfigurationSerialiser,
        "generate_map": GenerateNavigationTaskMapSerialiser,
        "generate_speed_maps": SpeedMapsSerialiser,
        "test_flights": TestFlightsRequestSerialiser,
    }
    default_serialiser_class = NavigationTaskNestedTeamRouteSerialiser
    lookup_url_kwarg = "pk"

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        if instance.task_subtype:
            TaskCompiler(instance).compile(force=False)
        response = super().retrieve(request, *args, **kwargs)

        # if instance.is_public and instance.contest.is_public:
        #     response["Cache-Control"] = "public, max-age=0, s-maxage=31536000, stale-while-revalidate=86400"
        #     if "Vary" in response:
        #         del response["Vary"]
        # else:
        #     response["Cache-Control"] = "private, no-cache"
        return response

    permission_classes = [
        NavigationTaskPublicPermissions | (permissions.IsAuthenticated & NavigationTaskContestPermissions)
    ]
    filter_backends = [DjangoFilterBackend]
    filterset_class = NavigationTaskFilter

    http_method_names = ["get", "post", "delete", "put"]

    def get_serializer_class(self):
        return self.serializer_classes.get(self.action, self.default_serialiser_class)

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["selected_contestants"] = [
            item for item in self.request.GET.get("contestantIds", "").split(",") if len(item) > 0
        ]
        try:
            context.update({"contest": get_object_or_404(Contest, pk=self.kwargs.get("contest_pk"))})
        except Http404:
            # This has to be handled where we retrieve the context
            pass
        # Hidden gates and tracker device ids only in the organiser's own view (display.services.hidden_route_data)
        context[ORGANISER_VIEW] = organiser_view_requested(self.request, context.get("contest"))
        return context

    def get_queryset(self):
        contest_id = self.kwargs.get("contest_pk")
        queryset = NavigationTask.objects.filter(visible_navigation_tasks_q(self.request.user)).filter(contest_id=contest_id)
        if self.action == "retrieve":
            # The detail lists every flight with its team and track: load them together instead of one query each
            queryset = NavigationTaskNestedTeamRouteSerialiser.setup_eager_loading(queryset)
        return queryset

    def update(self, request, *args, **kwargs):
        raise drf_exceptions.PermissionDenied(
            "It is not possible to modify existing navigation tasks except to publish or hide them"
        )

    def _build_scorecard_response_data(self, navigation_task: "NavigationTask", serialiser) -> dict:
        """
        Scorecard Phase 3: the React scorecard editor needs three things alongside the plain
        nested scorecard that ScorecardNestedSerialiser already produces - which of the
        scorecard's configured gate types are actually relevant to this specific task, which of
        the 8 scalar-field UI groups are backed by a calculator that actually runs for it (most
        task types only use a handful of the 16 defined gate types and a handful of the scalar
        field groups - see services/scorecard_gate_applicability.py), and the task's original/
        standard scorecard to diff against and to build "reset this field/gate" payloads from.
        All three are task-scoped, not scorecard-scoped (a Scorecard fetched standalone via
        /scorecards/<id>/ has no navigation task to be applicable *to*), so they're merged in
        here at the view layer rather than added to the serializer itself.
        """
        data = dict(serialiser.data)
        data["applicable_gate_types"] = sorted(get_applicable_gate_types(navigation_task))
        data["applicable_scalar_groups"] = sorted(get_applicable_scalar_groups(navigation_task))
        data["original_scorecard"] = (
            ScorecardNestedSerialiser(navigation_task.original_scorecard).data
            if navigation_task.original_scorecard_id
            else None
        )
        # Whether the task type can use the quality scoring model at all (the scoring_model/qmax_policy/task_value
        # fields apply only then), and what the task scores with now (a blank stored value is the task type's default)
        parameters = scoring_parameters_for(navigation_task.scorecard, stored_task_type(navigation_task))
        data["can_use_quality_scoring"] = stored_task_type(navigation_task).scoring_model == SCORING_QUALITY
        data["default_scoring_model"] = stored_task_type(navigation_task).scoring_model
        data["effective_scoring_model"] = parameters.model
        data["effective_qmax_policy"] = parameters.qmax_policy
        data["effective_task_value"] = parameters.task_value
        return data

    @action(detail=True, methods=["get"], url_path="scoring_explanation")
    def scoring_explanation(self, request, *args, **kwargs):
        """
        How the task is scored, in plain language (the same text as the scoring_explanation field of the task).
        The scoring values of the scorecard editor (?qmax_policy=...) preview choices that are not saved yet.
        """
        navigation_task = self.get_object()  # This is where the object permissions are checked
        try:
            overrides = parse_preview_overrides(request.query_params)
        except ValueError as exc:
            raise ValidationError(str(exc))
        return Response(explain_navigation_task(navigation_task, overrides))

    @action(
        detail=True,
        methods=["get", "put"],
        permission_classes=[permissions.IsAuthenticated & NavigationTaskManagerPermissions],
    )
    def scorecard(self, request, *args, **kwargs):
        navigation_task = self.get_object()  # type: NavigationTask
        if request.method == "PUT":
            serialiser = self.get_serializer(instance=navigation_task.scorecard, data=request.data)
            serialiser.is_valid(raise_exception=True)
            serialiser.save()
        else:
            serialiser = self.get_serializer(instance=navigation_task.scorecard)
        return Response(self._build_scorecard_response_data(navigation_task, serialiser), status=status.HTTP_200_OK)

    @action(
        detail=True,
        methods=["post"],
        permission_classes=[permissions.IsAuthenticated & NavigationTaskContestPermissions],
    )
    def reset_scorecard(self, request, *args, **kwargs):
        """
        Scorecard Phase 3: API equivalent of the legacy "Reset to standard" button
        (navigation_task_restore_original_scorecard_view, views.py) - discards the task's
        scorecard copy and replaces it with a fresh copy of original_scorecard.
        """
        navigation_task = self.get_object()  # type: NavigationTask
        navigation_task.assign_scorecard_from_original(force=True)
        serialiser = ScorecardNestedSerialiser(navigation_task.scorecard)
        return Response(self._build_scorecard_response_data(navigation_task, serialiser), status=status.HTTP_200_OK)

    @action(
        detail=True,
        methods=["get"],
        permission_classes=[
            NavigationTaskPublicPermissions | (permissions.IsAuthenticated & NavigationTaskContestPermissions)
        ],
    )
    def photos(self, request, pk=None, contest_pk=None):
        navigation_task = self.get_object()
        photos = sync_navigation_task_photo_targets(navigation_task)
        # The organisers' own list (every photo, with its position) only in their view, ?organiser_view=true; everybody
        # else, organisers in the ordinary view, gets the public photos (display.services.hidden_route_data)
        is_organiser = organiser_view_requested(request, navigation_task.contest)
        if not is_organiser:
            # No unknown-leg photos, and no observation photos unless the task uses observation registration
            public_names = get_public_photo_names(navigation_task)
            photos = [photo for photo in photos if photo.name in public_names]
        elif request.query_params.get("contestant"):
            # The unknown-leg photos show where the unknown legs are: only the organisers' own list has them (the
            # crews see them in the flight order), not a contestant's view, even an organiser's
            hidden = get_unknown_leg_photo_names(navigation_task)
            photos = [photo for photo in photos if photo.name not in hidden]
        if request.query_params.get("kind") == "observation":
            # Only the observation photos, not those of the route's waypoints (what the live map shows)
            names = get_observation_photo_names(navigation_task)
            photos = [photo for photo in photos if photo.name in names]
        contestant_id = request.query_params.get("contestant")
        contestant = None
        if contestant_id:
            try:
                contestant = navigation_task.contestant_set.get(pk=contestant_id)
            except Contestant.DoesNotExist:
                raise ValidationError({"contestant": "Contestant not found for this navigation task."})
            if stored_task_type(navigation_task).observation_photos_award_points:
                # A crew's photos on a 2.A4/2.A5 task are the observation photos, not the route's waypoint photos
                names = get_observation_photo_names(navigation_task)
                photos = [photo for photo in photos if photo.name in names]
        if (
            contestant
            and hasattr(contestant, "contestanttaskconfiguration")
            and contestant.contestanttaskconfiguration.is_valid
        ):
            payload = contestant.contestanttaskconfiguration.compiled_effective_route_payload or {}
            observation_photos = payload.get("observation_photos", [])
            observation_names = {item.get("name") for item in observation_photos if item.get("name")}
            if observation_names:
                filtered = [photo for photo in photos if photo.name in observation_names]
                if filtered:
                    photos = filtered
                else:
                    data = [
                        {
                            "id": None,
                            "name": item.get("name"),
                            "file": None,
                            "compiled_coordinates": item.get("coordinates"),
                            "latitude": item.get("coordinates", [None, None])[1],
                            "longitude": item.get("coordinates", [None, None])[0],
                            "evidence_category": "observation",
                            "target_kind": "observation",
                        }
                        for item in observation_photos
                    ]
                    if not is_organiser:
                        # Only the public ones (without observation registration they are the answer key), and while
                        # the task hides secrets not where they are
                        public_names = get_public_photo_names(navigation_task)
                        data = public_photos(
                            [item for item in data if item["name"] in public_names], navigation_task, observation_names
                        )
                    return self._photos_response(data, is_organiser)
        if is_organiser and contestant is None:
            # What each photo is (a route waypoint, an unknown-leg waypoint, ...), for the photo management page
            kinds = {
                target["name"]: target["target_kind"] for target in get_navigation_task_photo_targets(navigation_task)
            }
            data = PhotoSerialiser(photos, many=True).data
            for item in data:
                item["target_kind"] = kinds.get(item["name"])
            return self._photos_response(data, is_organiser)
        data = PhotoPublicSerialiser(photos, many=True, context={"contestant": contestant}).data
        if not is_organiser:
            # The pictures and names of the observation photos, but while the task hides secrets not where they are
            data = public_photos(data, navigation_task)
        return self._photos_response(data, is_organiser)

    @staticmethod
    def _photos_response(data, is_organiser: bool) -> Response:
        response = Response(data)
        if is_organiser:
            # The organiser's own view is never shared through the CDN
            response["Cache-Control"] = "private, no-cache"
        return response

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="contest_teams",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                description="Comma-separated ContestTeam IDs to preview against this task. Duplicate IDs are deduplicated in order.",
            ),
            OpenApiParameter(
                name="first_takeoff_time",
                type=OpenApiTypes.DATETIME,
                location=OpenApiParameter.QUERY,
                description="Optional ISO-8601 takeoff time used to filter overlapping existing contestants.",
            ),
        ],
        responses={
            200: inline_serializer(
                name="ScheduleCapacityPreviewResponse",
                fields={
                    "contestant_limit": serializers.IntegerField(allow_null=True),
                    "reserved_before_count": serializers.IntegerField(),
                    "reserved_after_count": serializers.IntegerField(),
                    "additional_selected_count": serializers.IntegerField(),
                    "remaining_before_count": serializers.IntegerField(allow_null=True),
                    "remaining_after_count": serializers.IntegerField(allow_null=True),
                    "would_exceed": serializers.BooleanField(),
                },
            ),
            400: inline_serializer(
                name="ScheduleCapacityPreviewError",
                fields={"detail": serializers.CharField()},
            ),
        },
        description="Return projected pilot-capacity usage for a proposed schedule before contestants are created.",
    )
    @action(
        detail=True,
        methods=["get"],
        url_path="schedule_capacity_preview",
        permission_classes=[permissions.IsAuthenticated & NavigationTaskManagerPermissions],
    )
    def schedule_capacity_preview(self, request, pk=None, **kwargs):
        """Return projected pilot-capacity usage for a proposed schedule."""
        navigation_task = self.get_object()
        query_serializer = ScheduleCapacityPreviewQuerySerializer(data=request.query_params)
        query_serializer.is_valid(raise_exception=True)
        contest_teams_pks = query_serializer.validated_data["contest_teams"]
        first_takeoff_time = query_serializer.validated_data.get("first_takeoff_time")
        if first_takeoff_time is not None and first_takeoff_time.tzinfo is None:
            first_takeoff_time = first_takeoff_time.replace(tzinfo=navigation_task.contest.time_zone)
        if first_takeoff_time is not None:
            _ensure_plausible_schedule_datetime(first_takeoff_time, navigation_task, "first_takeoff_time")
        try:
            preview = scheduling_capacity_preview(
                navigation_task,
                contest_teams_pks,
                first_takeoff_time=first_takeoff_time,
            )
        except DjangoValidationError as exc:
            detail = exc.message
            return Response({"detail": detail}, status=status.HTTP_400_BAD_REQUEST)
        return Response(preview, status=status.HTTP_200_OK)

    @action(
        detail=True,
        methods=["post"],
        permission_classes=[permissions.IsAuthenticated & NavigationTaskContestPermissions],
    )
    def schedule_contestants(self, request, pk=None, **kwargs):
        navigation_task = self.get_object()
        # Everything is checked before any work or write; errors come back as a 400 keyed by field.
        input_serializer = ScheduleContestantsSerializer(data=request.data, context={"navigation_task": navigation_task})
        input_serializer.is_valid(raise_exception=True)
        params = input_serializer.validated_data

        try:
            contest_teams_pks = params["contest_teams"]
            first_takeoff_time = params["first_takeoff_time"]

            capacity_preview = scheduling_capacity_preview(
                navigation_task,
                contest_teams_pks,
                first_takeoff_time=first_takeoff_time,
            )
            if capacity_preview["would_exceed"]:
                limit = capacity_preview["contestant_limit"]
                raise drf_exceptions.ValidationError(
                    {
                        "detail": (
                            f"Scheduling these teams would exceed the guest pilot capacity for this task. "
                            f"Reserved now: {capacity_preview['reserved_before_count']} / {limit}. "
                            f"After scheduling: {capacity_preview['reserved_after_count']} / {limit}. "
                            f"New pilot reservations from the selected teams: {capacity_preview['additional_selected_count']}. "
                            f"Remove an unstarted contestant, deselect teams that introduce new pilots, reuse an already-counted pilot, or apply a larger token or club pass."
                        )
                    }
                )

            result = run_schedule(
                navigation_task=navigation_task,
                contest_teams_pks=contest_teams_pks,
                first_takeoff_time=first_takeoff_time,
                tracker_leadtime_minutes=params["tracker_lead_time_minutes"],
                aircraft_switch_time_minutes=params["minutes_for_aircraft_switch"],
                tracker_switch_time=params["minutes_for_tracker_switch"],
                minimum_start_interval=params["minutes_between_contestants_at_start"],
                minimum_finish_interval=params["minutes_between_contestants_at_finish"],
                crew_switch_time=params["minutes_for_crew_switch"],
                next_takeoff_time=params["next_takeoff_time"],
                include_self_booked=params["include_self_booked"],
                dry_run=params["dry_run"],
                confirmed_fingerprint=params["fingerprint"],
                viewer=request.user,
                require_confirmation=True,
            )

            if result.success:
                return Response(
                    {
                        "status": "preview" if params["dry_run"] else "success",
                        "messages": result.notes,
                        "notes": result.notes,
                        "warnings": result.warnings,
                        "plan": result.plan.as_dict() if result.plan is not None else None,
                    }
                )
            return Response({"status": "error", "messages": result.messages}, status=status.HTTP_400_BAD_REQUEST)

        except drf_exceptions.ValidationError:
            raise
        except SchedulePlanChanged as exc:
            return Response(
                {
                    "status": "error",
                    "code": "plan_changed",
                    "messages": [str(exc)],
                    # What the run would do now, to be looked at and confirmed instead
                    "plan": exc.plan.as_dict() if exc.plan is not None else None,
                    # The warnings of that plan, not of the one that was shown
                    "warnings": exc.warnings,
                },
                status=status.HTTP_409_CONFLICT,
            )
        except DjangoValidationError as exc:
            # A rule deeper down (the scheduler, Contestant.clean) refused: tell the user why.
            return Response({"status": "error", "messages": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        except Exception:
            logger.exception("Scheduling failed")
            return Response(
                {"error": "Scheduling failed due to an internal error. Please try again or contact support."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(
        detail=True,
        methods=["post"],
        permission_classes=[permissions.IsAuthenticated & NavigationTaskContestPermissions],
    )
    def check_flight_rules(self, request, pk=None, **kwargs):
        """
        Tests the task's flights as they stand against the rules a scheduling run keeps (start and finish intervals,
        overtaking, aircraft/tracker/crew switch times). Changes nothing. Used by the scheduling page after a flight was
        moved by hand; "contestant" limits the answer to the pairs with that flight. Needs change_contest like a run does.
        """
        from display.contestant_scheduling.schedule_contestants import check_flight_rules

        navigation_task = self.get_object()
        serialiser = self.get_serializer(data=request.data)
        serialiser.is_valid(raise_exception=True)
        data = serialiser.validated_data
        conflicts = check_flight_rules(
            navigation_task,
            data["minutes_between_contestants_at_start"],
            data["minutes_between_contestants_at_finish"],
            data["minutes_for_aircraft_switch"],
            data["minutes_for_tracker_switch"],
            data["minutes_for_crew_switch"],
            data["tracker_lead_time_minutes"],
            contestant_id=data["contestant"],
        )
        return Response({"conflicts": conflicts})

    @action(
        detail=True,
        methods=["post", "put"],
        permission_classes=[
            permissions.IsAuthenticated
            & NavigationTaskSelfManagementPermissions
            & NavigationTaskParticipantPermissions
        ],
    )
    def contestant_self_registration(self, request, *args, **kwargs):
        navigation_task = self.get_object()  # type: NavigationTask
        if request.method in ("POST", "PUT"):
            serialiser = self.get_serializer(data=request.data)
            serialiser.is_valid(raise_exception=True)
            contest_team = serialiser.validated_data["contest_team"]
            # contest_team has no contest scoping in SelfManagementSerialiser (a bare
            # PrimaryKeyRelatedField over ContestTeam.objects.all()) - without this check
            # a pilot registered in ANY contest could self-register into a public
            # self-managed task in a contest they never joined, inheriting that other
            # registration's air_speed/tracking config.
            if contest_team.contest_id != navigation_task.contest_id:
                raise drf_exceptions.ValidationError("This team is not registered for this contest")
            assert_can_self_register_contestant(navigation_task, contest_team)
            if contest_team.team.crew.member1.email != request.user.email:
                raise drf_exceptions.ValidationError("You cannot add a team where you are not the pilot")
            from display.services.self_registration import (
                assert_starting_point_time_within_task_hours,
                create_self_managed_contestant,
                resolve_flight_mode,
                send_self_registration_flight_order,
            )

            flight_mode = resolve_flight_mode(request, serialiser.validated_data.get("flight_mode"), navigation_task)
            assert_starting_point_time_within_task_hours(navigation_task, serialiser.validated_data["starting_point_time"])
            # Pretend that the submitted time is in the contest time zone
            contestant = create_self_managed_contestant(
                navigation_task,
                contest_team,
                serialiser.validated_data["starting_point_time"],
                serialiser.validated_data["adaptive_start"],
                serialiser.validated_data["wind_speed"],
                serialiser.validated_data["wind_direction"],
                serialiser.validated_data.get("declaration_payload"),
                flight_mode=flight_mode,
            )
            send_self_registration_flight_order(contestant, request.user.email, request.user.first_name)
            return Response(ContestantSerialiser(contestant, context={"request": request}).data, status=status.HTTP_201_CREATED)

    @action(
        detail=True,
        methods=["delete"],
        url_path="delete_self_managed_contestant/(?P<contestant_id>\\d+)",
        permission_classes=[
            permissions.IsAuthenticated
            & NavigationTaskSelfManagementPermissions
            & NavigationTaskParticipantPermissions
        ],
    )
    def delete_self_managed_contestant(self, request, *args, **kwargs):
        navigation_task: NavigationTask = self.get_object()
        my_contestant = get_object_or_404(navigation_task.contestant_set, pk=kwargs["contestant_id"])
        # A manager may remove anybody's flight, the crew only their own.
        is_contest_manager = request.user.has_perm("display.delete_contest", navigation_task.contest)
        if not is_contest_manager and my_contestant.team.crew.member1.email != request.user.email:
            raise drf_exceptions.PermissionDenied("You cannot delete a contestant that is not your own")
        try:
            if (
                not my_contestant.contestanttrack.calculator_started
                or my_contestant.takeoff_time > datetime.datetime.now(datetime.timezone.utc)
            ):
                my_contestant.delete()
            else:
                my_contestant.finished_by_time = datetime.datetime.now(datetime.timezone.utc)
                my_contestant.save()
                my_contestant.request_calculator_termination()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except Exception as e:
            logger.exception("Failed deleting self managed contestant")
            raise e

    @action(detail=True, methods=["put"])
    def share(self, request, *args, **kwargs):
        """
        Change the visibility of the navigation task to public or private
        """
        navigation_task = self.get_object()
        serialiser = self.get_serializer(data=request.data)  # type: SharingSerialiser
        serialiser.is_valid(raise_exception=True)
        if serialiser.validated_data["visibility"] == serialiser.PUBLIC:
            navigation_task.make_public()
        elif serialiser.validated_data["visibility"] == serialiser.PRIVATE:
            navigation_task.make_private()
        return Response(serialiser.data, status=status.HTTP_200_OK)

    @extend_schema(responses={200: None})
    @action(
        detail=True,
        methods=["get"],
        url_path="duplicate_options",
        permission_classes=[permissions.IsAuthenticated & NavigationTaskManagerPermissions],
    )
    def duplicate_options(self, request, *args, **kwargs):
        """What the duplicate dialog offers: the contests the user manages and their routes, marked by whether they fit."""
        from display.services.task_duplication import contests_to_duplicate_into, route_choices

        navigation_task = self.get_object()
        return Response(
            {
                "name": f"{navigation_task.name} (copy)",
                "start_time": navigation_task.start_time,
                "finish_time": navigation_task.finish_time,
                "contest": navigation_task.contest_id,
                "editable_route": navigation_task.editable_route_id,
                "contests": [
                    {"id": contest.pk, "name": contest.name, "start_time": contest.start_time}
                    for contest in contests_to_duplicate_into(request.user, navigation_task)
                ],
                "routes": route_choices(navigation_task, request.user),
            }
        )

    @extend_schema(request=DuplicateNavigationTaskSerialiser, responses={201: None})
    @action(
        detail=True,
        methods=["post"],
        permission_classes=[permissions.IsAuthenticated & NavigationTaskManagerPermissions],
    )
    def duplicate(self, request, *args, **kwargs):
        """
        A new task like this one in the same or another contest the user manages, with a new name, route and time window:
        the task type and settings, the scorecard with its changes and the flight order configuration are copied.
        """
        from display.services.task_duplication import duplicate_navigation_task

        navigation_task = self.get_object()
        serialiser = DuplicateNavigationTaskSerialiser(data=request.data)
        serialiser.is_valid(raise_exception=True)
        data = serialiser.validated_data
        contest = get_object_or_404(Contest, pk=data["contest"])
        editable_route = get_object_or_404(EditableRoute, pk=data["editable_route"])
        task = duplicate_navigation_task(
            navigation_task,
            request.user,
            contest=contest,
            name=data["name"],
            editable_route=editable_route,
            start_time=data.get("start_time"),
            finish_time=data.get("finish_time"),
        )
        return Response(
            {"id": task.pk, "contest": task.contest_id, "name": task.name, "warnings": task._creation_warnings},
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"])
    def refresh_editable_route(self, request, *args, **kwargs):
        """
        Updates the navigation task's Route with any changes made to the linked editable route.
        Mirrors the classic refresh_editable_route_navigation_task view. It is done when the answer comes: ``reloaded``
        is false when the editable route gave no route (it has no track), which leaves the old one as it was.
        """
        navigation_task = self.get_object()
        try:
            route = navigation_task.refresh_editable_route()
        except DjangoValidationError as e:
            raise drf_exceptions.ValidationError(str(e))
        return Response(
            {
                "reloaded": route is not None,
                "number_of_waypoints": route.number_of_wayoints if route else None,
                "route_length_nm": round(route.route_length_nm, 1) if route else None,
            },
            status=status.HTTP_200_OK,
        )

    @action(
        detail=True,
        methods=["get", "post", "delete"],
        url_path="test_flights",
        permission_classes=[permissions.IsAuthenticated & NavigationTaskChangeContestPermissions],
    )
    def test_flights(self, request, *args, **kwargs):
        """
        Generated test flights of the task (display.services.test_flights): GET lists the errors a flight can make, the
        gates, the defaults and the test contestants there are, POST makes a perfect flight and/or one with errors
        (replacing the ones there are), DELETE removes them. Only for those who may change the contest.
        """
        from django.core.exceptions import ValidationError as CoreValidationError

        from display.services import test_flights

        navigation_task = self.get_object()
        try:
            if request.method == "GET":
                family = test_flights.error_family(navigation_task)
                default_start, start_note = test_flights.default_start_time(navigation_task)
                return Response(
                    {
                        "family": family,
                        "errors": test_flights.available_errors(navigation_task),
                        "gates": test_flights.gate_names(navigation_task, family),
                        "defaults": {
                            "start_time": default_start,
                            "start_time_note": start_note,
                            "air_speed": test_flights.DEFAULT_AIR_SPEED_KT,
                        },
                        "flights": test_flights.test_flights_status(navigation_task),
                    }
                )
            if request.method == "DELETE":
                return Response({"deleted": test_flights.remove_test_flights(navigation_task)})
            serialiser = self.get_serializer(data=request.data)
            serialiser.is_valid(raise_exception=True)
            data = serialiser.validated_data
            created = test_flights.create_test_flights(
                navigation_task,
                perfect=data["perfect"],
                with_errors=data["with_errors"],
                errors=data["errors"],
                start_time=data.get("start_time"),
                air_speed=data.get("air_speed"),
                seed=data.get("seed"),
                created_by=request.user,
            )
            created["status"] = test_flights.test_flights_status(navigation_task)
            return Response(created, status=status.HTTP_201_CREATED)
        except CoreValidationError as error:
            return Response({"detail": " ".join(error.messages)}, status=status.HTTP_400_BAD_REQUEST)
        except test_flights.TestFlightsUnavailable as error:
            return Response({"detail": str(error)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    @action(detail=True, methods=["post"])
    def remove_contestants(self, request, *args, **kwargs):
        """
        "Clear contestants": deletes the navigation task's flights that have not flown and keeps the others, listed in
        "kept" with the reason (the rule of the batch update: the flight has started, has a track or a score, or its
        calculator is running or about to start; display.services.batch_contestant_update). With "include_flown": true in
        the body every flight is deleted, flown ones with their tracks and scores too.
        """
        from display.services.batch_contestant_update import clear_contestants

        navigation_task = self.get_object()
        include_flown = request.data.get("include_flown") in (True, "true", "True", "1", 1)
        outcome = clear_contestants(
            navigation_task,
            include_flown=include_flown,
            is_busy=lambda pk: is_calculator_running(pk) or is_dispatch_pending(pk),
        )
        return Response(outcome)

    @action(detail=True, methods=["post"])
    def batch_update_contestants(self, request, *args, **kwargs):
        """
        Applies a wind speed/direction update and/or a uniform time shift to a selection of the navigation task's
        contestants, in one transaction (display.services.batch_contestant_update): a change that is refused leaves every
        flight as it was and answers 400 with the reason. The finish of a changed flight is worked out again (the tracking
        window of display.services.tracking_window). Flights that may not be changed (the calculator is running or about to
        start, or the flight has started, has a track or a score) are skipped and named in "skipped" with the reason.
        """
        navigation_task = self.get_object()
        serialiser = self.get_serializer(data=request.data)
        serialiser.is_valid(raise_exception=True)
        data = serialiser.validated_data
        delta = (
            datetime.timedelta(minutes=data["time_shift_minutes"])
            if data.get("shift_times") and data.get("time_shift_minutes") is not None
            else None
        )
        from display.services.batch_contestant_update import BatchUpdateRefused, apply_batch_update

        try:
            outcome = apply_batch_update(
                navigation_task,
                data["contestant_ids"],
                update_wind=bool(data.get("update_wind")),
                wind_speed=data.get("wind_speed"),
                wind_direction=data.get("wind_direction"),
                shift=delta,
                is_busy=lambda pk: is_calculator_running(pk) or is_dispatch_pending(pk),
            )
        except BatchUpdateRefused as refusal:
            # Nothing was changed: the whole batch is one transaction.
            return Response({"detail": str(refusal), "messages": [str(refusal)]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(outcome)

    @action(detail=True, methods=["post"])
    def quick_add_contestant(self, request, *args, **kwargs):
        """
        Creates a contestant from an existing ContestTeam and a single starting-point time,
        deriving the rest of the schedule (takeoff/tracker-start/finished-by times) the same way
        the classic ContestantQuickAddView did.
        """
        navigation_task = self.get_object()
        serialiser = self.get_serializer(data=request.data)
        serialiser.is_valid(raise_exception=True)
        data = serialiser.validated_data

        contest_team = get_object_or_404(ContestTeam, pk=data["contest_team"], contest=navigation_task.contest)
        resolution = resolve_contest_access(navigation_task.contest)
        _assert_can_reserve_task_slot(navigation_task, contest_team.team, resolution)

        starting_point_time = data["starting_point_time"]
        adaptive_start = data["adaptive_start"]
        existing_contestants = navigation_task.contestant_set.all()
        contestant_number = (
            max(c.contestant_number for c in existing_contestants) + 1 if existing_contestants.exists() else 1
        )

        takeoff_time = starting_point_time - datetime.timedelta(minutes=navigation_task.minutes_to_starting_point)
        if adaptive_start:
            tracker_start_time = starting_point_time - datetime.timedelta(hours=1)
            takeoff_time = tracker_start_time
        else:
            tracker_start_time = tracking_window.tracker_start_time(takeoff_time)

        contestant = Contestant(
            team=contest_team.team,
            navigation_task=navigation_task,
            contestant_number=contestant_number,
            adaptive_start=adaptive_start,
            takeoff_time=takeoff_time,
            tracker_start_time=tracker_start_time,
            finished_by_time=tracker_start_time + datetime.timedelta(hours=5),
            minutes_to_starting_point=navigation_task.minutes_to_starting_point,
            air_speed=contest_team.air_speed,
            wind_speed=navigation_task.wind_speed,
            wind_direction=navigation_task.wind_direction,
            tracking_service=contest_team.tracking_service,
            tracking_device=contest_team.tracking_device,
            tracker_device_id=contest_team.tracker_device_id,
            # A deliberate, organiser-made flight: a scheduling run keeps it and plans around it. Double-click it on the
            # scheduling timeline to unlock it when the scheduler may move it.
            schedule_locked=True,
        )

        if adaptive_start:
            final_gate_time = contestant.get_final_gate_time()
            if final_gate_time:
                duration_delta = datetime.timedelta(
                    hours=final_gate_time.hour,
                    minutes=final_gate_time.minute,
                    seconds=final_gate_time.second,
                )
                final_time_abs = starting_point_time + datetime.timedelta(hours=1) + duration_delta
            else:
                final_time_abs = starting_point_time + datetime.timedelta(hours=1)
            contestant.finished_by_time = tracking_window.finished_by_time(
                final_time_abs + datetime.timedelta(minutes=navigation_task.minutes_to_landing)
            )
        else:
            contestant.finished_by_time = tracking_window.finished_by_time(contestant.landing_time)

        max_finished_by_time = contestant.tracker_start_time + datetime.timedelta(hours=24)
        if contestant.finished_by_time > max_finished_by_time:
            contestant.finished_by_time = max_finished_by_time

        contestant.save()
        ContestantTaskCompiler(contestant).compile(force=True)

        response_serialiser = ContestantNestedTeamSerialiserWithContestantTrack(
            contestant,
            context={"request": request, ORGANISER_VIEW: organiser_view_requested(request, navigation_task.contest)},
        )
        return Response(response_serialiser.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def update_details(self, request, *args, **kwargs):
        """
        Updates the navigation task's own editable fields (name, times, wind, self-management,
        etc.) - mirrors the classic NavigationTaskUpdateView/NavigationTaskForm's field set.
        Deliberately separate from update() (PUT), which stays blocked for whole-object
        replacement.
        """
        navigation_task = self.get_object()
        serialiser = self.get_serializer(navigation_task, data=request.data, partial=True)
        serialiser.is_valid(raise_exception=True)
        serialiser.save()
        response_serialiser = self.default_serialiser_class(navigation_task, context=self.get_serializer_context())
        return Response(response_serialiser.data)

    @action(detail=True, methods=["get"])
    def flight_order_configuration(self, request, *args, **kwargs):
        """
        Returns the navigation task's flight order configuration (auto-created on task creation).
        Requires change_contest, matching the classic update_flight_order_configurations view -
        this is organizer-only settings, not something every contest viewer should see, so the
        viewset's default GET->view_contest mapping isn't strict enough here.
        """
        navigation_task = self.get_object()
        if not request.user.has_perm("change_contest", navigation_task.contest):
            raise drf_exceptions.PermissionDenied()
        serialiser = self.get_serializer(navigation_task.flightorderconfiguration)
        return Response(serialiser.data)

    @action(detail=True, methods=["get"], url_path="map-source-options")
    def map_source_options(self, request, *args, **kwargs):
        """
        Returns the map sources actually available for this navigation task's flight order PDF -
        mirrors the classic update_flight_order_configurations view's
        get_available_map_source_definitions_for_navigation_task(...) call, which restricts
        mbtiles-backed sources (built-in and user-uploaded) to ones whose bounds intersect the
        task's route, and excludes the overlay-only "openaip" source entirely. Same permission
        rationale as flight_order_configuration above.
        """
        navigation_task = self.get_object()
        if not request.user.has_perm("change_contest", navigation_task.contest):
            raise drf_exceptions.PermissionDenied()
        definitions = get_available_map_source_definitions_for_navigation_task(
            navigation_task,
            request.user,
            uploaded_maps=navigation_task.get_available_user_maps(),
        )
        return Response(
            [
                map_source_definition_to_payload(
                    definition, origin="user_upload" if definition.get("provider") == "user_uploaded_mbtiles" else "builtin"
                )
                for definition in definitions
            ]
        )

    @action(detail=True, methods=["post"])
    def generate_map(self, request, *args, **kwargs):
        """
        REST equivalent of the now-deleted classic get_navigation_task_map view's POST handling -
        dispatches the same async Celery task and reuses its cache-key convention exactly, so the
        existing check_map_generation_status URL/polling contract needs no changes at all: the
        frontend polls that plain JSON endpoint directly. Manager-only (change_contest), same as
        every other navigation-task management action here - the frontend gets its map source
        list and seed defaults from the existing map_source_options/flight_order_configuration
        actions above rather than a dedicated one, since both are already change_contest-gated.
        """
        navigation_task = self.get_object()
        if not request.user.has_perm("change_contest", navigation_task.contest):
            raise drf_exceptions.PermissionDenied()
        serialiser = self.get_serializer(data=request.data, context={**self.get_serializer_context(), "navigation_task": navigation_task})
        serialiser.is_valid(raise_exception=True)
        data = serialiser.validated_data

        map_params = {
            "size": data["size"],
            "zoom_level": data["zoom_level"],
            "landscape": data["orientation"] == LANDSCAPE,
            "annotations": False,
            "waypoints_only": not data["plot_track_between_waypoints"],
            "dpi": data["dpi"],
            "scale": int(data["scale"]),
            "map_source": data["map_source"],
            "line_width": data["line_width"],
            "colour": data["colour"],
            "include_meridians_and_parallels_lines": data["include_meridians_and_parallels_lines"],
            "include_openaip_overlay": data["include_openaip_overlay"],
            "margin": 10,
        }

        cache_key = f"map_gen_result_{navigation_task.pk}_None_{request.user.id}"
        cache.delete(cache_key)
        generate_map_async.delay(navigation_task.pk, None, map_params, request.user.id)

        return Response(
            {
                "status_check_url": reverse(
                    "check_map_generation_status", kwargs={"task_id": navigation_task.pk, "contestant_id": 0}
                )
            },
            status=status.HTTP_202_ACCEPTED,
        )

    def _prepared_pdf_status_url(self, navigation_task, kind: str) -> str:
        return reverse(
            "navigationtasks-prepared-pdf-status",
            kwargs={"contest_pk": navigation_task.contest_id, "pk": navigation_task.pk},
        ) + f"?kind={kind}"

    @action(detail=True, methods=["post"])
    def generate_speed_maps(self, request, *args, **kwargs):
        """
        One PDF with the flight order's map (as the flight order configuration makes it, with minute marks and headings)
        for each of the air speeds in the wind, for printing the maps in advance. It is made in the background: poll
        ``status_check_url`` (see prepared_pdf_status). Manager-only, like the other flight order actions.
        """
        navigation_task = self.get_object()
        if not request.user.has_perm("change_contest", navigation_task.contest):
            raise drf_exceptions.PermissionDenied()
        serialiser = self.get_serializer(data=request.data, context={**self.get_serializer_context()})
        serialiser.is_valid(raise_exception=True)
        data = serialiser.validated_data
        cache.delete(prepared_pdf_cache_key(navigation_task.pk, request.user.id, "speed_maps"))
        generate_speed_maps_async.delay(
            navigation_task.pk, sorted(set(data["speeds"])), data["wind_speed"], data["wind_direction"], request.user.id
        )
        return Response(
            {"status_check_url": self._prepared_pdf_status_url(navigation_task, "speed_maps")},
            status=status.HTTP_202_ACCEPTED,
        )

    @action(detail=True, methods=["post"])
    def generate_task_images(self, request, *args, **kwargs):
        """
        One PDF with the turning point images, the unknown leg images and the observation photos of the task (the pictures
        of the flight order that are the same for every contestant), made in the background like generate_speed_maps.
        """
        navigation_task = self.get_object()
        if not request.user.has_perm("change_contest", navigation_task.contest):
            raise drf_exceptions.PermissionDenied()
        cache.delete(prepared_pdf_cache_key(navigation_task.pk, request.user.id, "task_images"))
        generate_task_images_async.delay(navigation_task.pk, request.user.id)
        return Response(
            {"status_check_url": self._prepared_pdf_status_url(navigation_task, "task_images")},
            status=status.HTTP_202_ACCEPTED,
        )

    @action(detail=True, methods=["get"], url_path="prepared-pdf-status")
    def prepared_pdf_status(self, request, *args, **kwargs):
        """
        Where the ``?kind=`` (speed_maps or task_images) document the user asked for stands: pending, or complete with
        its url (and a warning if it was made with lower settings than asked for), or an error with the reason.
        """
        navigation_task = self.get_object()
        if not request.user.has_perm("change_contest", navigation_task.contest):
            raise drf_exceptions.PermissionDenied()
        kind = request.query_params.get("kind")
        if kind not in ("speed_maps", "task_images"):
            raise drf_exceptions.ValidationError({"kind": "Must be speed_maps or task_images."})
        return Response(
            cache.get(prepared_pdf_cache_key(navigation_task.pk, request.user.id, kind)) or {"status": "pending"}
        )

    @action(detail=True, methods=["post"])
    def update_flight_order_configuration(self, request, *args, **kwargs):
        """
        Updates the navigation task's flight order configuration - mirrors the classic
        update_flight_order_configurations view/FlightOrderConfigurationForm's field set.
        """
        navigation_task = self.get_object()
        serialiser = self.get_serializer(navigation_task.flightorderconfiguration, data=request.data, partial=True)
        serialiser.is_valid(raise_exception=True)
        serialiser.save()
        return Response(serialiser.data)


class PhotoViewSet(ModelViewSet):
    queryset = Photo.objects.all()
    serializer_class = PhotoSerialiser
    permission_classes = [permissions.IsAuthenticated & PhotoPermissions]

    def get_queryset(self):
        queryset = super().get_queryset()
        route_id = self.request.query_params.get("route")
        if route_id:
            queryset = queryset.filter(route_id=route_id)
        # PhotoPermissions.has_permission is intentionally permissive (object-level visibility
        # normally decides read/write access) but has_object_permission is never consulted for
        # list() - it only operates on the queryset. Without this filter, any authenticated user
        # could list photos (the observation-photo answer key, including is_decoy) for any route,
        # including ones belonging to a private, unpublished task. Mirrors the same visibility
        # rule as PhotoPermissions.has_object_permission's safe-method branch.
        user = self.request.user
        if user.is_superuser:
            return queryset
        queryset = queryset.filter(visible_navigation_tasks_q(user, prefix="route__navigationtask__")).distinct()
        # On a task the user does not organise, only its public photos: not the unknown-leg photos, decoys or (when
        # the task does not use observation registration) the observation photos
        if pk := self.kwargs.get("pk"):
            queryset = queryset.filter(pk=pk)
        visible = photos_visible_to(user, queryset.select_related("route__navigationtask__contest"))
        return queryset.filter(pk__in=[photo.pk for photo in visible])

    def list(self, request, *args, **kwargs):
        photos = list(self.filter_queryset(self.get_queryset()).select_related("route__navigationtask__contest"))
        return Response(self._public_photo_data(photos, self.get_serializer(photos, many=True).data))

    def retrieve(self, request, *args, **kwargs):
        photo = self.get_object()
        return Response(self._public_photo_data([photo], [self.get_serializer(photo).data])[0])

    def _public_photo_data(self, photos, data) -> list:
        """
        Where the observation photos are only in the organiser's own view (?organiser_view=true) while their task hides
        secrets, as on the task's photos endpoint (display.services.hidden_route_data). Writes are the organisers' own.
        """
        organiser_by_task = {}
        observation_names_by_task = {}
        result = []
        for photo, item in zip(photos, data):
            navigation_task = getattr(photo.route, "navigationtask", None)
            if navigation_task is None:
                # A route not yet in a task has nothing to give away
                result.append(item)
                continue
            if navigation_task.pk not in organiser_by_task:
                organiser_by_task[navigation_task.pk] = organiser_view_requested(self.request, navigation_task.contest)
            if organiser_by_task[navigation_task.pk]:
                result.append(item)
                continue
            if navigation_task.pk not in observation_names_by_task:
                observation_names_by_task[navigation_task.pk] = get_observation_photo_names(navigation_task)
            result.extend(public_photos([item], navigation_task, observation_names_by_task[navigation_task.pk]))
        return result

    @action(detail=True, methods=["post"], permission_classes=[permissions.IsAuthenticated & PhotoPermissions])
    def revert(self, request, pk=None):
        photo = self.get_object()
        revert_photo_to_satellite(photo)
        serializer = self.get_serializer(photo)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def perform_create(self, serializer):
        # has_object_permission is never consulted for create() either, since the object doesn't
        # exist yet - so without this check, PhotoPermissions.has_permission's unconditional True
        # lets any authenticated user inject photos/decoys into another organiser's route.
        route = serializer.validated_data.get("route")
        nav_task = getattr(route, "navigationtask", None) if route is not None else None
        contest = nav_task.contest if nav_task is not None else None
        user = self.request.user
        can_write = user.is_superuser or (
            contest is not None
            and (user.has_perm("display.change_contest", contest) or user.has_perm("change_contest", contest))
        )
        if not can_write:
            raise drf_exceptions.PermissionDenied("You do not have permission to add photos to this route")
        # A picture sent with the photo is the organiser's own; otherwise one is generated
        if picture := serializer.validated_data.get("file"):
            serializer.save(uploaded=True, file=self._cleaned_picture(picture))
            return
        photo = serializer.save()
        photo.generate_image()

    def perform_update(self, serializer):
        # A new picture is the organiser's own: the flight order uses it instead of generating one. Without where the
        # camera was: the picture is served to the crews as it is stored
        if picture := serializer.validated_data.get("file"):
            serializer.save(uploaded=True, file=self._cleaned_picture(picture))
        else:
            serializer.save()

    @staticmethod
    def _cleaned_picture(picture):
        """The uploaded picture without its metadata; one that cannot be cleaned is refused, never stored as it is."""
        try:
            return picture_without_metadata(picture)
        except PictureNotReadable as error:
            raise ValidationError({"file": [str(error)]})

    def perform_destroy(self, instance):
        if instance.file:
            instance.file.delete(save=False)
        instance.delete()


class RouteViewSet(ModelViewSet):
    queryset = Route.objects.all()
    serializer_class = RouteSerialiser
    permission_classes = [permissions.IsAuthenticated & RoutePermissions]

    http_method_names = ["get", "post", "delete", "put"]


class AircraftViewSet(ModelViewSet):
    queryset = Aeroplane.objects.all()
    serializer_class = AeroplaneSerialiser
    permission_classes = [permissions.IsAuthenticated]
    http_method_names = ["get"]


class ClubViewSet(ReadOnlyModelViewSet):
    queryset = Club.objects.all()
    serializer_class = ClubSerialiser
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        if self.action == "managed":
            return (
                Club.objects.filter(
                    clubmanagermembership__user=self.request.user,
                    clubmanagermembership__is_active=True,
                )
                .distinct()
                .order_by("name")
            )
        return Club.objects.all().order_by("name")

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["request"] = self.request
        return context

    def _can_manage_club(self, club):
        return (
            self.request.user.is_superuser
            or ClubManagerMembership.objects.filter(
                club=club,
                user=self.request.user,
                is_active=True,
                role=ClubManagerMembership.OWNER,
            ).exists()
        )

    @action(detail=False, methods=["get"], url_path="managed")
    def managed(self, request, *args, **kwargs):
        serializer = self.get_serializer(self.get_queryset(), many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["post"], url_path="managers")
    def managers(self, request, *args, **kwargs):
        club = self.get_object()
        if not self._can_manage_club(club):
            return Response(status=status.HTTP_403_FORBIDDEN)
        serializer = ClubManagerMembershipCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        managed_user = serializer.context["managed_user"]
        membership, _created = ClubManagerMembership.objects.update_or_create(
            club=club,
            user=managed_user,
            defaults={
                "role": serializer.validated_data["role"],
                "is_active": True,
                "updated_by": request.user,
            },
        )
        if membership.created_by_id is None:
            membership.created_by = request.user
            membership.save(update_fields=["created_by", "updated_at"])
        return Response(ClubManagerMembershipSerializer(membership).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["delete"], url_path=r"managers/(?P<membership_pk>\d+)")
    def manager_detail(self, request, membership_pk=None, *args, **kwargs):
        club = self.get_object()
        if not self._can_manage_club(club):
            return Response(status=status.HTTP_403_FORBIDDEN)
        membership = get_object_or_404(ClubManagerMembership, pk=membership_pk, club=club)
        membership.is_active = False
        membership.updated_by = request.user
        membership.full_clean()
        membership.save(update_fields=["is_active", "updated_by", "updated_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)


_NAVIGATION_TASK_NESTED_PATH_PARAMETERS = [
    OpenApiParameter(name="contest_pk", type=OpenApiTypes.INT, location=OpenApiParameter.PATH),
    OpenApiParameter(name="navigationtask_pk", type=OpenApiTypes.INT, location=OpenApiParameter.PATH),
]
_NAVIGATION_TASK_NESTED_SCHEMA_VIEW = extend_schema_view(
    list=extend_schema(parameters=_NAVIGATION_TASK_NESTED_PATH_PARAMETERS),
    create=extend_schema(parameters=_NAVIGATION_TASK_NESTED_PATH_PARAMETERS),
    retrieve=extend_schema(parameters=_NAVIGATION_TASK_NESTED_PATH_PARAMETERS),
    update=extend_schema(parameters=_NAVIGATION_TASK_NESTED_PATH_PARAMETERS),
    partial_update=extend_schema(parameters=_NAVIGATION_TASK_NESTED_PATH_PARAMETERS),
    destroy=extend_schema(parameters=_NAVIGATION_TASK_NESTED_PATH_PARAMETERS),
)


@_NAVIGATION_TASK_NESTED_SCHEMA_VIEW
class ContestantTeamIdViewSet(NavigationTaskInContestMixin, ModelViewSet):
    queryset = Contestant.objects.all()
    permission_classes = [
        ContestantPublicPermissions | (permissions.IsAuthenticated & ContestantNavigationTaskContestPermissions)
    ]
    serializer_classes = {}
    default_serialiser_class = ContestantSerialiser

    def get_serializer_class(self):
        return self.serializer_classes.get(self.action, self.default_serialiser_class)

    def get_queryset(self):
        navigation_task_id = self.kwargs.get("navigationtask_pk")
        contests = get_objects_for_user(
            self.request.user,
            "display.change_contest",
            klass=Contest,
            accept_global_perms=False,
        )
        return Contestant.objects.filter(
            Q(navigation_task__contest__in=contests)
            | Q(
                navigation_task__is_public=True,
                navigation_task__contest__is_public=True,
            )
        ).filter(navigation_task_id=navigation_task_id, navigation_task__contest_id=self.kwargs.get("contest_pk"))

    def get_serializer_context(self):
        context = super().get_serializer_context()
        # Only a task of the URL's contest; without one the serialiser's create answers 404
        navigation_task = self.url_navigation_task()
        if navigation_task is not None:
            context.update({"navigation_task": navigation_task})
        context[ORGANISER_VIEW] = organiser_view_requested(self.request, getattr(navigation_task, "contest", None))
        return context


# The shape of the score data the map is served: part of its cache keys (the versioned URL and the ETag), so that
# changing it (2: gate_results; 3: administrative penalties no longer say who applied them; 4: no hidden gates in the
# compiled route or the track's last gate, no private observation photos; 5: no photo observation errors, nor the misses
# placed on the photos, while the task hides secrets; 6: no positions of the observation photos while the task hides
# secrets; 7: the poker cards carry the time they were dealt, without the gate and time of a hidden gate's card while
# the task hides secrets; 8: the entries with points of every type in the score log, see ScoreLogEntry.shown_on_map) is
# not hidden behind a finished flight's copy
# cached before, which the browser and the CDN keep for a year. Raise it whenever the score data gains or changes
# fields; the map's api.ts has the same number.
SCORE_DATA_FORMAT = 8


def score_data_version(contestant) -> str:
    """The version in the score data's URL: the contestant's track and score versions and the data's format."""
    secrets = int(contestant.navigation_task.display_secrets)
    return f"{contestant.track_version}-{contestant.score_version}-f{SCORE_DATA_FORMAT}s{secrets}"


def _compile_keeping_declaration(contestant: Contestant):
    """Compile the contestant's task configuration for a read, from the declaration already saved (which may be partial)."""
    from display.services.contestant_task_compiler import ContestantTaskCompiler

    return ContestantTaskCompiler(contestant).compile_keeping_declaration()


def generate_score_data(contestant_pk, display_secrets: Optional[bool] = None):
    """
    display_secrets: the task's setting the caller made the response's cache version and ETag with
    (score_data_version). The body is filtered by that same decision, so that a change of the setting during the request
    cannot put the other view's body under this version's cache key.
    """
    contestant = get_object_or_404(Contestant, pk=contestant_pk)  # type: Contestant
    if display_secrets is not None:
        contestant.navigation_task.display_secrets = display_secrets

    # Manually serialize related sets to avoid DRF overhead
    annotations = []
    for ann in contestant.trackannotation_set.all():
        annotations.append(
            {
                "id": ann.id,
                "time": ann.time.isoformat() if hasattr(ann.time, "isoformat") else ann.time,
                "latitude": ann.latitude,
                "longitude": ann.longitude,
                "message": ann.message,
                "gate": ann.gate,
                "gate_type": ann.gate_type,
                "type": ann.type,
                "contestant": ann.contestant_id,
                "score_log_entry": ann.score_log_entry_id,
            }
        )

    log_entries = []
    for entry in ScoreLogEntry.shown_on_map(contestant):
        log_entries.append(
            {
                "id": entry.id,
                "type": entry.type,
                "message": entry.message,
                "points": entry.points,
                "gate": entry.gate,
                "time": entry.time.isoformat() if hasattr(entry.time, "isoformat") else entry.time,
                "planned": (
                    entry.planned.isoformat()
                    if entry.planned and hasattr(entry.planned, "isoformat")
                    else entry.planned
                ),
                "actual": (
                    entry.actual.isoformat() if entry.actual and hasattr(entry.actual, "isoformat") else entry.actual
                ),
                "string": entry.string,
                "offset_string": entry.offset_string,
                "times_string": entry.times_string,
                "contestant": entry.contestant_id,
                "score_type": entry.score_type,
                "score_kind": entry.score_kind,
            }
        )
    administrative_penalties = []
    for penalty in contestant.administrativepenalty_set.select_related("score_log_entry").all():
        administrative_penalties.append(
            {
                "id": penalty.id,
                "score_log_entry": penalty.score_log_entry_id,
                "category": penalty.category,
                "reason": penalty.reason,
                # Who applied it is not included: this response is public and shared through the CDN
                "created_at": penalty.created_at.isoformat()
                if hasattr(penalty.created_at, "isoformat")
                else penalty.created_at,
            }
        )

    gate_scores = []
    for gs in contestant.gatecumulativescore_set.all():
        gate_scores.append(
            {
                "id": gs.id,
                "gate": gs.gate,
                "points": gs.points,
                "contestant": gs.contestant_id,
            }
        )

    playing_cards = []
    for pc in contestant.playingcard_set.all():
        playing_cards.append(
            {
                "id": pc.id,
                "waypoint": pc.waypoint,
                "suit": pc.suit,
                "rank": pc.rank,
                "contestant": pc.contestant_id,
                "time": pc.time.isoformat() if pc.time else None,
            }
        )

    ct = contestant.contestanttrack
    track_data = {
        **quality_track_fields(ct),
        "id": ct.id,
        "score": ct.score,
        "current_state": ct.current_state,
        "current_leg": ct.current_leg,
        "last_gate": ct.last_gate,
        "last_gate_time_offset": ct.last_gate_time_offset,
        "passed_starting_gate": ct.passed_starting_gate,
        "passed_finish_gate": ct.passed_finish_gate,
        "calculator_finished": ct.calculator_finished,
        "calculator_started": ct.calculator_started,
        "contestant": ct.contestant_id,
        "contest_summary": ct.contest_summary,
    }

    data = generate_contestant_data_block(
        contestant,
        annotations=annotations,
        log_entries=log_entries,
        gate_scores=gate_scores,
        playing_cards=playing_cards,
        contestant_track_data=track_data,
        gate_times=contestant.gate_times,
    )
    data["administrative_penalties"] = administrative_penalties
    data["gate_results"] = gate_results_for(contestant)
    if hasattr(contestant, "contestanttaskconfiguration") and contestant.contestanttaskconfiguration.is_valid:
        payload = contestant.contestanttaskconfiguration.compiled_effective_route_payload or {}
    else:
        compiled = _compile_keeping_declaration(contestant)
        payload = compiled.compiled_effective_route_payload or {}
    # Public and shared through the CDN: the same for everybody, without hidden gates (display.services.hidden_route_data)
    data["compiled_effective_route_payload"] = public_compiled_payload(
        payload, contestant_hidden_names(contestant), contestant.navigation_task
    )

    return data


MAX_GPX_UPLOAD_BYTES = 25 * 1024 * 1024
GPX_TOO_LARGE_MESSAGE = f"The GPX file is too large (maximum {MAX_GPX_UPLOAD_BYTES // (1024 * 1024)} MB)."


class _MaxSizeUploadHandler(FileUploadHandler):
    """Counts the bytes of every file part and stops the upload once they pass ``limit``.

    Runs before Django's own handlers, so an oversized upload is never written to memory or a temporary file.
    """

    def __init__(self, request=None, limit: int = MAX_GPX_UPLOAD_BYTES):
        super().__init__(request)
        self.limit = limit
        self.received = 0
        self.exceeded = False

    def receive_data_chunk(self, raw_data, start):
        self.received += len(raw_data)
        if self.received > self.limit:
            self.exceeded = True
            raise StopUpload(connection_reset=False)
        return raw_data

    def file_complete(self, file_size):
        return None


# What a flight's planned duration depends on: a change to any of them gives the flight a new finish, as the batch
# update does on a wind change.
_DURATION_FIELDS = ("air_speed", "wind_speed", "wind_direction", "minutes_to_starting_point")
_TIME_FIELDS = ("takeoff_time", "tracker_start_time", "finished_by_time")


def _minute_only_round_trip(submitted, stored) -> bool:
    """The stored time sent back by a form field without seconds: no seconds, and the stored time cut to the minute."""
    if submitted is None or stored is None:
        return False
    return (
        submitted.second == 0
        and submitted.microsecond == 0
        and submitted == stored.replace(second=0, microsecond=0)
        and submitted != stored
    )


# The contestant form (ContestantFormModal.tsx, deriveTrackingTimes) sets the finish itself when the take-off or the
# adaptive start changes: this long after the take-off.
_FORM_DERIVED_FINISH_HOURS = {False: 2, True: 5}


def _finish_the_form_would_send(flight: Contestant, data: dict) -> set:
    """The finishes the contestant form sends without the organiser typing one: the stored finish, or the one it derives
    from a moved take-off or a changed adaptive start (with and without the take-off's seconds, for older pages).

    In whole seconds, as the form sends times; a stored finish with fractional seconds (as older batch updates wrote) is in
    it both cut down and rounded up (finishes are now stored rounded up, display.services.tracking_window). Whether the
    take-off moved is decided on the raw times: a take-off stored with fractional seconds comes back from the form in
    whole seconds, and the form derives its finish from that. Match a submitted finish with _is_a_finish_the_form_sends."""
    candidates = _to_the_second(flight.finished_by_time)
    takeoff = data.get("takeoff_time", flight.takeoff_time)
    adaptive = data.get("adaptive_start", flight.adaptive_start)
    if takeoff != flight.takeoff_time or adaptive != flight.adaptive_start:
        for derived in _to_the_second(takeoff + datetime.timedelta(hours=_FORM_DERIVED_FINISH_HOURS[bool(adaptive)])):
            candidates |= {derived, derived.replace(second=0)}
    return candidates


def _to_the_second(moment) -> set:
    """The moment cut down and rounded up to the second (one time when it is whole seconds)."""
    if moment is None:
        return {None}
    return {tracking_window.whole_seconds(moment), tracking_window.whole_seconds_up(moment)}


def _is_a_finish_the_form_sends(flight: Contestant, data: dict) -> bool:
    return bool(_to_the_second(data["finished_by_time"]) & _finish_the_form_would_send(flight, data))


def _recalculate_finish_of_saved_flight(flight: Contestant, data: dict) -> None:
    """
    The contestant form's save (ContestantViewSet.update), run by update_contestant_with_related_state under the contest's
    lock with the flight as it is stored now: changes `data` in place, or raises a 400 on wind_speed.

    A time the form sends back without seconds, otherwise unchanged (a field without seconds, as older pages have), keeps
    its seconds; a time the organiser changed is kept as typed. When the airspeed, the wind or the minutes to the starting
    point change and the organiser did not type a finish, the finish is worked out again exactly as the batch update does
    (display.services.batch_contestant_update.recalculated_finish) - but not for a flight the batch update would skip (it
    has started, has a track or a score, or its calculator is running or about to start), which is left as sent.
    """
    from rest_framework.exceptions import ValidationError as DrfValidationError

    from display.services.batch_contestant_update import NoGroundSpeed, may_not_be_changed, recalculated_finish

    for name in _TIME_FIELDS:
        if name in data and _minute_only_round_trip(data[name], getattr(flight, name)):
            data[name] = getattr(flight, name)
    if not any(name in data and data[name] != getattr(flight, name) for name in _DURATION_FIELDS):
        return
    if "finished_by_time" in data and not _is_a_finish_the_form_sends(flight, data):
        return  # Typed by the organiser: never overwritten
    if may_not_be_changed(flight, lambda pk: is_calculator_running(pk) or is_dispatch_pending(pk)) is not None:
        return
    planned = copy.copy(flight)
    for name in _DURATION_FIELDS + ("takeoff_time", "adaptive_start"):
        if name in data:
            setattr(planned, name, data[name])
    try:
        finish = recalculated_finish(flight.navigation_task, planned, {})
    except NoGroundSpeed as error:
        raise DrfValidationError({"wind_speed": [str(error)]}) from error
    if finish is not None:
        data["finished_by_time"] = finish


# A starting-point time this close to the flight's current one is the one "Recalculate with new start time" opened with,
# sent back unchanged (the page sends it to the millisecond; a changed time differs by at least a second)
UNCHANGED_STARTING_POINT_TOLERANCE = datetime.timedelta(milliseconds=500)


@extend_schema_view(
    **{
        action_name: extend_schema(parameters=_NAVIGATION_TASK_NESTED_PATH_PARAMETERS)
        for action_name in (
            "list",
            "create",
            "retrieve",
            "update",
            "partial_update",
            "destroy",
            "create_with_team",
            "update_with_team",
            "score_data",
            "score_data_versioned",
            "slice",
            "paginated_track_data",
            "score",
            "track",
            "compiled_evidence",
            "gpx_track",
        )
    }
)
class ContestantViewSet(NavigationTaskInContestMixin, ModelViewSet):
    queryset = Contestant.objects.all()
    permission_classes = [
        ContestantPublicPermissions | (permissions.IsAuthenticated & ContestantNavigationTaskContestPermissions)
    ]
    serializer_classes = {
        "track": ContestantTrackWithTrackPointsSerialiser,
        "gpx_track": GpxTrackSerialiser,
        "create": ContestantSerialiser,
        "update": ContestantSerialiser,
        "create_with_team": ContestantNestedTeamSerialiser,
        "update_with_team": ContestantNestedTeamSerialiser,
        "recalculate_with_start_time": RecalculateWithStartTimeSerialiser,
        "apply_quarantine_penalty": ApplyQuarantinePenaltySerialiser,
        "assign_playing_card": AssignPlayingCardSerialiser,
    }
    default_serialiser_class = ContestantNestedTeamSerialiserWithContestantTrack

    def get_serializer_class(self):
        return self.serializer_classes.get(self.action, self.default_serialiser_class)

    def get_permissions(self):
        if self.action in ("destroy", "delete_photo_observation"):
            return [permissions.IsAuthenticated(), ContestantDestroyPermissions()]
        return super().get_permissions()

    def get_queryset(self):
        if self.request.method in permissions.SAFE_METHODS:
            qs = Contestant.objects.filter(visible_navigation_tasks_q(self.request.user, prefix="navigation_task__"))
        else:
            contests = get_objects_for_user(
                self.request.user,
                "display.change_contest",
                klass=Contest,
                accept_global_perms=False,
            )
            qs = Contestant.objects.filter(
                Q(navigation_task__contest__in=contests)
                | Q(
                    navigation_task__is_public=True,
                    navigation_task__contest__is_public=True,
                )
            )
        qs = self.scope_contestants_to_url(qs)
        if self.request.method in permissions.SAFE_METHODS:
            qs = qs.select_related(
                "navigation_task__contest",
                "team__crew__member1",
                "team__crew__member2",
                "team__aeroplane",
                "team__club",
                "contestanttrack",
                "contestanttaskconfiguration",
            )
        return qs

    def get_serializer_context(self):
        context = super().get_serializer_context()
        # Only a task of the URL's contest; without one the serialiser's create answers 404
        navigation_task = self.url_navigation_task()
        if navigation_task is not None:
            context.update({"navigation_task": navigation_task})
        # Hidden gates and tracker device ids only in the organiser's own view (display.services.hidden_route_data).
        # On the top-level contestant route there is no task in the URL: the contest is the contestant's own.
        contest = getattr(navigation_task, "contest", None)
        if contest is None and self.kwargs.get("pk"):
            contestant = (
                Contestant.objects.select_related("navigation_task__contest").filter(pk=self.kwargs["pk"]).first()
            )
            contest = contestant.navigation_task.contest if contestant is not None else None
        context[ORGANISER_VIEW] = organiser_view_requested(self.request, contest)
        # One contestant's details (private, never cached by the CDN) keep the tracker device id for those who may
        # change the contest even without ?organiser_view: an edit form that does not ask for it sends its full PUT
        # back with the id it got, and must not clear the stored one.
        context[TRACKER_DEVICE_ID_FOR_MANAGERS] = getattr(self, "action", None) == "retrieve"
        return context

    def create(self, request, *args, **kwargs):
        serialiser = self.get_serializer(data=request.data)
        if serialiser.is_valid():
            navigation_task = serialiser.context.get("navigation_task")
            team = serialiser.validated_data.get("team")
            # Only a resolved Team instance can be capacity-checked here (the
            # flat ContestantSerialiser's team is a PrimaryKeyRelatedField, so
            # it always is one). ContestantNestedTeamSerialiser's team is a
            # nested TeamNestedSerialiser payload - still a plain dict at this
            # point, not yet resolved to a Team/Person - so that path runs its
            # own equivalent check once it has resolved a real instance, in
            # ContestantNestedTeamSerialiser.create() below.
            if navigation_task is not None and isinstance(team, Team):
                # select_for_update() on the contest row before checking, inside the same
                # transaction as the save below - matches the established pattern in
                # ContestantTrack.set_calculator_started (contestant_track.py). Without a
                # lock spanning read+write, two concurrent requests for the contest's last
                # slot can both read the pre-insert count, both pass
                # _assert_can_reserve_task_slot, and both save - exceeding the resolved
                # tier's contestant_limit.
                with transaction.atomic():
                    Contest.objects.select_for_update().get(pk=navigation_task.contest_id)
                    resolution = resolve_contest_access(navigation_task.contest)
                    _assert_can_reserve_task_slot(navigation_task, team, resolution)
                    serialiser.save()
            else:
                serialiser.save()
            # create_with_team used to bypass this override entirely (calling
            # super().create(), DRF's CreateModelMixin, which always returns 201) -
            # now that it's routed through here too (see create_with_team below),
            # preserve that 201 for it specifically, while the plain create action
            # keeps its pre-existing 200 (asserted by several other tests already).
            status_code = status.HTTP_201_CREATED if self.action == "create_with_team" else status.HTTP_200_OK
            return Response(serialiser.data, status=status_code)
        return Response(serialiser.errors, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=["post"])
    def create_with_team(self, request, *args, **kwargs):
        # self.create, not super().create: this class's own create() override
        # (above) is what runs the _assert_can_reserve_task_slot capacity check -
        # super().create() skips straight to DRF's default CreateModelMixin,
        # letting a contest at its pilot limit add unlimited contestants through
        # this action. self.get_serializer_class() still resolves correctly to
        # ContestantNestedTeamSerialiser since it keys off self.action
        # ("create_with_team"), not which method literally runs.
        return self.create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        partial = kwargs.pop("partial", False)
        serialiser = self.get_serializer(instance=instance, data=request.data, partial=partial)
        if serialiser.is_valid():
            # Use the existing instance's navigation_task rather than the
            # serializer context, which is only populated when this viewset is
            # reached via the nested .../navigationtasks/<pk>/contestants/ URL -
            # the instance's own navigation_task is always correct regardless
            # of which route (nested or the top-level /contestant/) was used.
            navigation_task = instance.navigation_task
            # Worked out under the contest's lock, from the flight as it is then (update_contestant_with_related_state)
            serialiser.context["before_save"] = _recalculate_finish_of_saved_flight
            team = serialiser.validated_data.get("team")
            # See the equivalent isinstance guard and locking rationale in create() above.
            if navigation_task is not None and isinstance(team, Team):
                with transaction.atomic():
                    Contest.objects.select_for_update().get(pk=navigation_task.contest_id)
                    resolution = resolve_contest_access(navigation_task.contest)
                    _assert_can_reserve_task_slot(navigation_task, team, resolution, current_contestant=instance)
                    serialiser.save()
            else:
                serialiser.save()
            return Response(serialiser.data)
        return Response(serialiser.errors, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["put", "patch"])
    def update_with_team(self, request, *args, **kwargs):
        # self.update, not super().update - same reasoning as create_with_team above.
        return self.update(request, *args, **kwargs)

    @extend_schema(
        responses={200: OpenApiTypes.OBJECT},
        description="Same payload as score_data, with the contestant's track/score version embedded in the "
        "path. The frontend already knows both versions from the navigation task's contestant list before "
        "it ever calls this, so it can always request the current version directly - the CDN then sees a "
        "distinct URL per version instead of long-caching one URL that silently goes stale when a finished "
        "contestant is rescored.",
    )
    @action(detail=True, methods=["get"], url_path=r"score_data/(?P<version>[^/]+)")
    def score_data_versioned(self, request, pk=None, version=None, **kwargs):
        return self.score_data(request, pk=pk, requested_version=version, **kwargs)

    @extend_schema(
        responses={200: OpenApiTypes.OBJECT},
        description="Return consolidated score data, including compiled task payload and administrative penalties, for the contestant score view.",
    )
    @action(detail=True, methods=["get"])
    def score_data(self, request, *args, requested_version: str = None, **kwargs):
        """
        Used by the front end to load initial data
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        is_finished = hasattr(contestant, "contestanttrack") and contestant.contestanttrack.calculator_finished
        # A caller could otherwise request an arbitrary/future version, have today's data
        # cached under that URL for a year, and get served that stale response once the
        # contestant's real version genuinely reaches it later - so the long-cache branch
        # below is only reachable when the path actually matches the canonical version.
        is_versioned = requested_version == score_data_version(contestant)
        if (
            not hasattr(contestant, "contestanttaskconfiguration")
            or not contestant.contestanttaskconfiguration.is_valid
        ):
            _compile_keeping_declaration(contestant)

        # ETag based on contestant's track and score versions.
        # track_version only bumps on (re)start. score_version bumps on admin edits.
        # Short-circuiting with 304 is therefore only safe when the flight is finished.
        etag = f'"{contestant.pk}-{score_data_version(contestant)}-scores"'
        if is_finished and request.META.get("HTTP_IF_NONE_MATCH") == etag:
            return Response(status=status.HTTP_304_NOT_MODIFIED)

        # One visibility decision for the cache version, the ETag and the body (see generate_score_data)
        response = Response(generate_score_data(contestant.pk, display_secrets=contestant.navigation_task.display_secrets))

        is_public = contestant.navigation_task.is_public and contestant.navigation_task.contest.is_public

        if not is_public:
            response["Cache-Control"] = "private, no-cache"
        elif is_finished and is_versioned:
            response["ETag"] = etag
            # Finished scores are static, and the URL embeds the version - a restart
            # (which bumps track_version/score_version) produces a URL the CDN has never
            # seen, so there's no stale entry to revalidate.
            # s-maxage=31536000: CDN caches for 1 year.
            # max-age=0: Browser always checks CDN (no disk cache).
            response["Cache-Control"] = "public, max-age=0, s-maxage=31536000, stale-while-revalidate=86400"
        elif is_finished:
            response["ETag"] = etag
            # Unversioned URL: its cache key can't change when track_version/score_version
            # does, so it must never be marked immutable - short cache only, relying on the
            # ETag above to correctly 304/refresh once the CDN revalidates with origin.
            response["Cache-Control"] = "public, max-age=0, s-maxage=60, stale-while-revalidate=600"
        else:
            # Live scores change frequently.
            # No ETag sent to avoid stale 304s from CDN.
            # s-maxage=10: CDN shields origin by caching for 10 seconds.
            response["Cache-Control"] = "public, max-age=0, s-maxage=10, must-revalidate"

        if is_public and "Vary" in response:
            del response["Vary"]

        return response

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="minute_index",
                type=OpenApiTypes.INT,
                location=OpenApiParameter.PATH,
                description="Minute index to inspect",
            ),
            OpenApiParameter(
                name="count",
                type=OpenApiTypes.INT,
                location=OpenApiParameter.QUERY,
                description="Number of contiguous one-minute slices to return. Must be between 1 and 60.",
            ),
        ],
        responses={200: OpenApiTypes.OBJECT},
        description="Same payload as slice, with the contestant's track version embedded in the path. The "
        "frontend already knows the current track_version from the navigation task's contestant list before "
        "it ever calls this, so it can always request the current version directly - the CDN then sees a "
        "distinct URL per version instead of long-caching one URL that silently goes stale when a "
        "contestant's calculator is restarted.",
    )
    @action(detail=True, methods=["get"], url_path=r"slice/(?P<minute_index>\d+)/(?P<version>[^/]+)")
    def slice_versioned(self, request, minute_index, version=None, **kwargs):
        return self.slice(request, minute_index, requested_version=version, **kwargs)

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="minute_index",
                type=OpenApiTypes.INT,
                location=OpenApiParameter.PATH,
                description="Minute index to inspect",
            ),
            OpenApiParameter(
                name="count",
                type=OpenApiTypes.INT,
                location=OpenApiParameter.QUERY,
                description="Number of contiguous one-minute slices to return. Must be between 1 and 60.",
            ),
        ],
        responses={200: OpenApiTypes.OBJECT},
        description="Return one or more cached minute-aligned telemetry slices for a contestant track.",
    )
    @action(detail=True, methods=["get"], url_path=r"slice/(?P<minute_index>\d+)")
    def slice(self, request, minute_index, requested_version: str = None, **kwargs):
        contestant = self.get_object()
        # A caller could otherwise request an arbitrary/future version, have today's data
        # cached under that URL for a year, and get served that stale response once the
        # contestant's real version genuinely reaches it later - so the long-cache branch
        # below is only reachable when the path actually matches the canonical version.
        is_versioned = requested_version == str(contestant.track_version)
        minute_index = int(minute_index)
        try:
            count = int(request.query_params.get("count", 1))
        except (TypeError, ValueError):
            return Response({"detail": "count must be an integer."}, status=status.HTTP_400_BAD_REQUEST)

        # Cap count to bound the time range scanned per request.
        if count < 1 or count > 60:
            return Response(
                {"detail": "count must be between 1 and 60."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Enforce alignment for multi-minute chunks to ensure CDN cache hit consistency.
        # e.g. If count=15, minute_index must be 0, 15, 30, 45...
        if count > 1 and minute_index % count != 0:
            return Response(
                {
                    "detail": f"Multi-minute slices must be aligned to the count. {minute_index} is not a multiple of {count}."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        start_window = datetime.datetime.fromtimestamp(minute_index * 60, tz=datetime.timezone.utc)
        end_window = start_window + datetime.timedelta(seconds=60 * count)
        now = datetime.datetime.now(datetime.timezone.utc)

        # 1. LIGHTWEIGHT CHECK: Only fetch the count to build the ETag.
        # This query is fast because it can be satisfied by a composite index.
        positions_qs = contestant.contestantreceivedposition_set.filter(time__gte=start_window, time__lt=end_window)
        current_count = positions_qs.count()

        # 2. Determine if this specific slice is truly immutable.
        # finished_by_time passing is NOT enough on its own: a calculator that is running behind real
        # time (it processes and stores positions late) is still appending to old slices, and the CDN
        # would keep an incomplete one for a year. Only trust the clock once the flight has been over
        # for SLICE_IMMUTABLE_GRACE_AFTER_FINISH, so a calculator that never finished does not leave
        # slices uncacheable forever.
        is_immutable = (hasattr(contestant, "contestanttrack") and contestant.contestanttrack.calculator_finished) or (
            contestant.finished_by_time is not None
            and contestant.finished_by_time < now - SLICE_IMMUTABLE_GRACE_AFTER_FINISH
        )

        # 3. Create a sensitive ETag including the count of positions.
        # If a new point is appended, the ETag breaks, making it safe to
        # allow 304 short-circuiting even for live slices.
        etag = f'"{contestant.pk}-{contestant.track_version}-{minute_index}-cnt{current_count}"'

        if request.META.get("HTTP_IF_NONE_MATCH") == etag:
            return Response(status=status.HTTP_304_NOT_MODIFIED)

        # 4. HEAVY LIFTING: Only runs if the cache is stale or missing.
        positions_list = list(
            positions_qs.values(
                "time", "latitude", "longitude", "speed", "course", "altitude", "progress", "interpolated"
            )
        )

        response = Response(positions_list)
        response["ETag"] = etag

        is_public = contestant.navigation_task.is_public and contestant.navigation_task.contest.is_public
        if not is_public:
            # Private telemetry must never reach the shared CDN cache.
            response["Cache-Control"] = "private, no-cache"
        elif is_immutable and current_count > 0 and is_versioned:
            # ONLY cache for 1 year if it's immutable, we actually have data, AND the URL
            # embeds track_version - a restart bumps that version, producing a URL the CDN
            # has never seen, so there's no stale entry to revalidate.
            # If current_count is 0, someone might have requested a slice before the flight started.
            response["Cache-Control"] = "public, max-age=120, s-maxage=31536000, stale-while-revalidate=86400"
        elif is_immutable and current_count > 0:
            # Unversioned URL: its cache key can't change when track_version does, so it
            # must never be marked immutable - short cache only, relying on the ETag above
            # to correctly 304/refresh once the CDN revalidates with origin.
            response["Cache-Control"] = "public, max-age=60, s-maxage=60, stale-while-revalidate=600"
        else:
            # If the flight is ongoing, or the slice is empty, use short-term caching.
            response["Cache-Control"] = "public, max-age=5, s-maxage=10, must-revalidate"

        if is_public and "Vary" in response:
            # Remove Vary: Cookie for public responses to allow Google Cloud CDN caching
            # even when SessionAuthentication is active.
            del response["Vary"]

        return response

    @action(detail=True, methods=["get"])
    def paginated_track_data(self, request, *args, **kwargs):
        contestant: Contestant = (
            self.get_object()
        )  # This is important, this is where the object permissions are checked
        position_data = contestant.get_track()
        pagination = MyCursorPagination()
        page = pagination.paginate_queryset(
            position_data.values(
                "time", "latitude", "longitude", "speed", "course", "altitude", "progress", "interpolated"
            ),
            request,
        )
        if page is not None:
            if len(page):
                page[-1]["progress"] = contestant.calculate_progress(page[-1]["time"], ignore_finished=True)
            result = pagination.get_paginated_response(page)
            response = Response(result.data)
            if (
                pagination.get_next_link() is None
                and hasattr(contestant, "contestanttrack")
                and not contestant.contestanttrack.calculator_finished
            ):
                add_never_cache_headers(response)
            else:
                patch_response_headers(response, 60 * 60 * 24 * 31)
        else:
            # Manually serialize the positions to avoid PositionSerialiser overhead
            positions = position_data.values(
                "time", "latitude", "longitude", "speed", "course", "altitude", "progress", "interpolated"
            )
            if len(positions):
                positions = list(positions)
                positions[-1]["progress"] = contestant.calculate_progress(positions[-1]["time"], ignore_finished=True)
            response = Response(positions)

        return response

    def _stream_track_json(self, ct, position_queryset):
        encoder = DjangoJSONEncoder()
        yield (
            '{"id":'
            + json.dumps(ct.id)
            + ',"score":'
            + json.dumps(float(ct.score))
            + ',"current_state":'
            + json.dumps(ct.current_state)
            + ',"current_leg":'
            + json.dumps(ct.current_leg)
            + ',"last_gate":'
            + json.dumps(ct.last_gate)
            + ',"last_gate_time_offset":'
            + json.dumps(ct.last_gate_time_offset)
            + ',"passed_starting_gate":'
            + json.dumps(ct.passed_starting_gate)
            + ',"passed_finish_gate":'
            + json.dumps(ct.passed_finish_gate)
            + ',"calculator_finished":'
            + json.dumps(ct.calculator_finished)
            + ',"calculator_started":'
            + json.dumps(ct.calculator_started)
            + ',"contestant":'
            + json.dumps(ct.contestant_id)
            + ',"track":['
        )

        first = True
        for pos in position_queryset.iterator():
            if not first:
                yield ","
            yield encoder.encode(pos)
            first = False
        yield "]}"

    def _stream_positions_json(self, position_queryset, contestant):
        encoder = DjangoJSONEncoder()
        yield "["

        first = True
        pending_pos = None
        for pos in position_queryset.iterator():
            if pending_pos:
                if not first:
                    yield ","
                yield encoder.encode(pending_pos)
                first = False
            pending_pos = pos

        if pending_pos:
            if not first:
                yield ","
            pending_pos["progress"] = contestant.calculate_progress(pending_pos["time"], ignore_finished=True)
            yield encoder.encode(pending_pos)

        yield "]"

    @extend_schema(
        responses={200: OpenApiTypes.OBJECT},
        description="Alias for score_data that returns the contestant score payload expected by the score view.",
    )
    @action(detail=True, methods=["get"])
    def score(self, request, pk=None, **kwargs):
        """
        Returns the score for the contestant. This is a wrapper around score_data.
        """
        return self.score_data(request, pk=pk, **kwargs)

    @extend_schema(
        responses={200: OpenApiTypes.OBJECT},
        description="Same payload as track, with the contestant's track version embedded in the path. The "
        "frontend already knows the current track_version from the navigation task's contestant list before "
        "it ever calls this, so it can always request the current version directly - the CDN then sees a "
        "distinct URL per version instead of long-caching one URL that silently goes stale when a "
        "contestant's calculator is restarted.",
    )
    @action(detail=True, methods=["get"], url_path=r"track/(?P<version>[^/]+)")
    def track_versioned(self, request, pk=None, version=None, **kwargs):
        return self.track(request, pk=pk, requested_version=version, **kwargs)

    @action(detail=True, methods=["get"])
    def track(self, request, pk=None, requested_version: str = None, **kwargs):
        """
        Returns the GPS track for the contestant
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        # A caller could otherwise request an arbitrary/future version, have today's data
        # cached under that URL for a year, and get served that stale response once the
        # contestant's real version genuinely reaches it later - so the long-cache branch
        # below is only reachable when the path actually matches the canonical version.
        is_versioned = requested_version == str(contestant.track_version)
        ct = contestant.contestanttrack

        position_data = contestant.get_track()
        positions_qs = position_data.values(
            "time", "latitude", "longitude", "speed", "course", "altitude", "progress", "interpolated"
        )

        response = StreamingHttpResponse(self._stream_track_json(ct, positions_qs), content_type="application/json")

        is_finished = ct.calculator_finished
        is_public = contestant.navigation_task.is_public and contestant.navigation_task.contest.is_public

        # ETag based on contestant's track version.
        # track_version only bumps on (re)start. Short-circuiting with 304 is
        # therefore only safe when the flight is finished.
        etag = f'"{contestant.pk}-{contestant.track_version}-track"'
        if is_finished and request.META.get("HTTP_IF_NONE_MATCH") == etag:
            return Response(status=status.HTTP_304_NOT_MODIFIED)

        if not is_public:
            response["Cache-Control"] = "private, no-cache"
        elif is_finished and is_versioned:
            response["ETag"] = etag
            # Finished tracks are static, and the URL embeds the version - a restart (which
            # bumps track_version) produces a URL the CDN has never seen, so there's no
            # stale entry to revalidate.
            response["Cache-Control"] = "public, max-age=0, s-maxage=31536000, stale-while-revalidate=86400"
        elif is_finished:
            response["ETag"] = etag
            # Unversioned URL: its cache key can't change when track_version does, so it
            # must never be marked immutable - short cache only, relying on the ETag above
            # to correctly 304/refresh once the CDN revalidates with origin.
            response["Cache-Control"] = "public, max-age=0, s-maxage=60, stale-while-revalidate=600"
        else:
            # Live tracks change as the flight progresses.
            # No ETag sent to avoid stale 304s from CDN.
            # s-maxage=10: CDN shields origin by caching for 10 seconds.
            response["Cache-Control"] = "public, max-age=0, s-maxage=10, must-revalidate"

        if is_public and "Vary" in response:
            del response["Vary"]

        return response

    @extend_schema(
        responses={
            200: inline_serializer(
                name="CompiledEvidenceResponse",
                fields={
                    "observation_photos": serializers.ListField(child=serializers.DictField(), required=True),
                    "observation_judging_mode": serializers.CharField(allow_null=True),
                    "manual_adjudication_categories": serializers.ListField(child=serializers.CharField()),
                    "hidden_gate_names": serializers.ListField(child=serializers.CharField()),
                    "unknown_leg_names": serializers.ListField(child=serializers.CharField()),
                },
            )
        },
        description="Return organizer-facing compiled evidence metadata derived from the contestant's effective route payload.",
    )
    @action(detail=True, methods=["get"])
    def compiled_evidence(self, request, pk=None, **kwargs):
        """Return organizer-facing compiled evidence metadata for the contestant."""
        contestant = self.get_object()
        from display.services.contestant_task_compiler import ContestantTaskCompiler

        declaration_payload = {}
        if hasattr(contestant, "contestanttaskconfiguration"):
            declaration_payload = contestant.contestanttaskconfiguration.declaration_payload or {}
        refreshed = ContestantTaskCompiler(contestant).compile(declaration_payload=declaration_payload, force=False)
        payload = refreshed.compiled_effective_route_payload or {}
        if payload and not contestant.navigation_task.user_has_change_permissions(request.user):
            # Organiser-facing: anybody else (a public task) gets nothing of the hidden gates or the private photos
            payload = public_compiled_payload(payload, contestant_hidden_names(contestant), contestant.navigation_task)
        if payload:
            return Response(
                {
                    "observation_photos": [
                        {
                            **item,
                            "evidence_category": "observation",
                        }
                        for item in payload.get("observation_photos", [])
                    ],
                    "observation_judging_mode": payload.get("observation_judging_mode"),
                    "manual_adjudication_categories": payload.get("manual_adjudication_categories", []),
                    "hidden_gate_names": payload.get("hidden_gate_names", []),
                    "unknown_leg_names": payload.get("unknown_leg_names", []),
                    "compiled_auxiliary_paths": payload.get("compiled_auxiliary_paths", {}),
                }
            )
        return Response(
            {
                "observation_photos": [],
                "observation_judging_mode": None,
                "manual_adjudication_categories": [],
                "hidden_gate_names": [],
                "unknown_leg_names": [],
                "compiled_auxiliary_paths": {},
            }
        )

    @action(detail=True, methods=["post"])
    def gpx_track(self, request, pk=None, **kwargs):
        """
        Consumes a FC GPX file that contains the GPS track of a contestant, either as a multipart
        file field ``track_file`` or (legacy) a JSON body with base64 ``track_file``. Mirrors the classic
        upload_gpx_track_for_contesant view's guards: refuses while the calculator is running,
        and validates the GPX content itself (not just its base64 encoding) before wiping the
        existing track. Answers 201 with ``{}``, or, when the import will leave points of the file out
        (see playback_tools.playback.GpxPointsSummary), with ``warning`` (plain words for the organiser)
        and the counts in ``left_out_points``.
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        if is_calculator_running(contestant.pk):
            return Response(
                {"detail": "Calculator is running, terminate it or wait until it is terminated."},
                status=status.HTTP_409_CONFLICT,
            )
        # Validate (via GpxTrackSerialiser - presence + valid base64) before wiping the
        # existing track: reset_track_and_score() used to run unconditionally first, so a
        # missing or malformed upload destroyed the contestant's positions/score log and
        # returned a 400 with nothing to replace them.
        # Refuse an oversized multipart body before Django parses it (and spools it to a temporary file). The
        # Content-Length check rejects honest clients at once; the upload handler stops reading a body without
        # one (chunked) as soon as it passes the limit.
        if request.content_type.startswith("multipart/"):
            declared_length = int(request.META.get("CONTENT_LENGTH") or 0)
            if declared_length > MAX_GPX_UPLOAD_BYTES:
                raise drf_exceptions.ValidationError({"track_file": GPX_TOO_LARGE_MESSAGE})
            size_limit = _MaxSizeUploadHandler(request._request, limit=MAX_GPX_UPLOAD_BYTES)
            request._request.upload_handlers.insert(0, size_limit)
        else:
            size_limit = None
        uploaded_file = request.FILES.get("track_file")
        if size_limit is not None and size_limit.exceeded:
            raise drf_exceptions.ValidationError({"track_file": GPX_TOO_LARGE_MESSAGE})
        if uploaded_file is not None:
            # Multipart upload: file parts are not subject to DATA_UPLOAD_MAX_MEMORY_SIZE.
            if uploaded_file.size > MAX_GPX_UPLOAD_BYTES:
                raise drf_exceptions.ValidationError(
                    {"track_file": GPX_TOO_LARGE_MESSAGE}
                )
            try:
                decoded_track_file = uploaded_file.read().decode("utf-8")
            except UnicodeDecodeError:
                raise drf_exceptions.ValidationError({"track_file": "The GPX file must be UTF-8 encoded text."})
        else:
            # Legacy form: JSON body with a base64 encoded file (kept for existing external clients).
            serialiser = self.get_serializer(data=request.data)
            serialiser.is_valid(raise_exception=True)
            track_file = serialiser.validated_data["track_file"]
            decoded_track_file = base64.decodebytes(bytes(track_file, "utf-8")).decode("utf-8")
        try:
            gpx = validate_gpx_file(decoded_track_file)
        except Exception as e:
            raise drf_exceptions.ValidationError(str(e))
        # The import runs in the background, but which points it leaves out (a second interleaved track, impossible
        # speeds, invalid coordinates) depends on the file alone, so the organiser is told here, with the upload's answer.
        summary = summarise_gpx_points(gpx)
        contestant.reset_track_and_score()
        import_gpx_track.apply_async((contestant.pk, decoded_track_file))
        if not summary.left_out:
            return Response({}, status=status.HTTP_201_CREATED)
        return Response(
            {"warning": summary.message(), "left_out_points": summary.as_dict()}, status=status.HTTP_201_CREATED
        )

    @action(detail=True, methods=["post"])
    def terminate(self, request, pk=None, **kwargs):
        """
        Request termination of the contestant's calculator. Blocks until termination is
        confirmed or the request times out.
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        try:
            contestant.blocking_request_calculator_termination()
        except TimeoutError:
            return Response(
                {"detail": "Calculator termination requested, but not stopped in time."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response({"detail": "Calculator terminated successfully."})

    @action(detail=True, methods=["post"])
    def restart(self, request, pk=None, **kwargs):
        """
        Terminates the contestant's calculator, resets the track/score, and re-arms it to start
        again on the next received position.
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        try:
            contestant.blocking_request_calculator_termination()
        except TimeoutError:
            # Do not reset/restart while the old calculator may still be running - that would
            # race a second ContestantProcessor against it (see GH #29). Let the caller retry
            # once it has actually stopped.
            return Response(
                {
                    "detail": "Calculator termination requested, but it did not stop in time. "
                    "Please try restarting again shortly."
                },
                status=status.HTTP_409_CONFLICT,
            )
        contestant.reset_track_and_score()
        cancel_termination_request(contestant.pk)
        return Response(
            {"detail": "Calculator should have been restarted. It may take a few minutes for it to come back to life."}
        )

    @action(detail=True, methods=["post"])
    def reset(self, request, pk=None, **kwargs):
        """
        Same cleanup as restart (terminates the calculator, clears the track/score/results-
        service state) but deliberately leaves termination in effect afterwards, so no new
        calculation starts on the next received position. Use this to clear a contestant's
        flight/data without immediately reopening it for tracking - call restart separately
        when ready to try again.
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        try:
            contestant.blocking_request_calculator_termination()
        except TimeoutError:
            return Response(
                {
                    "detail": "Calculator termination requested, but it did not stop in time. "
                    "Please try resetting again shortly."
                },
                status=status.HTTP_409_CONFLICT,
            )
        contestant.reset_track_and_score()
        return Response(
            {"detail": "Contestant reset. No new calculation will start until the calculator is explicitly restarted."}
        )

    @action(detail=True, methods=["post"])
    def recalculate_track(self, request, pk=None, **kwargs):
        """
        Scores the flight again (playback_tools.playback.recalculate_live_contestant, on Celery) from its uploaded track
        or, without one, from its track loaded again from the tracker. Refused, with nothing changed, when that source has
        no positions for the flight; nothing is deleted here either way (the calculator replaces the stored positions
        when it starts with the new ones).
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        if is_calculator_running(contestant.pk):
            return Response(
                {"detail": "Calculator is running, terminate it or wait until it is terminated."},
                status=status.HTTP_409_CONFLICT,
            )
        refusal = self._refusal_without_positions(contestant)
        if refusal is not None:
            return refusal
        recalculate_contestant_keeping_stored_positions.apply_async((contestant.pk,))
        return Response({"detail": self._queued_message(contestant)})

    @staticmethod
    def _queued_message(contestant) -> str:
        source = "its uploaded track" if has_uploaded_track(contestant) else "its track loaded again from the tracker"
        return f"Recalculation queued: the flight is scored again from {source} when a worker takes it."

    @staticmethod
    def _refusal_without_positions(contestant) -> Optional[Response]:
        """
        "Recalculate live track" replays the uploaded track or, without one, the tracker's positions in the flight's
        window. None when there are positions to replay, otherwise the refusal (nothing has been changed).
        """
        if has_uploaded_track(contestant):
            if contestant.contestantuploadedtrack.track:
                return None
            return Response(
                {"detail": "The uploaded track of this flight has no positions. Nothing was changed."},
                status=status.HTTP_409_CONFLICT,
            )
        try:
            positions = tracker_track(contestant)
        except Exception:
            # TraccarRequestFailed (an error status) or no connection at all
            logger.exception(f"{contestant}: Could not load the track from the tracker")
            return Response(
                {"detail": "The track could not be loaded from the tracker. Nothing was changed; try again later."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        if positions:
            return None
        return Response(
            {
                "detail": "The tracker has no positions for this flight in its tracking window, and it has no uploaded "
                "track. Nothing was changed."
            },
            status=status.HTTP_409_CONFLICT,
        )

    def _assert_contestant_in_url_scope(self, contestant) -> None:
        """
        After the crew/manager check of the photo observation actions (which look the contestant up by its own pk, for the
        app's top-level route): on a nested route the contestant must also be of the URL's task and contest, 404 otherwise.
        Checked after the authorisation, so somebody who may not act on the contestant gets the same 403 either way.
        """
        if not self.scope_contestants_to_url(Contestant.objects.filter(pk=contestant.pk)).exists():
            raise Http404("No such contestant in this navigation task")

    @staticmethod
    def _is_crew_member(user, contestant) -> bool:
        email = (user.email or "").lower()
        crew = contestant.team.crew
        members = [crew.member1, crew.member2]
        return bool(email) and any(m is not None and (m.email or "").lower() == email for m in members)

    @extend_schema(
        request=PhotoObservationRegistrationSerialiser,
        responses={200: PhotoObservationSerialiser(many=True), 201: PhotoObservationSerialiser},
    )
    @action(detail=True, methods=["get", "post"])
    def photo_observations(self, request, pk=None, **kwargs):
        """
        GET lists the contestant's registered photo observations with their scoring result (public for public
        tasks). POST registers an observation from the app: the crew taps the button for a photo and sends the
        photo id, the time and their position at that moment. The observation is scored by projecting the
        position and the photo onto the track and converting the distance between them to millimetres on the
        printed map. Only the crew of the contestant, or a contest manager, may register.
        """
        if request.method == "GET":
            contestant = self.get_object()  # object permissions are checked here
            observations = contestant.photo_observations.all()
            if judging_is_hidden(contestant) and not request.user.has_perm(
                "display.change_contest", contestant.navigation_task.contest
            ):
                return Response(self._crew_observation_data(contestant, observations, many=True))
            data = PhotoObservationSerialiser(observations, many=True).data
            # Without the answer while the task hides secrets, except in the organiser's view
            # (display.services.hidden_route_data)
            if not organiser_view_requested(request, contestant.navigation_task.contest):
                data = public_photo_observations(data, contestant.navigation_task)
            return Response(data)

        contestant = get_object_or_404(
            Contestant.objects.select_related("navigation_task__contest", "team__crew__member1", "team__crew__member2"),
            pk=pk,
        )
        is_manager = request.user.has_perm("display.change_contest", contestant.navigation_task.contest)
        if not (is_manager or self._is_crew_member(request.user, contestant)):
            raise drf_exceptions.PermissionDenied("You can only register observations for your own flight")
        self._assert_contestant_in_url_scope(contestant)
        serialiser = PhotoObservationRegistrationSerialiser(data=request.data)
        serialiser.is_valid(raise_exception=True)
        try:
            if not is_manager:
                check_crew_may_register(
                    contestant,
                    request.user,
                    serialiser.validated_data["time"],
                )
            observation, changed = register_photo_observation(contestant, **serialiser.validated_data)
        except ObservationRegistrationDisabled as e:
            raise drf_exceptions.PermissionDenied(str(e))
        except NotCurrentlyTracked as e:
            return Response({"detail": str(e)}, status=status.HTTP_409_CONFLICT)
        except PositionNotAvailable as e:
            return Response({"detail": str(e)}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        except PhotoObservationError as e:
            raise ValidationError({"detail": str(e)})
        if not is_manager and judging_is_hidden(contestant):
            data = self._crew_observation_data(contestant, observation)
        elif not is_manager:
            data = public_photo_observation(PhotoObservationSerialiser(observation).data, contestant.navigation_task)
        else:
            data = PhotoObservationSerialiser(observation).data
        return Response(data, status=status.HTTP_201_CREATED if changed else status.HTTP_200_OK)

    @staticmethod
    def _photo_numbers(contestant) -> dict[int, str]:
        """The photos' numbers, their place in the flight order (see ordered_observation_photos)."""
        ordered = ordered_observation_photos(contestant, get_contestant_observation_photos(contestant))
        return {photo.pk: str(number) for number, photo in enumerate(ordered, start=1)}

    def _crew_observation_data(self, contestant, observations, many=False):
        """What the crew sees of its registrations, the photos by number: their names could give away the route's order."""
        data = PhotoObservationCrewSerialiser(observations, many=many).data
        numbers = self._photo_numbers(contestant)
        for item in data if many else [data]:
            item["photo_name"] = numbers.get(item["photo"], item["photo_name"])
        return data

    @action(detail=True, methods=["get"], url_path="observation_photos")
    def observation_photos(self, request, pk=None, **kwargs):
        """
        What the app needs to let the crew register photo observations: the photos to choose from (id, name, image),
        which of them are marked so far (without any scoring information) and whether registering is possible right now.

        Unlike the task's photos endpoint (which needs view or change permission on the contest unless the task is
        public) this is open to the crew of the contestant, so it also works when the task or contest is private. It
        does not return the photo coordinates: those are the answer.
        """
        if not request.user.is_authenticated:
            raise drf_exceptions.NotAuthenticated()
        contestant = get_object_or_404(
            Contestant.objects.select_related("navigation_task__contest", "team__crew__member1", "team__crew__member2"),
            pk=pk,
        )
        is_manager = request.user.has_perm("display.change_contest", contestant.navigation_task.contest)
        if not (is_manager or self._is_crew_member(request.user, contestant)):
            raise drf_exceptions.PermissionDenied("You can only see the observation photos of your own flight")
        self._assert_contestant_in_url_scope(contestant)
        enabled = contestant.navigation_task.allow_observation_registration
        photos = []
        numbers = {}
        if enabled:
            # Named by their place in the order the flight order prints them in (see ordered_observation_photos), so the
            # crew finds the photo of the flight order here: the real names could give away the order of the route.
            ordered = ordered_observation_photos(contestant, get_contestant_observation_photos(contestant))
            numbers = self._photo_numbers(contestant)
            photos = [
                {
                    "id": photo.pk,
                    "name": numbers[photo.pk],
                    "number": number,
                    "file": request.build_absolute_uri(photo.file.url) if photo.file else None,
                }
                for number, photo in enumerate(ordered, start=1)
            ]
        return Response(
            {
                "enabled": enabled,
                "may_register": enabled and is_tracked_now(contestant),
                "photos": photos,
                # After this nothing can be registered, changed or cancelled (the tracking window plus a few minutes).
                "registration_closes_at": registration_closes_at(contestant),
                "registration_grace_minutes": int(get_registration_grace_period().total_seconds() // 60),
                # Only which photos are marked and when: no score, error or projection, the crew gets no feedback.
                "observations": [
                    {"id": o.pk, "photo": o.photo_id, "photo_name": numbers.get(o.photo_id, o.photo_name), "time": o.time}
                    for o in contestant.photo_observations.all()
                ],
            }
        )

    @action(
        detail=True,
        methods=["delete"],
        url_path="photo_observations/(?P<observation_id>\\d+)",
    )
    def delete_photo_observation(self, request, pk=None, observation_id=None, **kwargs):
        """
        Removes a registered photo observation and reverses its score: contest managers always, the crew of the
        flight while they are tracking it (so they can cancel and mark again). The photo then counts as not marked.
        """
        contestant = get_object_or_404(
            Contestant.objects.select_related("navigation_task__contest", "team__crew__member1", "team__crew__member2"),
            pk=pk,
        )
        is_manager = request.user.has_perm("display.change_contest", contestant.navigation_task.contest)
        if is_manager or self._is_crew_member(request.user, contestant):
            # Only for those who may act on the flight, so that the others get the same 403 either way
            self._assert_contestant_in_url_scope(contestant)
        if not is_manager:
            if not self._is_crew_member(request.user, contestant):
                raise drf_exceptions.PermissionDenied("You can only cancel observations of your own flight")
            try:
                check_crew_may_modify(contestant, request.user)
            except ObservationRegistrationDisabled as e:
                raise drf_exceptions.PermissionDenied(str(e))
            except NotCurrentlyTracked as e:
                return Response({"detail": str(e)}, status=status.HTTP_409_CONFLICT)
        observation = get_object_or_404(contestant.photo_observations, pk=observation_id)
        delete_photo_observation(observation)
        if not is_manager:
            # Cancelling during the grace period must not undo the miss the photo would otherwise be.
            finalize_if_flight_over(contestant)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def clear_declaration(self, request, pk=None, **kwargs):
        """
        Wipes a contestant's declared predicted times and un-locks its schedule (see
        Contestant.schedule_locked / ABSOLUTE_TIME_DECLARATION_SUBTYPES), so the organizer can
        move takeoff/finish time again and re-declare afterward. This is the only way to move a
        schedule-locked contestant's timing once Contestant.clean()'s window guard is rejecting
        the edit because a declared time would fall outside the new window.
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        if hasattr(contestant, "contestanttaskconfiguration"):
            contestant.contestanttaskconfiguration.clear_declaration()
        if contestant.schedule_locked:
            contestant.schedule_locked = False
            contestant.save(update_fields=["schedule_locked"])
        return Response(ContestantSerialiser(contestant, context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def recalculate_with_start_time(self, request, pk=None, **kwargs):
        """
        Replaces the contestant with a new one sharing the same team/positions/uploaded track,
        but a new starting-point time (and therefore new takeoff/tracker-start/finished-by
        times derived from it) - the contestant_number unique-per-task constraint means this
        can't be done as a simple in-place update. All current scores are discarded and the
        new contestant is recalculated from its uploaded track or, without one, from the flight's
        own stored positions (moved to it); the tracker is not asked. Refused with nothing changed
        when there are none. Returns the new contestant (its pk differs from the one this action
        was called on).
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        serialiser = self.get_serializer(data=request.data)
        serialiser.is_valid(raise_exception=True)
        starting_point_time = serialiser.validated_data["starting_point_time"]
        navigation_task = contestant.navigation_task
        # The flight's own minutes from take-off to the starting point (the task's are only the default of new flights)
        minutes_to_starting_point = contestant.minutes_to_starting_point
        current_starting_point_time = contestant.takeoff_time + datetime.timedelta(minutes=minutes_to_starting_point)

        unchanged = abs(starting_point_time - current_starting_point_time) < UNCHANGED_STARTING_POINT_TOLERANCE
        if unchanged:
            # The time the dialog opened with, sent back unchanged: only score the flight again, in its own window
            takeoff_time = contestant.takeoff_time
            tracker_start_time = contestant.tracker_start_time
            finished_by_time = contestant.finished_by_time
        else:
            takeoff_time = starting_point_time - datetime.timedelta(minutes=minutes_to_starting_point)
            tracker_start_time = takeoff_time - datetime.timedelta(minutes=10)
            # Whole seconds, rounded up as every finish is (display.services.tracking_window): the duration comes from
            # gate times
            finished_by_time = tracking_window.whole_seconds_up(starting_point_time + contestant.flight_duration)

        # Replayed from the uploaded track or, without one, the flight's own stored positions (moved to the replacement):
        # refused, before anything is changed, when there are none
        if has_uploaded_track(contestant):
            has_positions = bool(contestant.contestantuploadedtrack.track)
        else:
            has_positions = contestant.contestantreceivedposition_set.filter(interpolated=False).exists()
        if not has_positions:
            return Response(
                {
                    "detail": "This flight has no stored positions and no uploaded track to recalculate from. "
                    "Nothing was changed."
                },
                status=status.HTTP_409_CONFLICT,
            )

        with transaction.atomic():
            original_number = contestant.contestant_number
            # Use a temporary contestant number to avoid unique constraint violation
            temp_number = (
                navigation_task.contestant_set.aggregate(Max("contestant_number"))["contestant_number__max"] or 0
            ) + 100

            new_contestant = Contestant.objects.create(
                team=contestant.team,
                navigation_task=navigation_task,
                contestant_number=temp_number,
                adaptive_start=contestant.adaptive_start,
                takeoff_time=takeoff_time,
                tracker_start_time=tracker_start_time,
                finished_by_time=finished_by_time,
                minutes_to_starting_point=minutes_to_starting_point,
                air_speed=contestant.air_speed,
                wind_speed=contestant.wind_speed,
                wind_direction=contestant.wind_direction,
                tracking_service=contestant.tracking_service,
                tracking_device=contestant.tracking_device,
                tracker_device_id=contestant.tracker_device_id,
                competition_class_longform=contestant.competition_class_longform,
                competition_class_shortform=contestant.competition_class_shortform,
                schedule_locked=contestant.schedule_locked,
                flight_mode=contestant.flight_mode,
                has_been_tracked_by_simulator=contestant.has_been_tracked_by_simulator,
                self_registered=contestant.self_registered,
                blocked_positions_at=contestant.blocked_positions_at,
                mock_positions_at=contestant.mock_positions_at,
                is_test_flight=contestant.is_test_flight,
                # Absolute gate times hold only while the flight keeps its times
                predefined_gate_times=contestant.predefined_gate_times if unchanged else None,
            )
            ContestantReceivedPosition.objects.filter(contestant=contestant).update(contestant=new_contestant)
            try:
                uploaded_track = contestant.contestantuploadedtrack
                uploaded_track.contestant = new_contestant
                uploaded_track.save()
            except ObjectDoesNotExist:
                pass
            new_contestant.track_version = contestant.track_version
            new_contestant.save(update_fields=["track_version"])

            ws = WebsocketFacade()
            ws.transmit_delete_contestant(contestant)

            contestant.delete()

            new_contestant.contestant_number = original_number
            new_contestant.save(update_fields=["contestant_number"])

            transaction.on_commit(lambda: ws.transmit_contestant(new_contestant))
            transaction.on_commit(lambda: recalculate_existing_positions.delay(new_contestant.pk))

        response_serialiser = ContestantNestedTeamSerialiserWithContestantTrack(new_contestant, context={"request": request})
        return Response(response_serialiser.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def apply_quarantine_penalty(self, request, pk=None, **kwargs):
        """
        Applies an administrative penalty (quarantine breach, fuel-check breach, ignored task
        instructions, or observation/map evidence issue) to the contestant.
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        serialiser = self.get_serializer(data=request.data)
        serialiser.is_valid(raise_exception=True)
        category = serialiser.validated_data["category"]
        category_config = ADMINISTRATIVE_PENALTY_CATEGORIES[category]
        reason = serialiser.validated_data["reason"].strip() or category_config["default_reason"]
        if serialiser.validated_data.get("percentage") is not None and not scoring_parameters(
            contestant.navigation_task
        ).is_quality:
            raise ValidationError(
                {"percentage": ["A percentage penalty needs a task with a normalised (quality) task score."]}
            )

        entry = AdministrativePenaltyService.apply_contestant_penalty(
            contestant=contestant,
            points=serialiser.validated_data["points"],
            reason=reason,
            gate=category_config["gate"],
            category=category_config["category"],
            actor=request.user,
            percentage=serialiser.validated_data.get("percentage"),
        )
        return Response(ScoreLogEntrySerialiser(entry).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path=r"score_log_entries/(?P<entry_pk>\d+)/remove")
    def remove_score_log_entry(self, request, pk=None, entry_pk=None, **kwargs):
        """
        Deletes a specific score log entry (e.g. an administrative penalty or gate score) and
        reverses its effect on the contestant's score and gate bookkeeping.

        POST rather than DELETE: ContestantNavigationTaskContestPermissions.has_object_permission
        maps DELETE requests to the "delete_contest" guardian permission (reserved for deleting
        the whole contest), whereas this action - like terminate/restart/reset/recalculate_track
        above - is authorized the same way the classic delete_score_item view was, via
        "change_contest".
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        entry = get_object_or_404(ScoreLogEntry, pk=entry_pk, contestant=contestant)
        AdministrativePenaltyService.remove_score_log_entry(entry)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["get"])
    def gate_times(self, request, pk=None, **kwargs):
        """
        Returns the planned/actual gate times, score log entries, and administrative-penalty
        metadata needed to render the contestant's gate-times management page.
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        rendered_waypoints = get_effective_route_waypoints(
            contestant.navigation_task,
            contestant=contestant,
            include_contestant_declarations=True,
        )
        # Everything for those who may change the contest; for anybody else (a public task) nothing of the gates the
        # task keeps hidden (display.services.hidden_route_data)
        organiser = contestant.navigation_task.user_has_change_permissions(request.user)
        hidden = set() if organiser else contestant_hidden_names(contestant)
        if hidden:
            # Legs rebuilt between the visible gates, dummy points kept (display.services.hidden_route_data)
            rendered_waypoints, _ = visible_route_waypoints(rendered_waypoints, hidden)
        distances = {waypoint.name: waypoint.distance_previous / 1852 for waypoint in rendered_waypoints}
        log: dict[str, list] = {}
        task_type = stored_task_type(contestant.navigation_task)
        for item in contestant.scorelogentry_set.all().order_by("time"):
            # A measure (2.A3 V, 2.A4 S) is not points: "V +1", "S = 62.4 kt"
            measure = measure_text(task_type, item.score_type, item.points)
            # Without a photo observation's error for anybody else while the task hides secrets
            message = (
                item.message
                if organiser
                else public_observation_text(item.gate, item.message, contestant.navigation_task)
            )
            log.setdefault(item.gate, []).append(
                {
                    "pk": item.pk,
                    "text": f"{measure} {message}" if measure else f"{item.points} points {message}",
                    "points": item.points,
                    "score_kind": item.score_kind,
                    "score_type": item.score_type,
                }
            )
        actual_times = {item.gate: item.time for item in contestant.actualgatetime_set.all() if item.gate not in hidden}
        scoring = scoring_parameters(contestant.navigation_task)
        planned_times = {gate: value for gate, value in contestant.gate_times.items() if gate not in hidden}
        log = {gate: entries for gate, entries in log.items() if gate not in hidden}
        can_apply_quarantine_penalty = "change_contest" in get_user_perms(
            request.user, contestant.navigation_task.contest
        )
        compiled_fuel_review = None
        if hasattr(contestant, "contestanttaskconfiguration"):
            payload = contestant.contestanttaskconfiguration.compiled_effective_route_payload or {}
            fuel_metadata = payload.get("fuel_metadata") or {}
            duration_review = payload.get("duration_review") or {}
            declared_endurance_minutes = fuel_metadata.get("declared_endurance_minutes")
            if declared_endurance_minutes is not None:
                compiled_fuel_review = {
                    "declared_endurance_minutes": declared_endurance_minutes,
                    "fuel_deadline": contestant.takeoff_time
                    + datetime.timedelta(minutes=int(declared_endurance_minutes)),
                }
            elif duration_review.get("duration_residual_fuel_required"):
                compiled_fuel_review = {"duration_residual_fuel_required": True}

        return Response(
            {
                "rendered_waypoints": [waypoint.name for waypoint in rendered_waypoints],
                "distances": distances,
                "total_distance": build_effective_route_distance(rendered_waypoints) / 1852,
                "log": log,
                "planned_times": planned_times,
                "actual_times": actual_times,
                "can_apply_quarantine_penalty": can_apply_quarantine_penalty,
                "administrative_penalty_categories": ADMINISTRATIVE_PENALTY_CATEGORIES,
                "compiled_fuel_review": compiled_fuel_review,
                "scoring_model": scoring.model,
                "qmax_policy": scoring.qmax_policy,
                "qmax_absolute_reference": scoring.absolute_reference,
                "task_value": scoring.task_value,
                "score_measures": score_measures(task_type),
            }
        )

    @action(detail=True, methods=["get"])
    def playing_cards(self, request, pk=None, **kwargs):
        """
        Returns the poker cards currently assigned to the contestant, plus the contestant's
        current best hand and relative score.
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        cards = sorted(contestant.playingcard_set.all(), key=lambda c: c.waypoint_index)
        relative_score, hand_description = PlayingCard.get_relative_score(contestant)
        return Response(
            {
                "cards": PlayingCardSerialiser(cards, many=True).data,
                "current_relative_score": f"{relative_score:.2f}",
                "current_hand": hand_description,
            }
        )

    @action(detail=True, methods=["post"])
    def assign_playing_card(self, request, pk=None, **kwargs):
        """
        Assigns a poker card (or, if `card` is "random", a random unused card) to the contestant
        at the given waypoint index.
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        serialiser = self.get_serializer(data=request.data)
        serialiser.is_valid(raise_exception=True)
        waypoint_index = serialiser.validated_data["waypoint_index"]
        waypoints = contestant.navigation_task.route.waypoints
        if not 0 <= waypoint_index < len(waypoints):
            raise drf_exceptions.ValidationError({"waypoint_index": "Out of range for this route."})
        waypoint_name = waypoints[waypoint_index].name
        # A gate deals one card (add_contestant_card would silently keep the one it has): say so instead
        existing = contestant.playingcard_set.filter(waypoint_name=waypoint_name).first()
        if existing is not None:
            raise drf_exceptions.ValidationError(
                {
                    "waypoint_index": f"{waypoint_name} already has a card ({existing.get_card_display()}). Remove it "
                    f"first to deal another card there."
                }
            )
        card = serialiser.validated_data["card"]
        if card == "random":
            card = PlayingCard.get_random_unique_card(contestant)
        elif contestant.playingcard_set.filter(card=card).exists():
            raise drf_exceptions.ValidationError({"card": "The contestant already has this card."})
        PlayingCard.add_contestant_card(contestant, card, waypoint_name, waypoint_index)
        return Response(status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path=r"playing_cards/(?P<card_pk>\d+)/remove")
    def remove_playing_card(self, request, pk=None, card_pk=None, **kwargs):
        """
        Removes a single poker card previously assigned to the contestant.

        POST rather than DELETE - see the docstring on remove_score_log_entry above for why.
        """
        contestant = self.get_object()  # This is important, this is where the object permissions are checked
        PlayingCard.remove_contestant_card(contestant, card_pk)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ImportFCNavigationTask(ModelViewSet):
    """
    This is a shortcut to post a new navigation task to the tracking system. It requires the existence of a contest to
    which it will belong. The entire task with contestants and their associated times, crews, and aircraft, together
    with the route can be posted to the single endpoint.

    route_file is a utf-8 string that contains a base 64 encoded gpx route file of the format that FC exports. A new
    route object will be created every time this function is called, but it is possible to reuse routes if
    required. This is currently not supported through this endpoint, but this may change in the future.
    """

    queryset = NavigationTask.objects.all()
    serializer_class = ExternalNavigationTaskNestedTeamSerialiser
    permission_classes = [permissions.IsAuthenticated & NavigationTaskManagerPermissions]

    metadata_class = ShowChoicesMetadata

    http_method_names = ["post"]

    lookup_key = "contest_pk"

    def get_serializer_context(self):
        context = super().get_serializer_context()
        try:
            contest = get_object_or_404(Contest, pk=self.kwargs.get(self.lookup_key))
            context.update({"contest": contest})
        except Http404:
            # This has to be handled below
            pass
        return context

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        serialiser = self.get_serializer(data=request.data)
        if serialiser.is_valid(raise_exception=True):
            serialiser.save()
            return Response(serialiser.data, status=status.HTTP_201_CREATED)
        return Response(serialiser.errors, status=status.HTTP_400_BAD_REQUEST)


class ImportFCNavigationTaskTeamId(ImportFCNavigationTask):
    """
    This is a shortcut to post a new navigation task to the tracking system. It requires the existence of a contest to
    which it will belong. The entire task with contestants and their associated times, crews, and aircraft, together
    with the route can be posted to the single endpoint.

    route_file is a utf-8 string that contains a base 64 encoded gpx route file of the format that FC exports. A new
    route object will be created every time this function is called, but it is possible to reuse routes if
    required. This is currently not supported through this endpoint, but this may change in the future.
    """

    serializer_class = ExternalNavigationTaskTeamIdSerialiser


########## Results service ##########
class TaskViewSet(ModelViewSet):
    queryset = Task.objects.all()
    permission_classes = [TaskContestPublicPermissions | permissions.IsAuthenticated & TaskContestPermissions]
    serializer_class = TaskSerialiser

    def get_queryset(self):
        contest_id = self.kwargs.get("contest_pk")
        # list() never asks the object permissions, so the contest's visibility must narrow the queryset
        return Task.objects.filter(contest_id=contest_id, contest__in=visible_contests(self.request.user))

    def perform_create(self, serializer):
        contest = get_object_or_404(Contest, pk=self.kwargs.get("contest_pk"))
        serializer.save(contest=contest)

    def destroy(self, request, *args, **kwargs):
        task = self.get_object()
        if task.tasktest_set.filter(navigation_task__isnull=False).exists():
            raise drf_exceptions.ValidationError(
                "Cannot delete a task that is linked to a navigation task. Delete the navigation task instead."
            )
        return super().destroy(request, *args, **kwargs)


_CONTEST_NESTED_PATH_PARAMETERS = [
    OpenApiParameter(name="contest_pk", type=OpenApiTypes.INT, location=OpenApiParameter.PATH),
]


@extend_schema_view(
    list=extend_schema(parameters=_CONTEST_NESTED_PATH_PARAMETERS),
    create=extend_schema(parameters=_CONTEST_NESTED_PATH_PARAMETERS),
    retrieve=extend_schema(parameters=_CONTEST_NESTED_PATH_PARAMETERS),
    update=extend_schema(parameters=_CONTEST_NESTED_PATH_PARAMETERS),
    partial_update=extend_schema(parameters=_CONTEST_NESTED_PATH_PARAMETERS),
    destroy=extend_schema(parameters=_CONTEST_NESTED_PATH_PARAMETERS),
)
class TaskTestViewSet(ModelViewSet):
    queryset = TaskTest.objects.all()
    permission_classes = [TaskTestContestPublicPermissions | permissions.IsAuthenticated & TaskTestContestPermissions]
    serializer_class = TaskTestSerialiser

    def get_queryset(self):
        contest_id = self.kwargs.get("contest_pk")
        # As TaskViewSet.get_queryset
        return TaskTest.objects.filter(task__contest_id=contest_id, task__contest__in=visible_contests(self.request.user))

    def perform_create(self, serializer):
        # task is client-writable input (which task within this contest), unlike
        # Task.contest - but it must still belong to the URL's contest, otherwise
        # an organiser with change_contest on contest A could attach a test to a
        # task in contest B by supplying {"task": <id in contest B>}.
        self._assert_in_contest_of_url(serializer)
        serializer.save()

    def perform_update(self, serializer):
        self._assert_in_contest_of_url(serializer)
        serializer.save()

    def _assert_in_contest_of_url(self, serializer):
        # task and navigation_task are writable fields of TaskTestSerialiser: both must be of the URL's contest
        contest_id = int(self.kwargs["contest_pk"])
        task = serializer.validated_data.get("task")
        if task is not None and task.contest_id != contest_id:
            raise drf_exceptions.ValidationError("The selected task does not belong to this contest.")
        navigation_task = serializer.validated_data.get("navigation_task")
        if navigation_task is not None and navigation_task.contest_id != contest_id:
            raise drf_exceptions.ValidationError("The selected navigation task does not belong to this contest.")

    def destroy(self, request, *args, **kwargs):
        task_test = self.get_object()
        if task_test.navigation_task_id is not None:
            raise drf_exceptions.ValidationError(
                "Cannot delete a test that is linked to a navigation task. Delete the navigation task instead."
            )
        return super().destroy(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        task_test = self.get_object()
        if task_test.navigation_task_id is not None:
            # Only the name/heading are locked to the navigation task's own naming - weight
            # (how much this test counts toward the task summary) and index (its column order)
            # are still organiser-editable, matching TestModal.tsx's own field-level design
            # (it already disables the name input and hides sorting for a navigation-linked
            # test, but leaves weight editable). Comparing against the current stored value
            # rather than outright rejecting the whole request lets those fields through.
            new_name = request.data.get("name", task_test.name)
            new_heading = request.data.get("heading", task_test.heading)
            if new_name != task_test.name or new_heading != task_test.heading:
                raise drf_exceptions.ValidationError(
                    "Cannot rename a test that is linked to a navigation task. Rename the navigation task instead."
                )
        contest_id = self.kwargs.get("contest_pk")
        new_task_id = request.data.get("task")
        if new_task_id is not None and not Task.objects.filter(pk=new_task_id, contest_id=contest_id).exists():
            raise drf_exceptions.ValidationError("The selected task does not belong to this contest.")
        return super().update(request, *args, **kwargs)


class HighlightedContestViewSet(ReadOnlyModelViewSet):
    queryset = HighlightedContest.objects.all()
    serializer_class = HighlightedContestSerialiser
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        return HighlightedContest.objects.filter(
            start_time__lte=now, finish_time__gte=now, contest__is_public=True
        ).select_related("contest")


class NewsletterSubscriberViewSet(ModelViewSet):
    queryset = NewsletterSubscriber.objects.all()
    serializer_class = NewsletterSubscriberSerialiser
    permission_classes = [permissions.AllowAny]
    http_method_names = ["post"]
