import base64
import copy
import datetime
import logging
import math
from typing import Optional

import dateutil
from django.core.exceptions import ObjectDoesNotExist
from django.core.exceptions import ValidationError as CoreValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Prefetch, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django_countries.serializer_fields import CountryField
from django_countries.serializers import CountryFieldMixin
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from guardian.shortcuts import assign_perm, get_objects_for_user, get_perms, get_user_perms
from phonenumber_field.serializerfields import PhoneNumberField
from phonenumber_field.validators import validate_international_phonenumber
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.fields import MultipleChoiceField, SerializerMethodField
from rest_framework.relations import SlugRelatedField
from rest_framework_guardian.serializers import ObjectPermissionsAssignmentMixin
from timezone_field.rest_framework import TimeZoneSerializerField

from display.models import (
    FINISHPOINT,
    GATE_TYPES,
    STARTINGPOINT,
    AccessGrant,
    AdministrativePenalty,
    Aeroplane,
    Club,
    ClubManagerMembership,
    Contest,
    Contestant,
    ContestantTrack,
    ContestSummary,
    ContestTeam,
    ContestUsageLedger,
    Crew,
    EditableRoute,
    FlightOrderConfiguration,
    GateCumulativeScore,
    HighlightedContest,
    MyUser,
    NavigationTask,
    NewsletterSubscriber,
    Person,
    Photo,
    PhotoObservation,
    PlayingCard,
    Prohibited,
    Route,
    Scorecard,
    ScoreLogEntry,
    Task,
    TaskSummary,
    TaskTest,
    Team,
    TeamTestScore,
    TrackAnnotation,
    UserTokenGrant,
)
from display.convert_route import convert_legacy_json
from display.flight_order_and_maps.map_constants import LANDSCAPE, MAP_SIZES, ORIENTATIONS, SCALES, SCALE_TO_FIT
from display.flight_order_and_maps.map_plotter_shared_utilities import (
    get_available_map_source_definitions_for_navigation_task,
    validate_map_zoom_level,
)
from display.models.contest import validate_points_table
from display.services.contest_standings_points import standings_points_details
from display.models.scorecard_and_gate_score import DURATION_NORMALIZATION_POLICIES
from display.services.access_resolver import resolve_contest_access
from display.services.capacity_enforcement import (
    _assert_can_reserve_task_slot,
    assert_can_add_navigation_task,
    assert_can_register_team,
)
from display.services.contest_permissions import CONTEST_PERMISSION_LEVELS, resolve_permission_target_user
from display.services.contest_visibility import (
    audience_contests,
    can_view_navigation_task,
    is_contest_audience,
)
from display.services.series import assert_contest_can_be_private
from display.services.contestant_persistence import (
    create_contestant_with_related_state,
    update_contestant_with_related_state,
)
from display.services.catalogue_gate_quality import hidden_gates_are_timed
from display.services.contestant_task_compiler import ContestantTaskCompiler
from display.services.declaration_access import declaration_status
from display.services.flight_order_status import flight_order_status
from display.services.hidden_route_data import (
    TRACKER_DEVICE_ID_FOR_MANAGERS,
    contestant_hidden_names,
    hides_secrets,
    is_organiser_view,
    public_catalogue_targets,
    public_compiled_payload,
    public_declaration_payload,
    public_gate_times,
    public_photos,
    public_route_data,
    public_track_fields,
    task_hidden_names,
)
from display.services.route_compatibility import assert_route_compatible_with_task_type
from display.services.scoring_explanation import explain_navigation_task, offered_qmax_policies
from display.services.task_compiler import TaskCompiler
from display.services.task_scoring import (
    relative_term_values,
    score_measures,
    scoring_parameters,
    scores_depend_on_other_pilots,
    task_scores_are_provisional,
    unfinished_flights_exist,
    validate_task_value,
)
from display.utilities.task_types import (
    CURVE_NAVIGATION_TIME_ESTIMATION,
    find_task_type,
    QMAX_POLICIES,
    SCORING_MODELS,
    SCORING_PENALTIES,
    SCORING_QUALITY,
    describe_task_subtype,
    stored_task_type,
)
from display.utilities.coordinate_utilities import calculate_distance_lat_lon
from display.utilities.country_code_utilities import (
    COUNTRY_LOOKUP_UNAVAILABLE_MESSAGE,
    CountryLookupUnavailable,
    CountryNotFoundException,
    get_country_code_from_location,
)
from display.utilities.route_building_utilities import create_precision_route_from_gpx
from display.utilities.simulator_policy import FLIGHT_MODE_CHOICES, FLIGHT_MODE_SIMULATOR, policy_allows
from display.utilities.tracking_definitions import (
    TRACKING_COPILOT,
    TRACKING_DEVICES,
    TRACKING_PILOT_AND_COPILOT,
    TrackingService,
)
from display.waypoint import Waypoint

logger = logging.getLogger(__name__)


class UserSerialiser(serializers.ModelSerializer):
    class Meta:
        model = MyUser
        fields = ("first_name", "last_name", "email")


class AeroplaneSerialiser(serializers.ModelSerializer):
    # registration has a DB-level unique constraint (see the 0178 migration), and every write
    # path already implements its own lookup-or-reuse semantics on top of that (nested_update
    # below, get_or_create_aeroplane, Team.get_or_create_from_signup). DRF's auto-added
    # UniqueValidator has no instance context when this serializer is used as a *nested* field
    # (see TeamNestedSerialiser.aeroplane - nested fields are validated before the outer
    # serializer's own instance-aware create()/update() ever runs), so left in place it would
    # reject reusing an existing aeroplane on every team update or repeat registration instead of
    # only on a genuine new-row conflict - which the DB constraint alone already guards against.
    registration = serializers.CharField(validators=[])

    class Meta:
        model = Aeroplane
        fields = "__all__"


class PersonLtdSerialiser(serializers.ModelSerializer):
    class Meta:
        model = Person
        fields = ("first_name", "last_name", "picture")


class ReadWriteSerializerMethodField(serializers.SerializerMethodField):
    """Like SerializerMethodField, but writable via to_internal_value.

    Subclassing SerializerMethodField (rather than Field directly) lets drf-spectacular
    recognize and resolve this field via its built-in SerializerMethodField handling
    (i.e. from the bound get_<field_name> method's return type hint), instead of falling
    back to an unresolved "string" type.
    """

    def __init__(self, method_name=None, **kwargs):
        self.method_name = method_name
        kwargs["source"] = "*"
        serializers.Field.__init__(self, **kwargs)

    def to_internal_value(self, data):
        return {self.field_name: data}


class PersonSerialiser(CountryFieldMixin, serializers.ModelSerializer):
    """
    This should only be used in UserPersonViewSet where it is guaranteed that you only get access to your own profile.
    We do not wish to expose apt tracking ID and simulator tracking ID to 3rd persons.
    """

    country_flag_url = serializers.CharField(max_length=200, required=False, read_only=True)
    country = CountryField(required=False)
    # These are required for the app registration to work correctly
    phone_national_number = ReadWriteSerializerMethodField()
    phone_country_prefix = ReadWriteSerializerMethodField()

    def get_phone_national_number(self, obj) -> str:
        return str(obj.phone.national_number) if obj.phone is not None else ""

    def get_phone_country_prefix(self, obj) -> str:
        return f"+{obj.phone.country_code}" if obj.phone is not None else ""

    def create(self, validated_data):
        country_prefix = validated_data.pop("phone_country_prefix", None)
        phone_national_number = validated_data.pop("phone_national_number", None)
        instance = super().create(validated_data)
        if country_prefix is not None and phone_national_number is not None:
            instance.phone = country_prefix + phone_national_number
            self.validate_phone(instance.phone)
            instance.save()
        return instance

    def update(self, instance, validated_data):
        country_prefix = validated_data.pop("phone_country_prefix", None)
        phone_national_number = validated_data.pop("phone_national_number", None)
        instance = super().update(instance, validated_data)
        if country_prefix is not None and phone_national_number is not None:
            instance.phone = country_prefix + phone_national_number
            self.validate_phone(instance.phone)
            instance.save()
        return instance

    def validate_phone(self, phone):
        validate_international_phonenumber(phone)

    class Meta:
        model = Person
        # traccar_devices_registered is an internal mark: it is not part of any API response
        exclude = ("traccar_devices_registered",)


class OwnPersonSerialiser(PersonSerialiser):
    """
    The signed-in user's own profile as the mobile apps need it: PersonSerialiser plus whether they may track for free
    (operator-granted or staff). Deliberately not on PersonSerialiser itself, which other serialisers reuse.
    """

    tracking_free_access = serializers.SerializerMethodField()

    def get_tracking_free_access(self, person) -> Optional[dict]:
        from display.services.tracking_access import free_tracking_access

        request = self.context.get("request")
        user = getattr(request, "user", None)
        # Only ever about the requesting user's own profile.
        user_email = (getattr(user, "email", None) or "").lower()
        if user is None or not user_email or user_email != (person.email or "").lower():
            return None
        access = free_tracking_access(user)
        return access.as_dict() if access else None


class PersonSerialiserExcludingTracking(CountryFieldMixin, serializers.ModelSerializer):
    phone = PhoneNumberField(required=False)

    class Meta:
        model = Person
        exclude = ("app_tracking_id", "simulator_tracking_id", "traccar_devices_registered")
        # Person.email is unique at the model level, which makes ModelSerializer auto-attach a
        # UniqueValidator to it. This serializer is only ever used nested and unbound (no
        # instance) inside CrewSerialiser, whose create() calls Person.get_or_create() to reuse an
        # existing Person with a matching email - the auto-validator would otherwise reject that
        # same input as a duplicate before create() ever runs.
        extra_kwargs = {"email": {"validators": []}}


class ClubManagerMembershipSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True)

    class Meta:
        model = ClubManagerMembership
        fields = ("id", "user", "user_email", "role", "is_active")
        read_only_fields = ("id", "user_email", "is_active")


class ClubManagerMembershipCreateSerializer(serializers.Serializer):
    user_id = serializers.CharField()
    role = serializers.ChoiceField(choices=ClubManagerMembership.ROLES, default=ClubManagerMembership.MANAGER)

    def validate_user_id(self, value):
        if isinstance(value, str) and value.strip().isdigit():
            user = MyUser.objects.filter(pk=int(value.strip())).first()
        else:
            user = MyUser.objects.filter(email__iexact=str(value).strip()).first()
        if user is None:
            raise serializers.ValidationError("User not found")
        self.context["managed_user"] = user
        return value


class ContestPermissionGrantSerialiser(serializers.Serializer):
    user_id = serializers.IntegerField()
    email = serializers.EmailField()
    level = serializers.ChoiceField(choices=CONTEST_PERMISSION_LEVELS)


class ContestPermissionGrantCreateSerialiser(serializers.Serializer):
    identifier = serializers.CharField()
    level = serializers.ChoiceField(choices=CONTEST_PERMISSION_LEVELS)

    def validate_identifier(self, value):
        user = resolve_permission_target_user(value)
        self.context["target_user"] = user
        return value


class ClubSerialiser(CountryFieldMixin, serializers.ModelSerializer):
    country_flag_url = serializers.CharField(max_length=200, required=False, read_only=True)
    country = CountryField(required=False)
    manager_memberships = SerializerMethodField()
    # Same reasoning as AeroplaneSerialiser.registration - name has a DB-level unique constraint
    # (0178 migration) and every write path already reuses an existing Club by name rather than
    # erroring; DRF's auto-added UniqueValidator has no instance context as a nested field (see
    # TeamNestedSerialiser.club) and would otherwise reject that reuse.
    name = serializers.CharField(validators=[])

    class Meta:
        model = Club
        fields = "__all__"

    @extend_schema_field(ClubManagerMembershipSerializer(many=True))
    def get_manager_memberships(self, club):
        request = self.context.get("request")
        if not request or not getattr(request.user, "is_authenticated", False):
            return []
        if (
            request.user.is_superuser
            or ClubManagerMembership.objects.filter(
                club=club,
                user=request.user,
                is_active=True,
            ).exists()
        ):
            memberships = (
                club.clubmanagermembership_set.filter(is_active=True).select_related("user").order_by("user__email")
            )
            return ClubManagerMembershipSerializer(memberships, many=True).data
        return []


class AvailableTokenGrantSerializer(serializers.ModelSerializer):
    token_type_name = serializers.CharField(source="token_type.name", read_only=True)
    quantity_remaining = serializers.IntegerField(read_only=True)
    task_type_groups = serializers.ListField(
        source="token_type.task_type_groups", child=serializers.CharField(), read_only=True
    )

    class Meta:
        model = UserTokenGrant
        fields = (
            "id",
            "token_type",
            "token_type_name",
            "quantity_total",
            "quantity_consumed",
            "quantity_remaining",
            "task_type_groups",
        )


# Crew contact details (and the person's internal bookkeeping) are for the contest's managers and the person
# themselves. Everything else about a crew member (name, picture, country, ...) stays public.
CREW_PRIVATE_PERSON_FIELDS = ("email", "phone", "validated", "creation_time", "app_aircraft_registration")


def _viewer_of(context):
    user = getattr(context.get("request"), "user", None)
    return user if user is not None and user.is_authenticated else None


def viewer_manages_contest(context, contest) -> bool:
    """Whether the requesting user may manage the contest (the same change_contest permission the organiser tools need)."""
    user = _viewer_of(context)
    if user is None or contest is None:
        return False
    cache = context.setdefault("_manages_contest", {}) if isinstance(context, dict) else {}
    key = (user.pk, contest.pk)
    if key not in cache:
        cache[key] = user.has_perm("display.change_contest", contest)
    return cache[key]


def viewer_manages_contest_id(context, contest_id) -> bool:
    """viewer_manages_contest by the contest's id: the contest is only loaded once per viewer, not once per row."""
    user = _viewer_of(context)
    if user is None or contest_id is None:
        return False
    cache = context.setdefault("_manages_contest", {}) if isinstance(context, dict) else {}
    if (user.pk, contest_id) not in cache:
        return viewer_manages_contest(context, Contest.objects.filter(pk=contest_id).first())
    return cache[(user.pk, contest_id)]


class CrewContactContestMixin:
    """
    For a serialiser that nests TeamNestedSerialiser: the contest whose managers may see the crew's contact details is
    this row's contest (its id, from crew_contact_contest_id), so the team field does not have to look it up per row.
    """

    def crew_contact_contest_id(self, instance):
        return instance.contest_id

    def to_representation(self, instance):
        self._crew_contact_contest_id = self.crew_contact_contest_id(instance)
        return super().to_representation(instance)


def limit_crew_contact(crew_data: Optional[dict], crew, context, contests, manager: bool = False) -> None:
    """
    Removes the private person fields from a serialised crew, in place, unless the viewer manages one of the contests
    or the member is the viewer.
    """
    if not crew_data or crew is None:
        return
    user = _viewer_of(context)
    if user is not None and not manager:
        manager = any(viewer_manages_contest(context, contest) for contest in contests())
    if manager:
        return
    own_email = (getattr(user, "email", None) or "").lower()
    for key in ("member1", "member2"):
        member_data = crew_data.get(key)
        person = getattr(crew, key, None)
        if not member_data or person is None:
            continue
        if own_email and own_email == (person.email or "").lower():
            continue
        for field in CREW_PRIVATE_PERSON_FIELDS:
            member_data.pop(field, None)


class CrewSerialiser(serializers.ModelSerializer):
    member1 = PersonSerialiserExcludingTracking()
    member2 = PersonSerialiserExcludingTracking(required=False)

    class Meta:
        model = Crew
        fields = "__all__"

    def create(self, validated_data):
        member1 = validated_data.pop("member1")
        member1_object = Person.get_or_create(
            member1["first_name"], member1["last_name"], member1.get("phone"), member1.get("email")
        )
        member2 = validated_data.pop("member2", None)
        member2_object = None
        if member2:
            member2_object = Person.get_or_create(
                member2["first_name"], member2["last_name"], member2.get("phone"), member2.get("email")
            )
        crew, _ = Crew.objects.get_or_create(member1=member1_object, member2=member2_object)
        return crew

    def update(self, instance, validated_data):
        return self.create(validated_data)


class TeamNestedSerialiser(CountryFieldMixin, serializers.ModelSerializer):
    country_flag_url = serializers.CharField(max_length=200, required=False, read_only=True)
    aeroplane = AeroplaneSerialiser()
    country = CountryField(required=False)
    crew = CrewSerialiser()
    club = ClubSerialiser(required=False)

    class Meta:
        model = Team
        fields = "__all__"

    def to_representation(self, instance):
        data = super().to_representation(instance)

        # Inside a flight or a contest team the contest is that row's; otherwise every contest the team takes part in
        contest_id = getattr(self.parent, "_crew_contact_contest_id", None)
        manager = contest_id is not None and viewer_manages_contest_id(self.context, contest_id)

        def contests():
            if contest_id is not None:
                return []
            return Contest.objects.filter(
                Q(contestteam__team=instance) | Q(navigationtask__contestant__team=instance)
            ).distinct()

        limit_crew_contact(data.get("crew"), instance.crew, self.context, contests, manager=manager)
        return data

    def create(self, validated_data):
        aeroplane, crew, club = self.nested_update(validated_data)
        team, _ = Team.objects.get_or_create(crew=crew, aeroplane=aeroplane, club=club, defaults=validated_data)
        return team

    def update(self, instance: Team, validated_data):
        instance.aeroplane, instance.crew, instance.club = self.nested_update(validated_data)
        instance.save()
        return instance

    @staticmethod
    def nested_update(validated_data):
        aeroplane_data = validated_data.pop("aeroplane")
        aeroplane_instance = Aeroplane.objects.filter(registration=aeroplane_data.get("registration")).first()
        aeroplane_serialiser = AeroplaneSerialiser(instance=aeroplane_instance, data=aeroplane_data)
        aeroplane_serialiser.is_valid(raise_exception=True)
        aeroplane = aeroplane_serialiser.save()
        crew_data = validated_data.pop("crew")
        crew_instance = Crew.objects.filter(pk=crew_data.get("id")).first()
        crew_serialiser = CrewSerialiser(instance=crew_instance, data=crew_data)
        crew_serialiser.is_valid(raise_exception=True)
        crew = crew_serialiser.save()
        club = None
        club_data = validated_data.pop("club", None)
        if club_data:
            club_instance = Club.objects.filter(name=club_data.get("name")).first()
            club_serialiser = ClubSerialiser(instance=club_instance, data=club_data)
            club_serialiser.is_valid(raise_exception=True)
            club = club_serialiser.save()
        return aeroplane, crew, club


class ContestSummaryNestedSerialiser(CrewContactContestMixin, serializers.ModelSerializer):
    team = TeamNestedSerialiser()

    class Meta:
        model = ContestSummary
        fields = "__all__"


class WaypointSerialiser(serializers.Serializer):
    def create(self, validated_data):
        pass

    def update(self, instance, validated_data):
        pass

    name = serializers.CharField(max_length=200)
    latitude = serializers.FloatField(help_text="degrees")
    longitude = serializers.FloatField(help_text="degrees")
    elevation = serializers.FloatField(help_text="Metres above MSL")
    width = serializers.FloatField(help_text="Width of the gate in NM")
    gate_line = serializers.JSONField(
        help_text="Coordinates that describe the starting point and finish point of the gate line, e.g. [[lat1,lon2],[lat2,lon2]"
    )
    gate_line_extended = serializers.JSONField(
        help_text="Coordinates that describe the starting point and finish point of the extended gate line, e.g. [[lat1,lon2],[lat2,lon2]",
        required=False,
    )
    time_check = serializers.BooleanField()
    gate_check = serializers.BooleanField()
    end_curved = serializers.BooleanField()
    type = serializers.CharField(max_length=50, help_text="The type of the gate (tp, sp, fp, to, ldg, secret)")
    distance_next = serializers.FloatField(help_text="Distance to the next gate (NM)")
    distance_previous = serializers.FloatField(help_text="Distance from the previous gate (NM)")
    bearing_next = serializers.FloatField(help_text="True track to the next gate (degrees)")
    bearing_from_previous = serializers.FloatField(help_text="True track from the previous gates to this")
    procedure_turn_points = serializers.JSONField(
        help_text="Curve that describes the procedure turn (read-only)", required=False, read_only=True
    )
    is_procedure_turn = serializers.BooleanField()
    outside_distance = serializers.FloatField(
        help_text="The distance at which we leave the gate vicinity", read_only=True, required=False
    )
    inside_distance = serializers.FloatField(
        help_text="The distance at which we enter the gate vicinity", read_only=True, required=False
    )

    outer_corner_position = serializers.JSONField(required=False)


class ProhibitedSerialiser(serializers.ModelSerializer):
    path = serializers.JSONField()

    class Meta:
        model = Prohibited
        fields = "__all__"


class PhotoSerialiser(serializers.ModelSerializer):
    class Meta:
        model = Photo
        fields = "__all__"
        # Set when a picture is uploaded, cleared when it is reverted to the satellite image
        read_only_fields = ["uploaded"]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        is_decoy = attrs.get("is_decoy", getattr(self.instance, "is_decoy", False))
        if is_decoy:
            route = attrs.get("route") or getattr(self.instance, "route", None)
            name = attrs.get("name") or getattr(self.instance, "name", None)
            if route is not None and name:
                from display.services.photo_management import get_decoy_collision_names

                navigation_task = getattr(route, "navigationtask", None)
                real_target_names = get_decoy_collision_names(navigation_task) if navigation_task is not None else set()
                if name in real_target_names:
                    raise serializers.ValidationError(
                        {
                            "name": f"'{name}' is already used by a real route feature. Choose a different name for the decoy photo."
                        }
                    )
        return attrs


class PhotoObservationSerialiser(serializers.ModelSerializer):
    class Meta:
        model = PhotoObservation
        fields = [
            "id",
            "contestant",
            "photo",
            "photo_name",
            "time",
            "latitude",
            "longitude",
            "scored",
            "status",
            "error_m",
            "error_mm",
            "score_fraction",
            "points",
            "metres_per_mm",
            "projected_latitude",
            "projected_longitude",
            "photo_projected_latitude",
            "photo_projected_longitude",
        ]
        read_only_fields = fields


class PhotoObservationCrewSerialiser(serializers.ModelSerializer):
    """What is shown while registration is open: that a photo was marked and when, without any judging."""

    class Meta:
        model = PhotoObservation
        fields = ["id", "contestant", "photo", "photo_name", "time"]
        read_only_fields = fields


class PhotoObservationRegistrationSerialiser(serializers.Serializer):
    photo = serializers.IntegerField(help_text="Id of the observation photo, as listed by the navigation task photos endpoint.")
    time = serializers.DateTimeField(help_text="When the crew made the observation.")
    latitude = serializers.FloatField(min_value=-90, max_value=90, required=False)
    longitude = serializers.FloatField(min_value=-180, max_value=180, required=False)
    replace = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Replace an existing registration of the photo even if it is later than this time (a correction).",
    )

    def validate(self, attrs):
        if (attrs.get("latitude") is None) != (attrs.get("longitude") is None):
            raise serializers.ValidationError("Give both latitude and longitude, or neither to use the position report at the time.")
        return attrs


class PhotoPublicSerialiser(serializers.ModelSerializer):
    compiled_coordinates = serializers.SerializerMethodField()
    evidence_category = serializers.SerializerMethodField()
    target_kind = serializers.SerializerMethodField()
    latitude = serializers.FloatField()
    longitude = serializers.FloatField()

    class Meta:
        model = Photo
        fields = [
            "id",
            "name",
            "file",
            "latitude",
            "longitude",
            "compiled_coordinates",
            "evidence_category",
            "target_kind",
        ]

    def get_compiled_coordinates(self, obj):
        contestant = self.context.get("contestant")
        if (
            contestant
            and hasattr(contestant, "contestanttaskconfiguration")
            and contestant.contestanttaskconfiguration.is_valid
        ):
            payload = contestant.contestanttaskconfiguration.compiled_effective_route_payload or {}
            for item in payload.get("observation_photos", []):
                item_name = item.get("name")
                if item_name == obj.name or item.get("target_name") == obj.name:
                    return item.get("coordinates")
        if getattr(obj, "longitude", None) is not None and getattr(obj, "latitude", None) is not None:
            return [obj.longitude, obj.latitude]
        return None

    def get_evidence_category(self, obj):
        return AdministrativePenalty.CATEGORY_OBSERVATION

    def get_target_kind(self, obj):
        contestant = self.context.get("contestant")
        payload = (
            getattr(getattr(contestant, "contestanttaskconfiguration", None), "compiled_effective_route_payload", {})
            or {}
        )
        for item in payload.get("observation_photos", []):
            item_name = item.get("name")
            if item_name == obj.name or item.get("target_name") == obj.name:
                return item.get("evidence_category")
        return "observation"


class RouteSerialiser(serializers.ModelSerializer):
    waypoints = WaypointSerialiser(many=True)
    landing_gates = WaypointSerialiser(required=False, help_text="Optional landing gate", many=True)
    takeoff_gates = WaypointSerialiser(required=False, help_text="Optional takeoff gate", many=True)
    prohibited_set = ProhibitedSerialiser(many=True, required=False)
    photo_set = PhotoSerialiser(many=True, required=False)
    corridor_polygon = serializers.JSONField(required=False, read_only=True)
    number_of_wayoints = serializers.IntegerField(read_only=True)
    route_length_nm = serializers.FloatField(read_only=True)
    number_of_prohibited_zones = serializers.IntegerField(read_only=True)
    number_of_penalty_zones = serializers.IntegerField(read_only=True)
    has_landing_gate = serializers.BooleanField(read_only=True)
    has_takeoff_gate = serializers.BooleanField(read_only=True)
    number_of_photos = serializers.IntegerField(read_only=True)

    class Meta:
        model = Route
        fields = [
            "id",
            "name",
            "use_procedure_turns",
            "rounded_corners",
            "corridor_width",
            "waypoints",
            "takeoff_gates",
            "landing_gates",
            "corridor_polygon",
            "prohibited_set",
            "photo_set",
            "number_of_wayoints",
            "route_length_nm",
            "number_of_prohibited_zones",
            "number_of_penalty_zones",
            "has_landing_gate",
            "has_takeoff_gate",
            "number_of_photos",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        navigation_task = getattr(instance, "navigationtask", None)
        if navigation_task is None or is_organiser_view(self.context):
            # A route not yet in a task has nothing to give away; the organiser's own view has everything
            return data
        # The same for every viewer (see display.services.hidden_route_data): only the public photos (not the task's
        # unknown-leg photos, decoys or, without observation registration, observation photos, which give the task
        # away), and no hidden gates while the task hides them
        from display.services.photo_management import get_public_photo_names

        public_names = get_public_photo_names(navigation_task)
        data["photo_set"] = public_photos(
            [item for item in data["photo_set"] if item["name"] in public_names], navigation_task
        )
        data["number_of_photos"] = len(data["photo_set"])
        return public_route_data(data, instance, task_hidden_names(navigation_task), navigation_task.scorecard)

    @staticmethod
    def _create_waypoint(waypoint_data) -> Waypoint:
        waypoint = Waypoint(waypoint_data["name"])
        waypoint.latitude = waypoint_data["latitude"]
        waypoint.longitude = waypoint_data["longitude"]
        waypoint.elevation = waypoint_data["elevation"]
        waypoint.gate_line = waypoint_data["gate_line"]
        waypoint.width = waypoint_data["width"]
        waypoint.time_check = waypoint_data["time_check"]
        waypoint.gate_check = waypoint_data["gate_check"]
        waypoint.end_curved = waypoint_data["end_curved"]
        waypoint.type = waypoint_data["type"]
        waypoint.distance_next = waypoint_data["distance_next"]
        waypoint.distance_previous = waypoint_data["distance_previous"]
        waypoint.bearing_next = waypoint_data["bearing_next"]
        waypoint.bearing_from_previous = waypoint_data["bearing_from_previous"]
        waypoint.is_procedure_turn = waypoint_data["is_procedure_turn"]
        waypoint.control_latitude = waypoint_data.get("control_latitude", None)
        waypoint.control_longitude = waypoint_data.get("control_longitude", None)

        # waypoint.inside_distance = waypoint_data["inside_distance"]
        # waypoint.outside_distance = waypoint_data["outside_distance"]
        return waypoint

    def create(self, validated_data):
        waypoints = []
        for waypoint_data in validated_data.pop("waypoints"):
            waypoints.append(self._create_waypoint(waypoint_data))
        route = Route.objects.create(
            waypoints=waypoints,
            landing_gates=[self._create_waypoint(data) for data in validated_data.pop("landing_gates")],
            takeoff_gates=[self._create_waypoint(data) for data in validated_data.pop("takeoff_gates")],
            **validated_data,
        )
        return route

    def update(self, instance, validated_data):
        waypoints = []
        for waypoint_data in validated_data.pop("waypoints"):
            waypoints.append(self._create_waypoint(waypoint_data))
        instance.waypoints = waypoints
        instance.landing_gates = [self._create_waypoint(data) for data in validated_data.pop("landing_gates")]
        instance.takeoff_gates = [self._create_waypoint(data) for data in validated_data.pop("takeoff_gates")]
        return instance


class RouteSummarySerialiser(serializers.ModelSerializer):
    """
    Lightweight serializer for Route summary info, excluding geometry.
    """

    number_of_wayoints = serializers.IntegerField(read_only=True)
    route_length_nm = serializers.FloatField(read_only=True)
    number_of_prohibited_zones = serializers.IntegerField(read_only=True)
    number_of_penalty_zones = serializers.IntegerField(read_only=True)
    has_landing_gate = serializers.BooleanField(read_only=True)
    has_takeoff_gate = serializers.BooleanField(read_only=True)
    number_of_photos = serializers.IntegerField(read_only=True)

    class Meta:
        model = Route
        fields = [
            "id",
            "name",
            "use_procedure_turns",
            "rounded_corners",
            "corridor_width",
            # Exclude waypoints, gates, prohibited_set, corridor_polygon
            "number_of_wayoints",
            "route_length_nm",
            "number_of_prohibited_zones",
            "number_of_penalty_zones",
            "has_landing_gate",
            "has_takeoff_gate",
            "number_of_photos",
        ]


class ContestantTickerSerialiser(serializers.ModelSerializer):
    pilot_name = serializers.SerializerMethodField()
    aircraft_registration = serializers.SerializerMethodField()
    calculator_finished = serializers.SerializerMethodField()

    class Meta:
        model = Contestant
        fields = (
            "pk",
            "contestant_number",
            "pilot_name",
            "aircraft_registration",
            "takeoff_time",
            "finished_by_time",
            "calculator_finished",
            "is_test_flight",
        )
        read_only_fields = ("is_test_flight",)

    def get_pilot_name(self, obj) -> str:
        return f"{obj.team.crew.member1.first_name} {obj.team.crew.member1.last_name}"

    def get_aircraft_registration(self, obj) -> str:
        return obj.team.aeroplane.registration

    def get_calculator_finished(self, obj) -> bool:
        return getattr(obj, "contestanttrack", None).calculator_finished if hasattr(obj, "contestanttrack") else False


class TodaysNavigationSerialiser(serializers.ModelSerializer):
    contest_name = serializers.CharField(source="contest.name", read_only=True)
    contestants = serializers.SerializerMethodField("get_todays_contestants")

    class Meta:
        model = NavigationTask
        fields = ("pk", "name", "contest_name", "start_time", "finish_time", "tracking_link", "contestants")

    def get_todays_contestants(self, obj):
        if hasattr(obj, "prefetched_todays_contestants"):
            contestants = obj.prefetched_todays_contestants
        else:
            timezone_name = self.context.get("timezone")
            contestants = obj.contestant_set.valid_today(timezone_name)
        return ContestantTickerSerialiser(contestants, many=True).data


class NavigationTasksLightSerialiser(serializers.ModelSerializer):
    route = RouteSummarySerialiser(read_only=True)
    flown_contestants_count = serializers.SerializerMethodField()
    contestant_count = serializers.SerializerMethodField()
    active_contestants = serializers.SerializerMethodField("get_active_contestants")
    score_sorting_direction = serializers.ReadOnlyField()
    task_subtype_definition = serializers.SerializerMethodField()

    class Meta:
        model = NavigationTask
        fields = (
            "pk",
            "name",
            "start_time",
            "schedule_start_time",
            "finish_time",
            "tracking_link",
            "allow_self_management",
            "simulator_policy",
            "route",
            "flown_contestants_count",
            "contestant_count",
            "active_contestants",
            "score_sorting_direction",
            "is_public",
            "is_featured",
            "planning_time",
            "task_subtype_definition",
        )

    def get_task_subtype_definition(self, obj) -> Optional[dict]:
        return describe_task_subtype(obj)

    @extend_schema_field(ContestantTickerSerialiser(many=True))
    def get_active_contestants(self, obj):
        if hasattr(obj, "prefetched_active_contestants"):
            active_contestants = obj.prefetched_active_contestants
        else:
            active_contestants = obj.contestant_set.filter(
                contestanttrack__calculator_started=True, contestanttrack__calculator_finished=False
            )
        return ContestantTickerSerialiser(active_contestants, many=True).data

    def get_flown_contestants_count(self, obj) -> int:
        return obj.contestant_set.filter(contestanttrack__calculator_started=True).count()

    def get_contestant_count(self, obj) -> int:
        """Everyone scheduled on the task, flown or not (the contest setup checklist needs this)."""
        return obj.contestant_set.filter(is_test_flight=False).count()


class TestFlightsRequestSerialiser(serializers.Serializer):
    """What an organiser asks the test flights of a navigation task for (display.services.test_flights.create_test_flights)."""

    __test__ = False

    perfect = serializers.BooleanField(default=False, help_text="Make a contestant that flies the task perfectly")
    with_errors = serializers.BooleanField(
        default=False, help_text="Make a contestant that makes the chosen errors"
    )
    errors = serializers.ListField(
        child=serializers.DictField(),
        default=list,
        help_text="The errors of the second flight: each has a key of the available errors and the values of its parameters",
    )
    start_time = serializers.DateTimeField(
        required=False, allow_null=True, help_text="The time of the starting point; the task's start time when omitted"
    )
    air_speed = serializers.FloatField(required=False, allow_null=True, help_text="Knots; 70 when omitted")
    seed = serializers.IntegerField(
        required=False, allow_null=True, help_text="Makes the random choices (declaration, route) repeatable"
    )


class NavigationTasksSummarySerialiser(serializers.ModelSerializer):
    route = RouteSerialiser(read_only=True)
    flown_contestants_count = serializers.SerializerMethodField()
    score_sorting_direction = serializers.ReadOnlyField()

    class Meta:
        model = NavigationTask
        fields = (
            "pk",
            "name",
            "start_time",
            "schedule_start_time",
            "finish_time",
            "tracking_link",
            "allow_self_management",
            "simulator_policy",
            "route",
            "flown_contestants_count",
            "score_sorting_direction",
            "is_public",
            "is_featured",
            "planning_time",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.context.get("exclude_route"):
            self.fields.pop("route")

    def get_flown_contestants_count(self, obj) -> int:
        return obj.contestant_set.filter(contestanttrack__calculator_started=True).count()


class NavigationTasksSummaryParticipationSerialiser(serializers.ModelSerializer):
    future_contestants = SerializerMethodField("get_future_contestants")
    past_contestants = SerializerMethodField("get_past_contestants")

    class Meta:
        model = NavigationTask
        fields = ("pk", "name", "start_time", "finish_time", "tracking_link", "future_contestants", "past_contestants")

    def get_future_contestants(self, navigation_task):
        person = get_object_or_404(Person, email=self.context["request"].user.email)
        future_contestants = navigation_task.contestant_set.filter(
            team__crew__member1=person, finished_by_time__gt=datetime.datetime.now(datetime.timezone.utc)
        )
        serialiser = ContestantSerialiser(future_contestants, many=True, read_only=True, context=self.context)
        return serialiser.data

    def get_past_contestants(self, navigation_task):
        person = get_object_or_404(Person, email=self.context["request"].user.email)
        past_contestants = navigation_task.contestant_set.filter(
            team__crew__member1=person, finished_by_time__lte=datetime.datetime.now(datetime.timezone.utc)
        )
        serialiser = ContestantSerialiser(past_contestants, many=True, read_only=True, context=self.context)
        return serialiser.data


class ContestTeamSerialiser(serializers.ModelSerializer):
    is_user_pilot = serializers.SerializerMethodField("get_is_user_pilot")

    @extend_schema_field(OpenApiTypes.BOOL)
    def get_is_user_pilot(self, contest_team) -> bool:
        request = self.context.get("request", None)
        if request is None or not request.user.is_authenticated:
            return False
        if "user_person" in self.context:
            user_person = self.context["user_person"]
        else:
            user_person = Person.objects.filter(email=request.user.email).first()

        if user_person is None:
            return False
        return contest_team.team.crew.member1 == user_person

    class Meta:
        model = ContestTeam
        fields = "__all__"

    def validate_team(self, team: Team):
        if not team.crew.member1.has_user and (not team.crew.member2 or not team.crew.member2.has_user):
            raise ValidationError(f"The team {team} is not tied to any registered user")
        return team


class ContestTeamWithTeamSerialiser(CrewContactContestMixin, ContestTeamSerialiser):
    """The contest team with its team in full (what GET teams/<id> gives), so a page needs one request, not one per team."""

    team = TeamNestedSerialiser(read_only=True)


class ContestSerialiser(ObjectPermissionsAssignmentMixin, CountryFieldMixin, serializers.ModelSerializer):
    time_zone = TimeZoneSerializerField(required=True)
    navigationtask_set = SerializerMethodField("get_visiblenavigationtasks")
    navigation_task_count = serializers.IntegerField(read_only=True)
    contest_team_count = serializers.IntegerField(read_only=True)
    share_string = serializers.CharField(read_only=True)
    country_flag_url = serializers.CharField(max_length=200, required=False, read_only=True)
    country = CountryField(required=False)
    registered = SerializerMethodField("get_registered")
    latitude = serializers.SerializerMethodField("get_latitude")
    longitude = serializers.SerializerMethodField("get_longitude")
    is_editor = serializers.SerializerMethodField("get_is_editor")
    can_delete = serializers.SerializerMethodField("get_can_delete")
    contestteam_set = ContestTeamSerialiser(read_only=True, many=True)
    has_open_tasks = serializers.SerializerMethodField()
    has_flown_contestants = serializers.SerializerMethodField()
    access_status = serializers.SerializerMethodField()
    available_token_grants = serializers.SerializerMethodField()
    current_token_assignment = serializers.SerializerMethodField()
    club_access_grants = serializers.SerializerMethodField()
    club_manager_memberships = serializers.SerializerMethodField()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.context.get("exclude_teams"):
            self.fields.pop("contestteam_set")

    def get_is_editor(self, contest) -> bool:
        return contest.id in self.context.get("editable_contest_ids", set())

    def get_can_delete(self, contest) -> bool:
        """Whether the requester has the "manage & delete" level on the contest (not counting superusers)."""
        return contest.id in self.context.get("deletable_contest_ids", set())

    @staticmethod
    def _has_location(contest) -> bool:
        # Contest.latitude/longitude fall back to 0.0 when the location is empty or unreadable, which would
        # put the contest in the sea off West Africa on every map
        return bool(contest.location) and (contest.latitude != 0.0 or contest.longitude != 0.0)

    def get_latitude(self, contest) -> Optional[float]:
        """Degrees; null when the contest has no location."""
        return contest.latitude if self._has_location(contest) else None

    def get_longitude(self, contest) -> Optional[float]:
        """Degrees; null when the contest has no location."""
        return contest.longitude if self._has_location(contest) else None

    def get_has_open_tasks(self, contest) -> bool:
        if hasattr(contest, "has_open_tasks_count"):
            return contest.has_open_tasks_count > 0
        now = datetime.datetime.now(datetime.timezone.utc)
        return contest.navigationtask_set.filter(
            allow_self_management=True, start_time__lte=now, finish_time__gte=now
        ).exists()

    def get_has_flown_contestants(self, contest) -> bool:
        if hasattr(contest, "has_flown_contestants_count"):
            return contest.has_flown_contestants_count > 0
        return contest.navigationtask_set.filter(contestant__contestanttrack__calculator_started=True).exists()

    def get_access_status(self, contest) -> dict:
        request = self.context.get("request")
        resolution = resolve_contest_access(contest, user=getattr(request, "user", None))
        return {
            "tier_code": resolution.tier_code,
            "tier_label": resolution.tier_label,
            "source_type": resolution.source_type,
            "source_id": resolution.source_id,
            "contestant_limit": resolution.contestant_limit,
            "contestants_used": resolution.contestants_used,
            "enforcement_mode": resolution.enforcement_mode,
            "token_grant_id": resolution.token_grant_id,
            "token_type_id": resolution.token_type_id,
            "package_contestant_limit": resolution.package_contestant_limit,
            "free_contestant_limit": resolution.free_contestant_limit,
            "contestant_limit_uses_free_default": resolution.contestant_limit_uses_free_default,
            "uses_more_advantageous_free_limits": resolution.uses_more_advantageous_free_limits,
            "allowed_task_type_groups": resolution.allowed_task_type_groups,
            "package_task_type_groups": resolution.package_task_type_groups,
            "free_task_type_groups": resolution.free_task_type_groups,
        }

    def get_current_token_assignment(self, contest) -> dict | None:
        # Matches the classic ContestDetailView's gating: only shown to someone who can manage
        # the contest, not every viewer with view_contest (its expiry date is a business detail
        # about the organizer's subscription, not something a public contest listing should leak).
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not user or not user.has_perm("display.change_contest", contest):
            return None
        assignment = getattr(contest, "contesttokenassignment", None)
        if assignment is None:
            return None
        return {
            "token_type_name": assignment.token_type.name,
            "assigned_at": assignment.assigned_at,
            "activated_at": assignment.activated_at,
            "expires_at": assignment.expires_at,
            "is_active_now": assignment.is_active_now,
        }

    def get_club_access_grants(self, contest) -> list[dict]:
        if not contest.organizing_club_id:
            return []
        grants = AccessGrant.objects.filter(club=contest.organizing_club, status=AccessGrant.ACTIVE).order_by(
            "-created_at"
        )
        return [
            {
                "tier_label": grant.get_tier_display(),
                "contestant_limit": grant.contestant_limit,
                "task_type_groups": grant.task_type_groups,
            }
            for grant in grants
        ]

    def get_club_manager_memberships(self, contest) -> list[dict]:
        # Same visibility rule as the classic view: only shown to someone who can manage the
        # contest, not every viewer with view_contest.
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not contest.organizing_club_id or not user or not user.has_perm("display.change_contest", contest):
            return []
        memberships = (
            ClubManagerMembership.objects.filter(club=contest.organizing_club, is_active=True)
            .select_related("user")
            .order_by("user__email")
        )
        return [{"email": membership.user.email, "role": membership.get_role_display()} for membership in memberships]

    @extend_schema_field(AvailableTokenGrantSerializer(many=True))
    def get_available_token_grants(self, contest):
        request = self.context.get("request")
        if not request or not getattr(request.user, "is_authenticated", False):
            return []
        grants = (
            UserTokenGrant.objects.filter(
                user=request.user,
                token_type__is_active=True,
                quantity_consumed__lt=models.F("quantity_total"),
            )
            .select_related("token_type")
            .order_by("-created_at")
        )
        return AvailableTokenGrantSerializer(grants, many=True).data

    @staticmethod
    def _parse_location(location) -> tuple[float, float] | None:
        try:
            latitude, longitude = [float(x) for x in location.split(",")]
        except (AttributeError, TypeError, ValueError):
            return None
        return latitude, longitude

    def _location_unchanged(self, coordinates: tuple[float, float]) -> bool:
        stored = self._parse_location(self.instance.location) if self.instance else None
        return stored is not None and all(math.isclose(a, b, abs_tol=1e-9) for a, b in zip(stored, coordinates))

    def validate(self, validated_data):
        # The country is looked up only on create or when the location changes. An update that resends the
        # unchanged location (the SPA's contest edit form sends it on every save) keeps the stored country, so that
        # an outage of the address lookup service does not block edits that have nothing to do with the location.
        coordinates = self._parse_location(validated_data.get("location"))
        if coordinates is not None:
            unchanged = self._location_unchanged(coordinates)
            if not (unchanged and self.instance.country):
                try:
                    validated_data["country"] = get_country_code_from_location(*coordinates)
                except CountryNotFoundException:
                    raise serializers.ValidationError(
                        f"The contest location {validated_data['location']} is not in a valid country",
                        code="invalid",
                    )
                except CountryLookupUnavailable:
                    if not unchanged:
                        raise serializers.ValidationError(
                            COUNTRY_LOOKUP_UNAVAILABLE_MESSAGE, code="country_lookup_unavailable"
                        )
                    # Filling in a country that was missing for an unchanged location can wait for a later save
                except Exception:
                    # As before: an unexpected lookup failure leaves the country as it is rather than failing the save
                    logger.exception("Unexpected error looking up the country of a contest location")
        method = validated_data.get("overall_result_method", getattr(self.instance, "overall_result_method", None))
        table = validated_data.get("standings_points_table", getattr(self.instance, "standings_points_table", None))
        if method == Contest.STANDINGS_POINTS and not table:
            raise serializers.ValidationError(
                {"standings_points_table": "An overall result by standings points needs a points table."}
            )
        return validated_data

    class Meta:
        model = Contest
        # Sharing with squadrons goes through the contest's squadrons action, which checks the membership
        exclude = ("shared_with_squadrons",)

    def validate_is_public(self, value):
        if not value and self.instance is not None:
            assert_contest_can_be_private(self.instance)
        return value

    def validate_standings_points_table(self, value):
        try:
            validate_points_table(value)
        except CoreValidationError as e:
            raise serializers.ValidationError(e.messages)
        return value

    def get_permissions_map(self, created):
        user = self.context["request"].user
        return {"change_contest": [user], "delete_contest": [user], "view_contest": [user]}

    def _in_audience(self, contest) -> bool:
        """
        Whether the requesting user is in the contest's audience. A list asks this of every contest, so the contests the user
        is in the audience of are looked up once for the whole request instead of once per contest.
        """
        ids = self.context.get("_audience_contest_ids")
        if ids is None:
            ids = set(audience_contests(self.context["request"].user).values_list("pk", flat=True))
            self.context["_audience_contest_ids"] = ids
        return contest.pk in ids

    @extend_schema_field(NavigationTasksLightSerialiser(many=True))
    def get_visiblenavigationtasks(self, contest):
        if self.context.get("exclude_tasks"):
            return []

        if self._in_audience(contest):
            tasks_queryset = contest.navigationtask_set.all()
        else:
            # Filter at the database level for non-viewable contests
            tasks_queryset = contest.navigationtask_set.filter(
                is_public=True, contest__is_public=True
            )

        serialiser = NavigationTasksLightSerialiser(tasks_queryset, many=True, read_only=True)
        return serialiser.data

    def get_registered(self, contest) -> bool:
        return contest.id in self.context.get("registered_contest_ids", set())

    def create(self, validated_data):
        instance: Contest = super().create(validated_data)
        instance.initialise(self.context["request"].user)
        return instance


class HighlightedContestSerialiser(serializers.ModelSerializer):
    contest = ContestSerialiser(read_only=True)

    class Meta:
        model = HighlightedContest
        fields = ("id", "contest", "start_time", "finish_time", "blurb")


class ContestParticipationSerialiser(ContestSerialiser):
    @extend_schema_field(NavigationTasksSummaryParticipationSerialiser(many=True))
    def get_visiblenavigationtasks(self, contest):
        viewable_contest = self._in_audience(contest)
        items = filter(
            lambda task: (
                task.allow_self_management
                and (viewable_contest or (task.is_public and contest.is_public))
            ),
            contest.navigationtask_set.all(),
        )
        serialiser = NavigationTasksSummaryParticipationSerialiser(
            items, many=True, read_only=True, context={"request": self.context["request"]}
        )
        return serialiser.data


class SelfManagementSerialiser(serializers.Serializer):
    starting_point_time = serializers.DateTimeField()
    contest_team = serializers.PrimaryKeyRelatedField(queryset=ContestTeam.objects.all())
    adaptive_start = serializers.BooleanField(required=False)
    wind_speed = serializers.FloatField(validators=[MaxValueValidator(40), MinValueValidator(0)])
    wind_direction = serializers.FloatField(validators=[MaxValueValidator(360), MinValueValidator(0)])
    declaration_payload = serializers.JSONField(required=False)
    flight_mode = serializers.ChoiceField(
        choices=FLIGHT_MODE_CHOICES,
        required=False,
        allow_null=True,
        help_text="Whether the pilot will fly a real aircraft or a flight simulator. The MSFS client and the phone apps are "
        "identified by the server and need not send it; the website must.",
    )


class SignupSerialiser(serializers.Serializer):
    def update(self, instance, validated_data):
        # Same locking as create(): replace_team deletes and recreates the registration and then re-points
        # contestants and scores, which must all happen or none of it.
        with transaction.atomic():
            Contest.objects.select_for_update().get(pk=self.context["contest"].pk)
            return self._update_locked(validated_data)

    def _update_locked(self, validated_data):
        request = self.context["request"]
        contest = self.context["contest"]  # type: Contest

        contest_team = validated_data.get("contest_team")
        if contest_team is None:
            raise ValidationError("contest_team is required when updating a registration")
        # Without this a caller could pass any ContestTeam pk and replace someone else's team.
        if contest_team.contest_id != contest.pk:
            raise ValidationError("That team is not registered for this contest")
        original_team = contest_team.team
        if request.user.person.pk != original_team.crew.member1_id:
            raise ValidationError("Only the pilot of a team can change its registration")
        teams = ContestTeam.objects.filter(
            Q(team__crew__member1=request.user.person.pk) | Q(team__crew__member2=request.user.person.pk),
            contest=contest,
        ).exclude(pk=contest_team.pk)
        if teams.exists():
            raise ValidationError(
                f"You are already signed up to the contest {contest} in a different team: {', '.join(str(item) for item in teams)}"
            )
        if validated_data["copilot_id"]:
            teams = ContestTeam.objects.filter(
                Q(team__crew__member1=validated_data["copilot_id"])
                | Q(team__crew__member2=validated_data["copilot_id"]),
                contest=contest,
            ).exclude(pk=contest_team.pk)
            if teams.exists():
                raise ValidationError(
                    f"The co-pilot is already signed up to the contest {contest} in a different team: {', '.join(str(item) for item in teams)}"
                )

        team = Team.get_or_create_from_signup(
            self.context["request"].user,
            validated_data["copilot_id"],
            validated_data["aircraft_registration"],
            validated_data["club_name"],
        )
        tracking_device = contest_team.tracking_device
        if tracking_device == TRACKING_COPILOT and team.crew.member2 is None:
            # Tracking the co-pilot's phone is meaningless (and get_tracker_id would crash) once the co-pilot
            # has been removed, so fall back to the default instead of copying the old setting.
            tracking_device = TRACKING_PILOT_AND_COPILOT
        new_contest_team = contest.replace_team(
            original_team,
            team,
            {
                "air_speed": validated_data["airspeed"],
                # Keep the tracker configuration the organizer may have set on the registration
                "tracking_service": contest_team.tracking_service,
                "tracking_device": tracking_device,
                "tracker_device_id": contest_team.tracker_device_id,
            },
        )

        return new_contest_team

    def create(self, validated_data):
        request = self.context["request"]
        contest = self.context["contest"]
        # Lock the contest row before materializing the team or checking capacity, and keep
        # both inside the same transaction - matches the established pattern in
        # ContestantTrack.set_calculator_started (contestant_track.py). Without this, two
        # concurrent public signups for the contest's last slot could both read the
        # pre-insert count, both pass assert_can_register_team, and both register.
        with transaction.atomic():
            Contest.objects.select_for_update().get(pk=contest.pk)
            team = Team.get_or_create_from_signup(
                self.context["request"].user,
                validated_data["copilot_id"],
                validated_data["aircraft_registration"],
                validated_data["club_name"],
            )

            # assert_can_register_team enforces the contest's resolved team-registration
            # capacity - imported elsewhere in this module's capacity checks but never
            # actually called here, so a contest at its registration limit had no cap
            # on new public signups.
            assert_can_register_team(contest, team)
            if ContestTeam.objects.filter(contest=contest, team=team).exists():
                raise ValidationError(f"Team {team} is already registered for contest {contest}")
            teams = ContestTeam.objects.filter(
                Q(team__crew__member1_id=request.user.person.pk) | Q(team__crew__member2_id=request.user.person.pk),
                contest=contest,
            )
            if teams.exists():
                raise ValidationError(
                    f"You are already signed up to the contest {contest} in a different team: {', '.join(str(item) for item in teams)}"
                )
            if validated_data["copilot_id"]:
                teams = ContestTeam.objects.filter(
                    Q(team__crew__member1=validated_data["copilot_id"])
                    | Q(team__crew__member2=validated_data["copilot_id"]),
                    contest=contest,
                )
                if teams.exists():
                    raise ValidationError(
                        f"The co-pilot is already signed up to the contest {contest} in a different team: {', '.join(str(item) for item in teams)}"
                    )
            return contest.replace_team(None, team, {"air_speed": validated_data["airspeed"]})

    aircraft_registration = serializers.CharField()
    club_name = serializers.CharField()
    copilot_id = serializers.PrimaryKeyRelatedField(queryset=Person.objects.all(), required=False, allow_null=True)
    airspeed = serializers.FloatField()
    contest_team = serializers.PrimaryKeyRelatedField(queryset=ContestTeam.objects.all(), required=False)

    def validate_copilot_id(self, value):
        request = self.context["request"]
        my_person = Person.objects.get(email=request.user.email)
        if my_person == value:
            raise ValidationError("You cannot choose yourself as co-pilot")
        return value


class TeamMemberSelectionSerialiser(serializers.Serializer):
    """
    One "pilot" or "copilot" entry in AdminTeamRegistrationSerialiser: a discriminated union of an
    existing Person id ("existing"), fields to create a new one ("create"), or - copilot only -
    no one at all ("skip"). Replaces RegisterTeamWizard's condition_dict-driven step branching
    (create_new_pilot/create_new_copilot) and its member1search/member1create form pair.
    """

    mode = serializers.ChoiceField(choices=("existing", "create", "skip"))
    person = serializers.PrimaryKeyRelatedField(queryset=Person.objects.all(), required=False)
    first_name = serializers.CharField(required=False, allow_blank=True)
    last_name = serializers.CharField(required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    phone = PhoneNumberField(required=False, allow_null=True, allow_blank=True)
    country = CountryField(required=False, allow_blank=True)
    # Only meaningful for mode="create" - an "existing" selection never mutates the matched
    # Person's picture, same non-mutation-on-reuse principle as aeroplane/club below.
    picture = serializers.ImageField(required=False, allow_null=True)


def _resolve_team_member(data: dict, *, allow_skip: bool) -> Optional[Person]:
    """
    Resolve one already-validated TeamMemberSelectionSerialiser dict (as it appears nested inside
    AdminTeamRegistrationSerialiser.validated_data) into a Person, or None for a skipped copilot.
    """
    mode = data["mode"]
    if mode == "skip":
        if not allow_skip:
            raise ValidationError("A pilot is required")
        return None
    if mode == "existing":
        person = data.get("person")
        if person is None:
            raise ValidationError("'person' is required when mode is 'existing'")
        return person
    if not data.get("first_name") or not data.get("last_name"):
        raise ValidationError("'first_name' and 'last_name' are required when mode is 'create'")
    email = data.get("email") or ""
    if email and Person.objects.filter(email__iexact=email).exists():
        # Person.save()'s pre_save signal (register_personal_tracker) already rejects this via
        # Person.validate(), but it raises django.core.exceptions.ValidationError, which DRF's
        # default exception handler doesn't translate to a 400 - it would otherwise surface as an
        # unhandled 500. Catching it here first gives a clean, expected 400 instead.
        raise ValidationError(f"A person with email {email} already exists")
    # RegisterTeamWizard's done() set validated=True on newly created persons (unlike the
    # default False used for persons auto-created during app API login) - carried over so an
    # admin-registered new pilot isn't mistaken for an unconfirmed app signup.
    return Person.objects.create(
        first_name=data["first_name"],
        last_name=data["last_name"],
        email=data.get("email", ""),
        phone=data.get("phone") or None,
        country=data.get("country") or "",
        picture=data.get("picture") or None,
        validated=True,
    )


class AeroplaneSelectionSerialiser(serializers.Serializer):
    registration = serializers.CharField()
    type = serializers.CharField(required=False, allow_blank=True)
    colour = serializers.CharField(required=False, allow_blank=True)
    # Only applied when this registration doesn't match an existing Aeroplane - see
    # get_or_create_aeroplane's non-mutation-on-reuse contract.
    picture = serializers.ImageField(required=False, allow_null=True)


class ClubSelectionSerialiser(serializers.Serializer):
    name = serializers.CharField()
    country = CountryField(required=False, allow_blank=True)
    # Only applied when this name doesn't match an existing Club - see get_or_create_club's
    # non-mutation-on-reuse contract.
    logo = serializers.ImageField(required=False, allow_null=True)


class AdminTeamRegistrationSerialiser(serializers.Serializer):
    """
    Admin team registration/edit - replaces RegisterTeamWizard. See
    display.services.team_registration.commit_team_registration for the atomicity/capacity/
    duplicate-registration enforcement this delegates to (all of which the wizard lacked), and the
    non-mutating-on-reuse fix for aeroplane/club fields.
    """

    contest_team = serializers.PrimaryKeyRelatedField(queryset=ContestTeam.objects.all(), required=False)
    pilot = TeamMemberSelectionSerialiser()
    copilot = TeamMemberSelectionSerialiser(required=False)
    aeroplane = AeroplaneSelectionSerialiser()
    club = ClubSelectionSerialiser()
    air_speed = serializers.FloatField()
    # RegisterTeamWizard's TrackingDataForm was a ModelForm, so Django's ModelChoiceField
    # rejected an invalid tracking_service/tracking_device value before it ever reached
    # ContestTeam.objects.create(); ChoiceField here (rather than a plain CharField) preserves
    # that validation for the API path.
    tracking_service = serializers.ChoiceField(choices=TrackingService.choices)
    tracking_device = serializers.ChoiceField(choices=TRACKING_DEVICES)
    tracker_device_id = serializers.CharField(required=False, allow_blank=True)

    def validate_contest_team(self, value):
        contest = self.context["contest"]
        if value.contest_id != contest.pk:
            raise ValidationError("This registration does not belong to the selected contest")
        return value

    def create(self, validated_data):
        from display.services.team_registration import (
            commit_team_registration,
            get_or_create_aeroplane,
            get_or_create_club,
        )

        contest = self.context["contest"]
        contest_team = validated_data.get("contest_team")
        original_team = contest_team.team if contest_team else None

        tracking_data = {
            "air_speed": validated_data["air_speed"],
            "tracking_service": validated_data["tracking_service"],
            "tracking_device": validated_data["tracking_device"],
            "tracker_device_id": validated_data.get("tracker_device_id", ""),
        }

        try:
            # A "create" mode pilot/copilot materializes a new Person row before
            # commit_team_registration's own atomic block even starts - wrap this whole method in
            # one transaction so a capacity/duplicate rejection there rolls that Person back too,
            # instead of leaving an orphaned, team-less Person behind (same atomicity bug as
            # RegisterTeamWizard.done(), just one step earlier).
            with transaction.atomic():
                pilot = _resolve_team_member(validated_data["pilot"], allow_skip=False)
                copilot_data = validated_data.get("copilot")
                copilot = _resolve_team_member(copilot_data, allow_skip=True) if copilot_data else None

                aeroplane_data = validated_data["aeroplane"]
                aeroplane = get_or_create_aeroplane(
                    aeroplane_data["registration"],
                    defaults={
                        "type": aeroplane_data.get("type", ""),
                        "colour": aeroplane_data.get("colour", ""),
                        "picture": aeroplane_data.get("picture") or None,
                    },
                )
                club_data = validated_data["club"]
                club = get_or_create_club(
                    club_data["name"],
                    defaults={"country": club_data.get("country", ""), "logo": club_data.get("logo") or None},
                )

                return commit_team_registration(
                    contest,
                    pilot=pilot,
                    copilot=copilot,
                    aeroplane=aeroplane,
                    club=club,
                    tracking_data=tracking_data,
                    original_team=original_team,
                )
        except CoreValidationError as exc:
            raise ValidationError(exc.messages if hasattr(exc, "messages") else str(exc))


class ContestTeamManagementSerialiser(CrewContactContestMixin, serializers.ModelSerializer):
    contest = ContestParticipationSerialiser(read_only=True)
    team = TeamNestedSerialiser(read_only=True)
    can_edit = serializers.BooleanField(read_only=True)

    class Meta:
        model = ContestTeam
        fields = "__all__"


class ContestTeamNestedSerialiser(CrewContactContestMixin, serializers.ModelSerializer):
    team = TeamNestedSerialiser()

    class Meta:
        model = ContestTeam
        fields = "__all__"


class ScorecardSerialiser(serializers.ModelSerializer):
    task_type = serializers.SerializerMethodField()

    class Meta:
        model = Scorecard
        fields = ("name", "task_type")

    def get_task_type(self, instance) -> list:
        return instance.task_type


class GateScoreSerialiser(serializers.Serializer):
    # Phase 2e of the scorecard-system review roadmap: GateScore is no longer a database
    # table - this reads/writes Scorecard.config["gates"][gate_type] via GateScoreValue
    # (models/scorecard_and_gate_score.py) instead, but keeps the exact same field set (minus
    # bad_course_crossing_penalty, confirmed fully dead - zero read sites anywhere, zero
    # frontend references under any name) so the API's gatescore_set shape - and every
    # existing consumer of it, frontend included - is unchanged. All required=False except
    # gate_type, matching the previous ModelSerializer's auto-generated required-ness (every
    # GateScore column had a default, gate_type didn't).
    gate_type = serializers.ChoiceField(choices=GATE_TYPES)
    extended_gate_width = serializers.FloatField(required=False)
    bad_crossing_extended_gate_penalty = serializers.FloatField(required=False)
    graceperiod_before = serializers.FloatField(required=False)
    graceperiod_after = serializers.FloatField(required=False)
    maximum_penalty = serializers.FloatField(required=False)
    penalty_per_second = serializers.FloatField(required=False)
    missed_penalty = serializers.FloatField(required=False)
    missed_procedure_turn_penalty = serializers.FloatField(required=False)
    backtracking_after_steep_gate_grace_period_seconds = serializers.FloatField(required=False)
    backtracking_before_gate_grace_period_nm = serializers.FloatField(required=False)
    backtracking_after_gate_grace_period_nm = serializers.FloatField(required=False)
    # Scorecard Phase 3: previously only used internally (views.py's _extract_values_from_form)
    # to decide which fields the legacy Django form even rendered - exposed here read-only so
    # the new React scorecard editor can use it to group fields into "commonly edited" vs
    # "advanced" instead of hiding the rest outright (the bug that made Landing/Poker Run's
    # organizer pages show nothing at all - see GateScoreValue.visible_fields).
    visible_fields = serializers.ListField(child=serializers.CharField(), read_only=True)

    def create(self, validated_data):
        raise NotImplementedError("Gate scores are only ever nested under ScorecardNestedSerialiser")

    def update(self, instance, validated_data):
        raise NotImplementedError("Gate scores are only ever nested under ScorecardNestedSerialiser")


class ScorecardNestedSerialiser(serializers.ModelSerializer):
    # source="gate_scores": Scorecard no longer has a real `gatescore_set` reverse-FK
    # manager (Phase 2e) - DRF calls a zero-arg-callable `source` automatically, so this
    # reads instance.gate_scores() (models/scorecard_and_gate_score.py, config-backed,
    # already sorted by gate_type) instead. Kept the `gatescore_set` field *name* so the API
    # response shape - and every existing consumer of it - is unchanged.
    # required=False: a scalar-only PUT (no gate changes at all) shouldn't have to include an
    # empty gatescore_set just to pass validation - update() below defaults the corresponding
    # validated_data key the same way.
    gatescore_set = GateScoreSerialiser(many=True, source="gate_scores", required=False)
    corridor_width = serializers.FloatField(read_only=True)
    task_type = serializers.SerializerMethodField()
    # Scorecard Phase 3: see the matching comment on GateScoreSerialiser.visible_fields - same
    # reasoning, scorecard-level instead of per-gate.
    visible_fields = serializers.ListField(child=serializers.CharField(), read_only=True)

    # Phase 2 of the scorecard-system review roadmap moved these 26 fields off of real
    # Scorecard columns and into Scorecard.config (see ConfigField in
    # models/scorecard_and_gate_score.py) - they no longer show up in
    # model._meta.get_fields(), so ModelSerializer's `exclude`-based auto-introspection (the
    # previous approach here) would silently drop every one of them from the API, while
    # picking up their renamed-out-of-the-way `legacy_*` columns instead. They're declared
    # explicitly here, with the same DRF field types the auto-generated fields used to have,
    # so the API's exposed shape and write behavior are unchanged. `below_minimum_altitude_penalty`
    # / `below_minimum_altitude_maximum_penalty` are not carried forward - confirmed fully
    # dead (zero read sites), dropped rather than migrated.
    #
    # All required=False: every one of these had a Django `default=` on the real column, and
    # ModelSerializer auto-generates required=False for any field with a model-level default
    # - explicit declarations need to say so themselves, or a PUT that omits one (this view
    # doesn't set partial=True) would 400 instead of leaving the stored value alone, unlike
    # before this migration.
    backtracking_penalty = serializers.FloatField(required=False)
    backtracking_bearing_difference = serializers.FloatField(required=False)
    backtracking_grace_time_seconds = serializers.FloatField(required=False)
    backtracking_maximum_penalty = serializers.FloatField(required=False)
    backtracking_penalty_percentage = serializers.FloatField(required=False, allow_null=True, min_value=0, max_value=100)
    prohibited_zone_penalty = serializers.FloatField(required=False)
    prohibited_zone_grace_time = serializers.FloatField(required=False)
    prohibited_zone_maximum = serializers.FloatField(required=False)
    penalty_zone_grace_time = serializers.FloatField(required=False)
    penalty_zone_penalty_per_second = serializers.FloatField(required=False)
    penalty_zone_maximum = serializers.FloatField(required=False)
    corridor_grace_time = serializers.IntegerField(required=False)
    corridor_outside_penalty = serializers.FloatField(required=False)
    corridor_maximum_penalty = serializers.FloatField(required=False)
    corridor_maximum_penalty_is_per_leg = serializers.BooleanField(required=False)
    anr_route_to_sp_penalty = serializers.FloatField(required=False)
    anr_route_from_fp_penalty = serializers.FloatField(required=False)
    compulsory_timing_tolerance_seconds = serializers.IntegerField(required=False)
    compulsory_timing_penalty_per_second = serializers.FloatField(required=False, validators=[MinValueValidator(0)])
    turnpoint_hunt_time_gate_value = serializers.FloatField(required=False, validators=[MinValueValidator(0)])
    maximum_task_duration_minutes = serializers.IntegerField(required=False, allow_null=True)
    maximum_task_duration_penalty = serializers.FloatField(required=False)
    fuel_deadline_penalty = serializers.FloatField(required=False)
    duration_normalization_policy = serializers.ChoiceField(
        choices=DURATION_NORMALIZATION_POLICIES, required=False, allow_blank=True
    )
    duration_residual_fuel_required = serializers.BooleanField(required=False)
    duration_landing_area_penalty_percent = serializers.FloatField(
        required=False, validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    circle_radius_min_m = serializers.FloatField(required=False)
    circle_radius_max_m = serializers.FloatField(required=False)
    circle_altitude_band_ft = serializers.FloatField(required=False, validators=[MinValueValidator(0)])
    circle_altitude_penalty_percent = serializers.FloatField(
        required=False, validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    circle_centre_outside_penalty_percent = serializers.FloatField(
        required=False, validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    speed_keeping_enabled = serializers.BooleanField(required=False)
    speed_keeping_tolerance_kt = serializers.FloatField(required=False)
    speed_keeping_penalty_per_kt = serializers.FloatField(required=False)
    speed_term_value = serializers.FloatField(required=False, validators=[MinValueValidator(0)])
    # min_value=0: see the matching comment in admin.py's ScorecardAdminForm.
    turnpoint_hunt_sequence_bonus = serializers.FloatField(required=False, validators=[MinValueValidator(0)])
    observation_hidden_gate_value = serializers.FloatField(required=False, validators=[MinValueValidator(0)])
    observation_photo_penalty = serializers.FloatField(required=False, validators=[MinValueValidator(0)])
    observation_photo_value = serializers.FloatField(required=False, validators=[MinValueValidator(0)])
    observation_photo_full_tolerance_mm = serializers.FloatField(
        required=False, allow_null=True, validators=[MinValueValidator(0)]
    )
    observation_photo_half_tolerance_mm = serializers.FloatField(
        required=False, allow_null=True, validators=[MinValueValidator(0)]
    )
    # How the task score is made (display.services.task_scoring). Blank/null: the default of the task's type.
    scoring_model = serializers.ChoiceField(choices=SCORING_MODELS, required=False, allow_blank=True, allow_null=True)
    qmax_policy = serializers.ChoiceField(choices=QMAX_POLICIES, required=False, allow_blank=True, allow_null=True)
    task_value = serializers.FloatField(required=False, allow_null=True)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        instance = getattr(self, "instance", None)
        task = getattr(instance, "navigation_task_override", None) if instance is not None else None
        default_model = stored_task_type(task).scoring_model if task is not None else SCORING_PENALTIES
        model = attrs.get("scoring_model") or (instance.scoring_model if instance is not None else None) or default_model
        task_value = attrs.get("task_value", instance.task_value if instance is not None else None)
        if model == SCORING_QUALITY and task_value is not None:
            problem = validate_task_value(task_value)
            if problem:
                raise serializers.ValidationError({"task_value": problem})
        return attrs

    class Meta:
        model = Scorecard
        read_only_fields = ["task_type"]
        fields = (
            "shortcut_name",
            "valid_from",
            "free_text",
            "score_sorting_direction",
            "initial_score",
            "task_type",
            "corridor_width",
            "gatescore_set",
            "visible_fields",
            "backtracking_penalty",
            "backtracking_bearing_difference",
            "backtracking_grace_time_seconds",
            "backtracking_maximum_penalty",
            "backtracking_penalty_percentage",
            "prohibited_zone_penalty",
            "prohibited_zone_grace_time",
            "prohibited_zone_maximum",
            "penalty_zone_grace_time",
            "penalty_zone_penalty_per_second",
            "penalty_zone_maximum",
            "corridor_grace_time",
            "corridor_outside_penalty",
            "corridor_maximum_penalty",
            "corridor_maximum_penalty_is_per_leg",
            "anr_route_to_sp_penalty",
            "anr_route_from_fp_penalty",
            "compulsory_timing_tolerance_seconds",
            "compulsory_timing_penalty_per_second",
            "turnpoint_hunt_time_gate_value",
            "maximum_task_duration_minutes",
            "maximum_task_duration_penalty",
            "fuel_deadline_penalty",
            "duration_normalization_policy",
            "duration_residual_fuel_required",
            "duration_landing_area_penalty_percent",
            "circle_radius_min_m",
            "circle_radius_max_m",
            "circle_altitude_band_ft",
            "circle_altitude_penalty_percent",
            "circle_centre_outside_penalty_percent",
            "speed_keeping_enabled",
            "speed_keeping_tolerance_kt",
            "speed_keeping_penalty_per_kt",
            "speed_term_value",
            "turnpoint_hunt_sequence_bonus",
            "observation_hidden_gate_value",
            "observation_photo_penalty",
            "observation_photo_value",
            "observation_photo_full_tolerance_mm",
            "observation_photo_half_tolerance_mm",
            "scoring_model",
            "qmax_policy",
            "task_value",
        )

    def get_task_type(self, instance) -> list:
        return instance.task_type

    def create(self, validated_data):
        raise NotImplementedError("Manually creating scorecards is not supported")

    def update(self, instance, validated_data):
        # "gate_scores", not "gatescore_set": the field's source= remaps the *validated_data*
        # key (the wire-format/input key clients send is still "gatescore_set" - see
        # get_value(), which keys off field_name, not source). Now that the field is
        # required=False, a scalar-only PUT that omits gatescore_set entirely leaves this key
        # absent from validated_data too - default to an empty list rather than KeyError.
        gate_scores = validated_data.pop("gate_scores", [])
        # instance.save(), not a queryset .update(): the latter skips pre_save/post_save
        # entirely, so update_contestant_initial_score (propagates an initial_score delta
        # onto every contestant track) and sync_scorecard_sorting_direction (mirrors
        # score_sorting_direction onto the linked TaskTest/Task) never ran - editing a
        # scorecard via the API silently left contestant scores un-adjusted and
        # results-sorting stale, while the admin/form path (which does use save()) was
        # correct.
        for field_name, value in validated_data.items():
            setattr(instance, field_name, value)
        # Phase 2e: gates are merged into Scorecard.config["gates"] directly instead of
        # being written to individual GateScore rows - same semantics as before (only
        # existing gate types are updated, unknown ones are silently skipped rather than
        # creating a new gate type via the API; only the fields present in each incoming
        # gate dict are overwritten, so a partial=True PUT touching one field still leaves
        # the rest of that gate's config alone). One instance.save() at the end covers both
        # the scalar fields and every gate change - still fires
        # bump_gate_scorecard_cache_version (display/signals.py) exactly once.
        gates = instance.config.get("gates", {})
        for gate in gate_scores:
            gate_type = gate["gate_type"]
            if gate_type not in gates:
                continue
            gates[gate_type].update(
                {field_name: value for field_name, value in gate.items() if field_name != "gate_type"}
            )
        instance.save()
        return instance


class DangerLevelSerialiser(serializers.Serializer):
    danger_level = serializers.FloatField()
    accumulated_score = serializers.FloatField()

    def create(self, validated_data):
        pass

    def update(self, instance, validated_data):
        pass


class GateScoreIfCrossedNowSerialiser(serializers.Serializer):
    seconds_to_planned_crossing = serializers.FloatField()
    estimated_crossing_offset = serializers.FloatField()
    estimated_score = serializers.FloatField()
    waypoint_name = serializers.CharField()
    final = serializers.BooleanField(required=False)
    missed = serializers.BooleanField(required=False)
    expected_time = serializers.DateTimeField(required=False)
    position_time = serializers.DateTimeField(required=False)

    def create(self, validated_data):
        pass

    def update(self, instance, validated_data):
        pass


class PositionSerialiser(serializers.Serializer):
    """
    {
        "0": {
            "time": "2015-01-01T07:15:54Z",
            "altitude": 177.7005608388,
            "battery_level": 1,
            "contestant": "310",
            "course": 0,
            "device_id": "2017_101",
            "latitude": 48.10305,
            "longitude": 16.93245,
            "navigation_task": "31",
            "speed": 0
        }
    }
    """

    def create(self, validated_data):
        pass

    def update(self, instance, validated_data):
        pass

    latitude = serializers.FloatField()
    longitude = serializers.FloatField()
    altitude = serializers.FloatField()
    time = serializers.DateTimeField()
    progress = serializers.FloatField()
    device_id = serializers.CharField()
    course = serializers.FloatField()
    position_id = serializers.IntegerField()
    interpolated = serializers.BooleanField(required=False)


class GpxTrackSerialiser(serializers.Serializer):
    def update(self, instance, validated_data):
        pass

    def create(self, validated_data):
        pass

    track_file = serializers.CharField(write_only=True, required=True, help_text="Base64 encoded gpx track file")

    def validate_track_file(self, value):
        if value:
            try:
                base64.decodebytes(bytes(value, "utf-8"))
            except Exception:
                raise ValidationError("track_file must be in a valid base64 string format.")
        return value


class RecalculateWithStartTimeSerialiser(serializers.Serializer):
    def update(self, instance, validated_data):
        pass

    def create(self, validated_data):
        pass

    starting_point_time = serializers.DateTimeField(
        write_only=True, required=True, help_text="The new time the contestant is expected to cross the starting point"
    )


class ApplyQuarantinePenaltySerialiser(serializers.Serializer):
    def update(self, instance, validated_data):
        pass

    def create(self, validated_data):
        pass

    points = serializers.FloatField(write_only=True, required=False, default=100.0)
    reason = serializers.CharField(write_only=True, required=False, allow_blank=True, default="")
    category = serializers.ChoiceField(
        write_only=True,
        required=False,
        default="quarantine",
        choices=["quarantine", "fuel", "instructions", "observation", "map"],
    )
    percentage = serializers.FloatField(
        write_only=True,
        required=False,
        allow_null=True,
        default=None,
        min_value=0,
        max_value=100,
        help_text="Instead of points: a percentage (50 is 50%) of the final task score, for tasks with a normalised "
        "(quality) task score. A quarantine breach is 100.",
    )


class AssignPlayingCardSerialiser(serializers.Serializer):
    def update(self, instance, validated_data):
        pass

    def create(self, validated_data):
        pass

    waypoint_index = serializers.IntegerField(write_only=True, required=True)
    card = serializers.CharField(
        write_only=True,
        required=True,
        help_text="A two-character playing card code (e.g. 'AS'), or 'random' to draw a random unused card.",
    )


class QuickAddContestantSerialiser(serializers.Serializer):
    def update(self, instance, validated_data):
        pass

    def create(self, validated_data):
        pass

    contest_team = serializers.IntegerField(write_only=True, required=True)
    starting_point_time = serializers.DateTimeField(
        write_only=True, required=True, help_text="The time the contestant is expected to cross the starting point"
    )
    adaptive_start = serializers.BooleanField(write_only=True, required=False, default=False)


class DuplicateNavigationTaskSerialiser(serializers.Serializer):
    """What the copy of a navigation task gets that the original does not decide: where it goes, its name, route and times."""

    contest = serializers.IntegerField()
    name = serializers.CharField(max_length=200)
    editable_route = serializers.IntegerField()
    start_time = serializers.DateTimeField(required=False)
    finish_time = serializers.DateTimeField(required=False)


class NavigationTaskDetailsUpdateSerialiser(serializers.ModelSerializer):
    """
    Mirrors NavigationTaskForm's editable field set (views.py's NavigationTaskUpdateView),
    excluding original_scorecard (disabled once the task exists, same as the classic form) and
    task_subtype (the form gates its choices by the user's visible task-type families - not worth
    replicating here until this action needs to support changing it).

    The task type's own settings kept in NavigationTask.task_config are set here as well: today only 2.A1's Tmax, the
    longest time allowed from SP to FP, in seconds (null removes the limit).
    """

    curve_navigation_tmax_seconds = serializers.IntegerField(
        required=False, allow_null=True, min_value=1, write_only=True
    )

    def validate(self, attrs):
        if (
            "calculation_delay_minutes" in attrs
            and self.instance is not None
            and attrs["calculation_delay_minutes"] != self.instance.calculation_delay_minutes
        ):
            flying = self.instance.contestants_being_tracked()
            if flying:
                # A calculator that is restarted reads the new delay, and the pilot's app follows it at once: a shorter
                # delay would show positions and scores of a flight in progress earlier than the delay promised
                raise serializers.ValidationError(
                    {
                        "calculation_delay_minutes": (
                            f"The calculation delay cannot be changed while flights are being tracked ({len(flying)} "
                            "now). Change it when their tracking windows and the delay after them have ended."
                        )
                    }
                )
        if "curve_navigation_tmax_seconds" in attrs and self.instance is not None:
            if self.instance.effective_task_subtype != CURVE_NAVIGATION_TIME_ESTIMATION:
                raise serializers.ValidationError(
                    {"curve_navigation_tmax_seconds": "Tmax is only set for curve navigation with time estimation."}
                )
        return super().validate(attrs)

    def update(self, instance, validated_data):
        if "curve_navigation_tmax_seconds" in validated_data:
            tmax_seconds = validated_data.pop("curve_navigation_tmax_seconds")
            task_config = dict(instance.task_config or {})
            if tmax_seconds:
                task_config["curve_navigation_tmax_seconds"] = tmax_seconds
            else:
                task_config.pop("curve_navigation_tmax_seconds", None)
            validated_data["task_config"] = task_config
        return super().update(instance, validated_data)

    class Meta:
        model = NavigationTask
        fields = (
            "curve_navigation_tmax_seconds",
            "name",
            "start_time",
            "finish_time",
            "display_background_map",
            "display_secrets",
            "minutes_to_starting_point",
            "planning_time",
            "minutes_to_landing",
            "wind_speed",
            "wind_direction",
            "allow_self_management",
            "simulator_policy",
            "allow_observation_registration",
            "show_live_score_in_app",
            "calculation_delay_minutes",
            "notify_managers_on_start",
            "notify_managers_on_finish",
        )
        extra_kwargs = {field: {"required": False} for field in fields}


class FlightOrderConfigurationSerialiser(serializers.ModelSerializer):
    """
    Mirrors FlightOrderConfigurationForm's field set and validation (views.py's
    update_flight_order_configurations/FlightOrderConfigurationForm.clean_map_source/clean).
    map_source is declared as a plain CharField (not letting ModelSerializer auto-generate a
    ChoiceField from the model field's static get_map_choices default) because the valid set is
    per-navigation-task - see validate() below, which checks it against
    get_available_map_source_definitions_for_navigation_task the same way the classic form did,
    and cross-validates map_zoom_level against the resolved source's min/max zoom.
    """

    map_source = serializers.CharField(required=False, allow_blank=True)

    class Meta:
        model = FlightOrderConfiguration
        exclude = ("navigation_task",)
        extra_kwargs = {
            field.name: {"required": False}
            for field in FlightOrderConfiguration._meta.get_fields()
            if field.name != "navigation_task" and not field.is_relation
        }

    def validate(self, attrs):
        map_source = attrs.get("map_source", getattr(self.instance, "map_source", None))
        if not map_source:
            return attrs
        navigation_task = self.instance.navigation_task
        request = self.context.get("request")
        valid_keys = {
            definition["key"]
            for definition in get_available_map_source_definitions_for_navigation_task(
                navigation_task,
                getattr(request, "user", None),
                uploaded_maps=navigation_task.get_available_user_maps(),
            )
        }
        if map_source not in valid_keys:
            raise ValidationError({"map_source": "Select a valid choice. That choice is not one of the available choices."})
        map_zoom_level = attrs.get("map_zoom_level", getattr(self.instance, "map_zoom_level", None))
        if map_zoom_level is not None:
            try:
                validate_map_zoom_level(map_source, None, map_zoom_level)
            except CoreValidationError as exc:
                raise ValidationError({"map_zoom_level": str(exc.message if hasattr(exc, "message") else exc)})
        from display.flight_order_and_maps.generate_flight_orders import flight_order_map_memory_error

        configuration = copy.copy(self.instance)
        for field_name, value in attrs.items():
            setattr(configuration, field_name, value)
        if error := flight_order_map_memory_error(navigation_task, configuration):
            raise ValidationError({"map_zoom_level": error})
        return attrs


MAX_PREPARED_MAP_SPEEDS = 20


class SpeedMapsSerialiser(serializers.Serializer):
    """Which air speeds, in which wind, to make the flight order's map for, as one document (to print in advance)."""

    def create(self, validated_data):
        pass

    def update(self, instance, validated_data):
        pass

    speeds = serializers.ListField(
        child=serializers.FloatField(min_value=20, max_value=400),
        min_length=1,
        max_length=MAX_PREPARED_MAP_SPEEDS,
        help_text="Air speeds in knots, one map each.",
    )
    wind_speed = serializers.FloatField(min_value=0, max_value=100, help_text="Knots")
    wind_direction = serializers.FloatField(min_value=0, max_value=360, help_text="Degrees the wind blows from")

    def validate(self, attrs):
        slowest = min(attrs["speeds"])
        # The gate times are planned at the ground speed, which the wind must leave positive on every leg
        if attrs["wind_speed"] >= slowest:
            raise ValidationError(
                {"wind_speed": f"The wind speed must be lower than the slowest air speed ({slowest:g} knots)."}
            )
        return attrs


class GenerateNavigationTaskMapSerialiser(serializers.Serializer):
    """
    Mirrors the now-deleted classic MapForm's field set - the REST equivalent of the
    now-deleted get_navigation_task_map view's POST handling. Unlike
    FlightOrderConfigurationSerialiser, this isn't backed by a model - it's a one-off action's
    input, not persisted state - so every field is required with the same defaults MapForm itself
    used.
    """

    def create(self, validated_data):
        pass

    def update(self, instance, validated_data):
        pass

    size = serializers.ChoiceField(choices=MAP_SIZES, default=MAP_SIZES[0][0])
    orientation = serializers.ChoiceField(choices=ORIENTATIONS, default=LANDSCAPE)
    plot_track_between_waypoints = serializers.BooleanField(default=True)
    include_meridians_and_parallels_lines = serializers.BooleanField(default=True)
    scale = serializers.ChoiceField(choices=SCALES, default=SCALE_TO_FIT)
    map_source = serializers.CharField()
    include_openaip_overlay = serializers.BooleanField(default=False)
    zoom_level = serializers.IntegerField(default=12)
    dpi = serializers.IntegerField(min_value=100, max_value=300, default=300)
    line_width = serializers.FloatField(min_value=0.1, max_value=10, default=0.5)
    colour = serializers.CharField(max_length=7, default="#0000ff")

    def validate(self, attrs):
        navigation_task = self.context["navigation_task"]
        request = self.context.get("request")
        valid_keys = {
            definition["key"]
            for definition in get_available_map_source_definitions_for_navigation_task(
                navigation_task,
                getattr(request, "user", None),
                uploaded_maps=navigation_task.get_available_user_maps(),
            )
        }
        if attrs["map_source"] not in valid_keys:
            raise ValidationError({"map_source": "Select a valid choice. That choice is not one of the available choices."})
        try:
            validate_map_zoom_level(attrs["map_source"], None, attrs["zoom_level"])
        except CoreValidationError as exc:
            raise ValidationError({"zoom_level": str(exc.message if hasattr(exc, "message") else exc)})
        return attrs


class BatchUpdateContestantsSerialiser(serializers.Serializer):
    def update(self, instance, validated_data):
        pass

    def create(self, validated_data):
        pass

    contestant_ids = serializers.ListField(child=serializers.IntegerField(), write_only=True, required=True)
    update_wind = serializers.BooleanField(write_only=True, required=False, default=False)
    wind_speed = serializers.FloatField(write_only=True, required=False, min_value=0, max_value=40, allow_null=True)
    wind_direction = serializers.FloatField(
        write_only=True, required=False, min_value=0, max_value=360, allow_null=True
    )
    shift_times = serializers.BooleanField(write_only=True, required=False, default=False)
    time_shift_minutes = serializers.FloatField(
        write_only=True, required=False, allow_null=True, min_value=-2880, max_value=2880
    )

    def validate(self, attrs):
        if attrs.get("update_wind") and (attrs.get("wind_speed") is None or attrs.get("wind_direction") is None):
            raise serializers.ValidationError("Give both the wind speed and the wind direction to update the wind.")
        if attrs.get("shift_times") and attrs.get("time_shift_minutes") is None:
            raise serializers.ValidationError("Give the number of minutes to shift the times by.")
        if not attrs.get("update_wind") and not attrs.get("shift_times"):
            raise serializers.ValidationError("Choose what to update: the wind, the times, or both.")
        return attrs


class FlightRulesCheckSerialiser(serializers.Serializer):
    """The settings of the scheduling form that the rules of a run use (the defaults are the form's)."""

    def update(self, instance, validated_data):
        pass

    def create(self, validated_data):
        pass

    minutes_between_contestants_at_start = serializers.IntegerField(min_value=0, max_value=1440, default=5)
    minutes_between_contestants_at_finish = serializers.IntegerField(min_value=0, max_value=1440, default=2)
    minutes_for_aircraft_switch = serializers.IntegerField(min_value=0, max_value=1440, default=30)
    minutes_for_tracker_switch = serializers.IntegerField(min_value=0, max_value=1440, default=15)
    minutes_for_crew_switch = serializers.IntegerField(min_value=0, max_value=1440, default=15)
    tracker_lead_time_minutes = serializers.IntegerField(min_value=0, max_value=1440, default=15)
    contestant = serializers.IntegerField(required=False, allow_null=True, default=None)


class ContestantTrackWithTrackPointsSerialiser(serializers.ModelSerializer):
    """
    Used for output to the frontend
    """

    track = PositionSerialiser(many=True, read_only=True)

    class Meta:
        model = ContestantTrack
        fields = "__all__"


class PlayingCardSerialiser(serializers.ModelSerializer):
    class Meta:
        model = PlayingCard
        fields = "__all__"


class SharingSerialiser(serializers.Serializer):
    def create(self, validated_data):
        pass

    def update(self, instance, validated_data):
        pass

    PUBLIC = "public"
    PRIVATE = "private"
    VISIBILITIES = ((PUBLIC, "Public"), (PRIVATE, "Private"))
    visibility = serializers.ChoiceField(choices=VISIBILITIES)


class ContestantTrackSerialiser(serializers.ModelSerializer):
    """
    Used for output to the frontend
    """

    contest_summary = serializers.SerializerMethodField()

    def get_contest_summary(self, obj) -> Optional[float]:
        try:
            team = obj.contestant.team
            contest = obj.contestant.navigation_task.contest
            # Optimize by checking if the relation is already prefetched
            if hasattr(team, "_prefetched_objects_cache") and "contestsummary_set" in team._prefetched_objects_cache:
                for summary in team.contestsummary_set.all():
                    if summary.contest_id == contest.id:
                        return summary.points
                return None
            else:
                return obj.contest_summary
        except ObjectDoesNotExist:
            return None

    class Meta:
        model = ContestantTrack
        fields = "__all__"


# The fields of a contestant in the API, an allow-list: a new model field is not public until it is added here. Exactly
# what the website and the apps read or write today. Left out: predefined_gate_times, annotation_index (internal
# housekeeping), has_been_tracked_by_simulator (is_simulator_flight says it), self_registered and scorecard_rules (read
# by nobody). tracker_device_id is written by organisers and read back only in the organiser's view (see
# display.services.hidden_route_data.organiser_view_requested).
CONTESTANT_FIELDS = (
    "id",
    "pk",
    "navigation_task",
    "contest_id",
    "team",
    "contestant_number",
    "takeoff_time",
    "minutes_to_starting_point",
    "finished_by_time",
    "tracker_start_time",
    "landing_time",
    "adaptive_start",
    "air_speed",
    "wind_speed",
    "wind_direction",
    "track_version",
    "score_version",
    "tracking_service",
    "tracking_device",
    "tracker_device_id",
    "tracker_id_display",
    "competition_class_longform",
    "competition_class_shortform",
    "gate_times",
    "declaration_payload",
    "declaration_status",
    "has_locked_absolute_declaration",
    "schedule_locked",
    "default_map_url",
    "has_crossed_starting_line",
    "first_position_time",
    "last_position_time",
    "calculator_finished",
    "overlap_warnings",
    "overlapping_tasks",
    "flight_mode",
    "is_simulator_flight",
    "is_test_flight",
    "blocked_positions_at",
    "mock_positions_at",
)
# Only in the organiser's view
CONTESTANT_ORGANISER_FIELDS = ("tracker_device_id",)


class ContestantSerialiser(serializers.ModelSerializer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.context.get("exclude_overlaps"):
            self.fields.pop("overlap_warnings", None)
            self.fields.pop("overlapping_tasks", None)

    # ModelSerializer only auto-exposes the model field name ("id"), not the .pk alias every
    # frontend consumer of this payload (navigation-task-detail's ContestantRow and friends)
    # actually reads - without this, contestant.pk is silently undefined everywhere in React,
    # producing URLs like ".../flightordersprogress/?contestant_pk=undefined" and an edit-modal
    # open(undefined) call that opens create mode instead.
    pk = serializers.ReadOnlyField()
    # Declared (flight_mode) or, for older flights, tracked by the simulator: what the simulator badge shows.
    is_simulator_flight = serializers.ReadOnlyField()
    # A generated test flight (display.services.test_flights): the pages label it, nobody sets it through the API.
    is_test_flight = serializers.BooleanField(read_only=True)

    class Meta:
        model = Contestant
        fields = CONTESTANT_FIELDS

    def to_representation(self, instance):
        data = super().to_representation(instance)
        self._limit_tracker_contact(data, instance)
        if not is_organiser_view(self.context):
            self._limit_to_public(data, instance)
        return data

    def _limit_to_public(self, data, instance) -> None:
        """What everybody may see (display.services.hidden_route_data): no tracker device id, nothing of hidden gates."""
        if not (
            self.context.get(TRACKER_DEVICE_ID_FOR_MANAGERS)
            and viewer_manages_contest(self.context, instance.navigation_task.contest)
        ):
            for key in CONTESTANT_ORGANISER_FIELDS:
                data.pop(key, None)
            # The tracker display names the device too: its entry stays (that the flight uses a tracker), without the id
            for device in data.get("tracker_id_display") or []:
                if instance.tracker_device_id and device.get("tracker") == instance.tracker_device_id:
                    device["tracker"] = ""
        if not hides_secrets(instance.navigation_task):
            return
        hidden = contestant_hidden_names(instance)
        if "gate_times" in data:
            data["gate_times"] = public_gate_times(data["gate_times"], hidden)
        if "declaration_payload" in data:
            data["declaration_payload"] = public_declaration_payload(data["declaration_payload"], hidden)

    def _limit_tracker_contact(self, data, instance) -> None:
        """The tracker entries of the crew members are their e-mail addresses: only for the contest's managers and the person."""
        devices = data.get("tracker_id_display")
        if not devices or viewer_manages_contest(self.context, instance.navigation_task.contest):
            return
        own_email = (getattr(_viewer_of(self.context), "email", None) or "").lower()
        crew = instance.team.crew
        private = {
            (person.email or "").lower()
            for person in (crew.member1, crew.member2)
            if person is not None and (person.email or "").lower() != own_email
        }
        for device in devices:
            if (device.get("tracker") or "").lower() in private:
                device["tracker"] = ""

    gate_times = serializers.JSONField(
        help_text="Dictionary where the keys are gate names (must match the gate names in the route file) and the "
        "values are $date-time strings (with time zone). Missing values will be populated from internal "
        "calculations.",
        required=False,
    )
    declaration_payload = ReadWriteSerializerMethodField(required=False)
    tracker_id_display = serializers.JSONField(help_text="", read_only=True)
    default_map_url = SerializerMethodField("get_default_map_url", read_only=True)
    has_crossed_starting_line = serializers.BooleanField(read_only=True)
    contest_id = SerializerMethodField("get_contest_id", read_only=True)
    navigation_task = serializers.PrimaryKeyRelatedField(read_only=True)
    landing_time = serializers.DateTimeField(read_only=True)
    schedule_locked = serializers.BooleanField(required=False)
    first_position_time = SerializerMethodField("get_first_position_time", read_only=True)
    last_position_time = SerializerMethodField("get_last_position_time", read_only=True)
    calculator_finished = serializers.SerializerMethodField()
    declaration_status = serializers.SerializerMethodField()
    has_locked_absolute_declaration = serializers.SerializerMethodField()

    def get_calculator_finished(self, obj) -> bool:
        return getattr(obj, "contestanttrack", None).calculator_finished if hasattr(obj, "contestanttrack") else False

    def get_has_locked_absolute_declaration(self, contestant) -> bool:
        """
        Distinct from schedule_locked, which is also set for subtypes (e.g. known_circuit) whose
        declaration doesn't necessarily contain any absolute time that could go stale - this is
        specifically "does the takeoff/finish time edit guard actually apply right now," so the
        frontend can show the warning/"Clear declaration" affordance only when it's meaningful.
        """
        return bool(contestant.get_declared_absolute_times())

    def get_declaration_status(self, contestant) -> dict:
        """
        Lets the frontend highlight contestants missing a required declaration - e.g. a regular
        ANR task never requires one, but turnpoint hunt/contract navigation/curve/precision
        navigation (CIMA task types) do, and ContestantTaskCompilerStrategy.validate_declaration
        is a no-op for every other subtype. See TaskTypeDefinition.declaration_required for
        which task types require one.
        """
        required = stored_task_type(contestant.navigation_task).declaration_required
        config = getattr(contestant, "contestanttaskconfiguration", None)
        complete = bool(config and config.is_valid)
        # Without this, a contestant who saved a declaration that's still invalid for a reason
        # other than "nothing was entered" (e.g. the route itself doesn't fit this subtype's
        # structural requirements) looked identical to one who never declared at all - same
        # generic "Missing required declaration" tooltip either way, with no way to tell why a
        # just-saved declaration didn't fix it.
        errors = list(config.validation_errors or []) if config else []
        # The rest says who may change it and until when; filled in for the flight's own crew and for organisers only
        status = declaration_status(
            contestant,
            getattr(self.context.get("request"), "user", None),
            role_cache=self.context.setdefault("_declaration_roles", {}),
        )
        extra = {key: status[key] for key in ("need", "state", "can_edit", "edit_until", "edit_url")}
        return {"required": required, "complete": complete, "errors": errors, **extra}

    def get_first_position_time(self, contestant) -> Optional[datetime.datetime]:
        known = getattr(contestant, "_position_times", None)
        if known is not None:
            return known[0]
        first = contestant.contestantreceivedposition_set.order_by("time").first()
        return first.time if first else None

    def get_last_position_time(self, contestant) -> Optional[datetime.datetime]:
        known = getattr(contestant, "_position_times", None)
        if known is not None:
            return known[1]
        last = contestant.contestantreceivedposition_set.order_by("time").last()
        return last.time if last else None

    overlap_warnings = SerializerMethodField("get_overlap_warnings", read_only=True)
    overlapping_tasks = SerializerMethodField("get_overlapping_tasks", read_only=True)

    def _viewer(self):
        """Whoever the answer is for; without a request nobody (so that nothing about other tasks is given away)."""
        request = self.context.get("request")
        return getattr(request, "user", None)

    def _overlaps(self, contestant) -> list[dict]:
        """
        The clashes of the flight, with "visible" for the viewer: from the list's bulk answer when the flights are serialised
        together (same values, see FilteredContestantNestedTeamSerialiser), else the flight's own queries.
        """
        known = self.context.get("overlaps_by_contestant")
        if known is not None and contestant.pk in known:
            return known[contestant.pk]
        return contestant.get_overlapping_tasks(viewer=self._viewer(), restrict=True)

    def get_overlapping_tasks(self, contestant) -> list[dict]:
        overlaps = self._overlaps(contestant)
        return [
            {
                "task_id": item["task"].pk if item["visible"] else None,
                "task_name": item["task"].name if item["visible"] else None,
                "contest_id": item["task"].contest.pk if item["visible"] else None,
                "reason": ", ".join(sorted(item["reasons"])),
                "visible": item["visible"],
            }
            for item in overlaps
        ]

    def get_overlap_warnings(self, contestant) -> list[str]:
        return contestant.get_overlap_warnings(
            viewer=self._viewer(), restrict=True, overlaps=self._overlaps(contestant)
        )

    def get_contest_id(self, contestant) -> int:
        return contestant.navigation_task.contest.pk

    def get_default_map_url(self, contestant) -> str:
        return reverse("contestant_default_map", kwargs={"pk": contestant.pk})

    def get_declaration_payload(self, contestant) -> dict:
        if hasattr(contestant, "contestanttaskconfiguration"):
            return contestant.contestanttaskconfiguration.declaration_payload or {}
        return {}

    def validate(self, attrs):
        # Retrieve necessary data from attrs or instance
        # The task of a new contestant is not in attrs (read-only field): the view puts it in the context
        navigation_task = (
            attrs.get("navigation_task")
            or (self.instance.navigation_task if self.instance else None)
            or self.context.get("navigation_task")
        )
        team = attrs.get("team") or (self.instance.team if self.instance else None)

        registration = None
        member1_email = None
        member2_email = None

        if team:
            if isinstance(team, int):
                team = Team.objects.get(pk=team)

            if isinstance(team, dict):
                registration = team.get("aeroplane", {}).get("registration")
                crew_data = team.get("crew", {})
                member1_email = crew_data.get("member1", {}).get("email")
                member2_email = crew_data.get("member2", {}).get("email") if crew_data.get("member2") else None
            else:
                if team.aeroplane:
                    registration = team.aeroplane.registration
                if team.crew:
                    if team.crew.member1:
                        member1_email = team.crew.member1.email
                    if team.crew.member2:
                        member2_email = team.crew.member2.email

        tracker_start_time = attrs.get("tracker_start_time") or (
            self.instance.tracker_start_time if self.instance else None
        )
        finished_by_time = attrs.get("finished_by_time") or (self.instance.finished_by_time if self.instance else None)

        flight_mode = attrs.get("flight_mode") or (self.instance.flight_mode if self.instance else None)
        if flight_mode and getattr(navigation_task, "simulator_policy", None):
            if not policy_allows(navigation_task.simulator_policy, flight_mode == FLIGHT_MODE_SIMULATOR):
                raise ValidationError(
                    {"flight_mode": "This task does not accept this kind of flight (see the task's simulator policy)."}
                )

        # Basic check to ensure we have enough data to validate (e.g. during creation)
        if not (team and tracker_start_time and finished_by_time):
            return attrs

        return attrs

    def create(self, validated_data):
        try:
            navigation_task = self.context["navigation_task"]
        except KeyError:
            raise Http404("Navigation task not found")
        provided_gate_times = validated_data.pop("gate_times", {})
        declaration_input = validated_data.pop("declaration_payload", None)
        return create_contestant_with_related_state(
            navigation_task,
            validated_data,
            gate_times=provided_gate_times,
            declaration_input=declaration_input,
        )

    def update(self, instance, validated_data):
        gate_times = validated_data.pop("gate_times", {})
        declaration_input = validated_data.pop("declaration_payload", None)
        from display.services.self_registration import send_flight_order_after_declaration, stored_declaration

        previous_declaration = stored_declaration(instance) if declaration_input is not None else None
        contestant = update_contestant_with_related_state(
            instance,
            validated_data,
            gate_times=gate_times,
            declaration_input=declaration_input,
            partial=self.partial,
            before_save=self.context.get("before_save"),
        )
        if declaration_input is not None:
            send_flight_order_after_declaration(contestant, previous_declaration)
        return contestant


class OngoingNavigationSerialiser(serializers.ModelSerializer):
    contest = ContestSerialiser(read_only=True)
    active_contestants = SerializerMethodField("get_active_contestants")

    class Meta:
        model = NavigationTask
        fields = ("pk", "name", "start_time", "finish_time", "tracking_link", "active_contestants", "contest")

    @extend_schema_field(ContestantTickerSerialiser(many=True))
    def get_active_contestants(self, navigation_task):
        # Synchronize with the ongoing_navigation viewset action's own filtering - both must
        # apply Contestant.is_currently_visible_on_live_map so a contestant can't appear as
        # "active" in one place while the other still shows the raw, delay-unaware set.
        if hasattr(navigation_task, "prefetched_active_contestants"):
            candidates = navigation_task.prefetched_active_contestants
        else:
            candidates = navigation_task.contestant_set.filter(
                contestanttrack__calculator_started=True, contestanttrack__calculator_finished=False
            ).select_related("contestanttrack", "navigation_task")
        active_contestants = [c for c in candidates if c.is_currently_visible_on_live_map()]
        serialiser = ContestantTickerSerialiser(active_contestants, many=True, read_only=True)
        return serialiser.data


class FilteredContestantNestedTeamSerialiser(serializers.ListSerializer):
    @staticmethod
    def _load_per_flight_facts(contestants) -> None:
        """What each flight would otherwise look up for itself, found for all of them in one query each."""
        from django.contrib.auth import get_user_model
        from django.db.models import Max, Min

        from display.models.contestant_utility_models import ContestantReceivedPosition

        positions = {
            row["contestant_id"]: (row["first"], row["last"])
            for row in ContestantReceivedPosition.objects.filter(contestant_id__in=[c.pk for c in contestants])
            .values("contestant_id")
            .annotate(first=Min("time"), last=Max("time"))
        }
        emails = set()
        for contestant in contestants:
            for member in (contestant.team.crew.member1, contestant.team.crew.member2):
                if member is not None and member.email:
                    emails.add(member.email.lower())
        known_users = {
            email.lower() for email in get_user_model().objects.filter(email__in=emails).values_list("email", flat=True)
        }
        for contestant in contestants:
            contestant._position_times = positions.get(contestant.pk, (None, None))
            contestant._known_user_emails = known_users

    def to_representation(self, data):
        if selected_contestants := self.context.get("selected_contestants"):
            logger.debug(f"Filtering contestants {selected_contestants}")
            if len(selected_contestants) > 0:
                data = data.filter(pk__in=selected_contestants)
        iterable = data.all() if isinstance(data, models.manager.BaseManager) else data
        contestants = list(iterable)
        if len(contestants) > 1:
            self._load_per_flight_facts(contestants)
        if "overlap_warnings" in self.child.fields and len(contestants) > 1:
            # The clashes of every flight at once, in a fixed number of queries (one query per flight otherwise)
            # The same values as one flight at a time gives, "visible" included: what the viewer may not open is found for
            # all the candidate tasks at once
            viewer = getattr(self.context.get("request"), "user", None)
            candidates = Contestant.overlap_candidates(contestants)
            visible = Contestant.visible_task_ids_of(candidates, viewer)
            self.context["overlaps_by_contestant"] = {
                contestant.pk: contestant.get_overlapping_tasks(
                    viewer=viewer, restrict=True, candidates=candidates, visible_task_ids=visible
                )
                for contestant in contestants
            }
        return super().to_representation(contestants)


class ContestantNestedTeamSerialiser(ContestantSerialiser):
    """
    Contestants. When putting or patching, note that the entire team has to be specified for it to be changed.
    Otherwise changes will be ignored.
    """

    team = TeamNestedSerialiser()

    class Meta:
        model = Contestant
        list_serializer_class = FilteredContestantNestedTeamSerialiser
        fields = CONTESTANT_FIELDS

    def to_representation(self, instance):
        # The team field limits the crew's contact details by the contest of this flight
        self._crew_contact_contest_id = instance.navigation_task.contest_id
        return super().to_representation(instance)

    def create(self, validated_data):
        team_data = validated_data.pop("team")
        navigation_task = self.context.get("navigation_task")
        # Lock the contest row before materializing the nested team or checking capacity,
        # and keep both inside the same transaction - matches the established pattern in
        # ContestantTrack.set_calculator_started (contestant_track.py). Without this, two
        # concurrent requests for the contest's last slot could both read the pre-insert
        # count, both pass _assert_can_reserve_task_slot, and both save; and even a single
        # rejected request would otherwise leave its nested TeamNestedSerialiser.save()
        # writes (Person/Crew/Team/ContestTeam) persisted despite the "registration
        # failed" response, since there was no rollback for a check that runs after the
        # nested save.
        with transaction.atomic():
            if navigation_task is not None:
                Contest.objects.select_for_update().get(pk=navigation_task.contest_id)
            team_serialiser = TeamNestedSerialiser(data=team_data)
            team_serialiser.is_valid(raise_exception=True)
            team = team_serialiser.save()
            # Capacity check moved here rather than ContestantViewSet.create()'s
            # pre-save check (which only sees the still-unresolved nested `team`
            # dict): this is the earliest point team is a real Team/Person we can
            # capacity-check against, and it's still before the Contestant itself
            # (with its Traccar device side effect) is created.
            if navigation_task is not None:
                resolution = resolve_contest_access(navigation_task.contest)
                _assert_can_reserve_task_slot(navigation_task, team, resolution)
            validated_data["team"] = team
            return super().create(validated_data)

    def update(self, instance, validated_data):
        team_data = validated_data.pop("team", None)
        if team_data:
            navigation_task = instance.navigation_task
            # Same locking reasoning as create() above.
            with transaction.atomic():
                if navigation_task is not None:
                    Contest.objects.select_for_update().get(pk=navigation_task.contest_id)
                try:
                    team_instance = Team.objects.get(pk=team_data.get("id"))
                except ObjectDoesNotExist:
                    team_instance = None
                team_serialiser = TeamNestedSerialiser(instance=team_instance, data=team_data)
                team_serialiser.is_valid(raise_exception=True)
                team = team_serialiser.save()
                if navigation_task is not None:
                    resolution = resolve_contest_access(navigation_task.contest)
                    _assert_can_reserve_task_slot(navigation_task, team, resolution, current_contestant=instance)
                # An actual Team instance, not team.pk: update_contestant_with_related_state
                # now applies validated_data via setattr(instance, field_name, value) (so
                # Contestant.clean()'s guards run against the real pre-request row - see the
                # 2026-08-28 review's SENSITIVE "REST update bypasses calculator-start guard"
                # finding), and a ForeignKey descriptor rejects a bare pk there, unlike the
                # queryset .update() call this replaced.
                validated_data.update({"team": team})
                return super().update(instance, validated_data)
        return super().update(instance, validated_data)


class ContestantNestedTeamSerialiserWithContestantTrack(ContestantNestedTeamSerialiser):
    contestanttrack = ContestantTrackSerialiser(read_only=True)
    compiled_effective_route_payload = serializers.SerializerMethodField()
    has_flown = serializers.SerializerMethodField(
        help_text="The flight has started, or has a track, a score or a gate passing: the scheduler never moves or deletes "
        "it and the scheduling timeline does not offer to remove it."
    )

    class Meta(ContestantNestedTeamSerialiser.Meta):
        fields = CONTESTANT_FIELDS + ("contestanttrack", "compiled_effective_route_payload", "has_flown")

    def _limit_to_public(self, data, instance) -> None:
        super()._limit_to_public(data, instance)
        if "compiled_effective_route_payload" in data:
            data["compiled_effective_route_payload"] = public_compiled_payload(
                data["compiled_effective_route_payload"], contestant_hidden_names(instance), instance.navigation_task
            )
        if data.get("contestanttrack"):
            data["contestanttrack"] = public_track_fields(data["contestanttrack"], instance.navigation_task)

    def get_has_flown(self, obj) -> bool:
        # Worked out once for the whole task (a few queries however many flights it has), then looked up per flight.
        from display.contestant_scheduling.schedule_contestants import flown_contestant_ids

        flown = self.context.setdefault("_flown_contestant_ids", {})
        if obj.navigation_task_id not in flown:
            flown[obj.navigation_task_id] = flown_contestant_ids(obj.navigation_task)
        return obj.pk in flown[obj.navigation_task_id]

    def get_compiled_effective_route_payload(self, obj) -> dict:
        config = getattr(obj, "contestanttaskconfiguration", None)
        if config is not None:
            declaration_payload = config.declaration_payload or {}
            refreshed = ContestantTaskCompiler(obj).compile(declaration_payload=declaration_payload, force=False)
            return refreshed.compiled_effective_route_payload or {}
        return {}


class OwnFlightSerialiser(serializers.ModelSerializer):
    """
    One of the signed-in pilot's own flights, for the mobile app's lists. An explicit list of fields on purpose: a crew
    member may fly in a contest they may not view, so this carries the flight's schedule and the contest/task METADATA
    (names, images, venue, type) but nothing about the route, the gates, the declared times or the results (only whether a
    declaration is needed and made, see declaration_status). It is also
    cheap: no nested team, no track and no compilation of the route, which the full contestant payload does per flight.
    """

    contest_id = serializers.IntegerField(source="navigation_task.contest_id", read_only=True)
    navigation_task = serializers.PrimaryKeyRelatedField(read_only=True)
    contest_name = serializers.SerializerMethodField()
    navigation_task_name = serializers.SerializerMethodField()
    task_type = serializers.SerializerMethodField()
    contest_logo = serializers.SerializerMethodField()
    contest_header_image = serializers.SerializerMethodField()
    contest_location = serializers.SerializerMethodField()
    contest_country = serializers.SerializerMethodField()
    contest_website = serializers.SerializerMethodField()
    map_viewable = serializers.SerializerMethodField()
    flight_order_path = serializers.SerializerMethodField()
    flight_order_status = serializers.SerializerMethodField()
    declaration_status = serializers.SerializerMethodField()

    class Meta:
        model = Contestant
        fields = (
            "id",
            "contest_id",
            "navigation_task",
            "contest_name",
            "navigation_task_name",
            "task_type",
            "contest_logo",
            "contest_header_image",
            "contest_location",
            "contest_country",
            "contest_website",
            "map_viewable",
            "contestant_number",
            "takeoff_time",
            "tracker_start_time",
            "finished_by_time",
            "air_speed",
            "wind_speed",
            "wind_direction",
            "adaptive_start",
            "flight_order_path",
            "flight_order_status",
            "declaration_status",
        )
        read_only_fields = fields

    def get_flight_order_status(self, obj: Contestant) -> Optional[dict]:
        """Where the flight order of the flight stands, for its crew and organisers (display.services.flight_order_status)."""
        return flight_order_status(
            obj,
            getattr(self.context.get("request"), "user", None),
            role_cache=self.context.setdefault("_declaration_roles", {}),
        )

    def get_declaration_status(self, obj: Contestant) -> dict:
        """What the crew has to declare for this flight and until when they may (see display.services.declaration_access)."""
        return declaration_status(
            obj,
            getattr(self.context.get("request"), "user", None),
            role_cache=self.context.setdefault("_declaration_roles", {}),
        )

    def get_flight_order_path(self, obj: Contestant) -> Optional[str]:
        """The download page of the newest generated flight order (map and orders PDF), if one has been made."""
        links = list(obj.emailmaplink_set.all())
        if not links:
            return None
        return f"/display/maplink/{max(links, key=lambda link: link.created_at).pk}/"

    def get_contest_name(self, obj: Contestant) -> str:
        return obj.navigation_task.contest.name

    def get_navigation_task_name(self, obj: Contestant) -> str:
        return obj.navigation_task.name

    def get_task_type(self, obj: Contestant) -> Optional[dict]:
        definition = describe_task_subtype(obj.navigation_task) or {}
        return {key: definition.get(key) for key in ("display_name", "coarse_family_label")}

    def _url(self, image) -> Optional[str]:
        if not image:
            return None
        request = self.context.get("request")
        return request.build_absolute_uri(image.url) if request else image.url

    def get_contest_logo(self, obj: Contestant) -> Optional[str]:
        return self._url(obj.navigation_task.contest.logo)

    def get_contest_header_image(self, obj: Contestant) -> Optional[str]:
        return self._url(obj.navigation_task.contest.header_image)

    def get_contest_location(self, obj: Contestant) -> str:
        return obj.navigation_task.contest.location or ""

    def get_contest_country(self, obj: Contestant) -> str:
        country = obj.navigation_task.contest.country
        return str(country) if country else ""

    def get_contest_website(self, obj: Contestant) -> str:
        return obj.navigation_task.contest.contest_website or ""

    def get_map_viewable(self, obj: Contestant) -> bool:
        """May the user open the live map and results of this task? (Same rule as the website; one check per contest.)"""
        task = obj.navigation_task
        if task.is_public and task.contest.is_public:
            return True
        cache = self.context.setdefault("_view_contest", {})
        if task.contest_id not in cache:
            request = self.context.get("request")
            user = getattr(request, "user", None)
            cache[task.contest_id] = is_contest_audience(user, task.contest)
        return cache[task.contest_id]


class OwnFutureFlightSerialiser(OwnFlightSerialiser):
    can_cancel = serializers.SerializerMethodField()

    class Meta(OwnFlightSerialiser.Meta):
        fields = OwnFlightSerialiser.Meta.fields + ("can_cancel",)
        read_only_fields = fields

    def get_can_cancel(self, obj: Contestant) -> bool:
        return _crew_may_cancel(self.context.get("request"), obj)


def _crew_may_cancel(request, obj: Contestant) -> bool:
    """Whether the requesting user may remove/terminate this flight through delete_self_managed_contestant.
    Mirrors that action's checks, so the app can show the button without being able to see the task itself."""
    user = getattr(request, "user", None)
    task = obj.navigation_task
    if user is None or not user.is_authenticated or not task.allow_self_management:
        return False
    is_manager = user.has_perm("display.delete_contest", task.contest)
    if not (can_view_navigation_task(user, task) or is_manager):
        return False
    return is_manager or obj.team.crew.member1.email == user.email


class FutureContestantNestedTeamSerialiser(ContestantNestedTeamSerialiser):
    latest_emaillink = serializers.SerializerMethodField()
    can_cancel = serializers.SerializerMethodField()

    class Meta(ContestantNestedTeamSerialiser.Meta):
        fields = CONTESTANT_FIELDS + ("latest_emaillink", "can_cancel")

    def get_can_cancel(self, obj: Contestant) -> bool:
        return _crew_may_cancel(self.context.get("request"), obj)

    def get_latest_emaillink(self, obj: Contestant) -> Optional[dict]:
        latest_link = obj.emailmaplink_set.order_by("-created_at").first()
        if latest_link:
            return {"url": latest_link.get_absolute_url(), "created_at": latest_link.created_at}
        return None


class NavigationTaskNestedTeamRouteSerialiser(serializers.ModelSerializer):
    # ModelSerializer only exposes the model field name ("id"), not the .pk alias that the frontend's NavigationTask type and its
    # consumers read (the results page built "Replay track" links ending in "undefined" from task.pk).
    pk = serializers.ReadOnlyField()
    contestant_set = ContestantNestedTeamSerialiserWithContestantTrack(many=True, read_only=True)
    task_catalogue_targets = serializers.SerializerMethodField()
    task_config = serializers.JSONField(required=False)
    original_scorecard = SlugRelatedField(
        slug_field="shortcut_name",
        queryset=Scorecard.get_originals(),
        required=False,
        help_text="Reference to an existing scorecard name. This forms the basis for the values available in the 'scorecard' field. Currently existing scorecards: {}".format(
            # ", ".join(["'{}'".format(item) for item in Scorecard.get_originals()])
            ""
        ),
    )
    scorecard = ScorecardNestedSerialiser(read_only=True)
    display_contestant_rank_summary = serializers.BooleanField(read_only=True)
    share_string = serializers.CharField(read_only=True)
    effective_task_subtype = serializers.CharField(read_only=True)
    task_subtype_definition = serializers.SerializerMethodField()
    task_information = serializers.SerializerMethodField()
    route = RouteSerialiser()
    time_zone = TimeZoneSerializerField(source="contest.time_zone", read_only=True)
    contest = serializers.PrimaryKeyRelatedField(read_only=True)
    # The scheduling page prints it in the heading of the start list; nothing else in the payload changed
    contest_name = serializers.CharField(source="contest.name", read_only=True)
    score_sorting_direction = serializers.ReadOnlyField()
    user_has_change_permission = SerializerMethodField("get_user_has_change_permission")
    flown_contestants_count = serializers.SerializerMethodField()
    guest_capacity_status = serializers.SerializerMethodField()
    is_poker_run = serializers.BooleanField(read_only=True)
    tracking_link = serializers.CharField(read_only=True)
    # How the task score is made (display.services.task_scoring): the contestants' track `score` is the task score P
    # for the "quality" scoring model, and `raw_quality` / `percentage_penalty` of the track are its parts.
    scoring_model = serializers.SerializerMethodField()
    qmax_policy = serializers.SerializerMethodField()
    task_value = serializers.SerializerMethodField()
    scores_provisional = serializers.SerializerMethodField()
    qmax_absolute_reference = serializers.SerializerMethodField()
    score_scale = serializers.SerializerMethodField()
    score_measures = serializers.SerializerMethodField()
    relative_term_values = serializers.SerializerMethodField()
    scoring_explanation = serializers.SerializerMethodField()
    # False where a hidden gate's time never scores (2.A1), so the live map shows no required time at hidden gates
    hidden_gates_timed = serializers.SerializerMethodField()
    # The calculation delay cannot be changed while a flight is tracked live (NavigationTaskDetailsUpdateSerialiser)
    calculation_delay_locked = serializers.SerializerMethodField()

    def get_calculation_delay_locked(self, obj) -> bool:
        return bool(obj.contestants_being_tracked())

    def get_hidden_gates_timed(self, obj) -> bool:
        return hidden_gates_are_timed(stored_task_type(obj))

    def get_scoring_explanation(self, obj) -> dict:
        """How the task is scored, in plain language, for the organiser and for the "Provisional" explanation."""
        return explain_navigation_task(obj)

    def get_score_measures(self, obj) -> dict:
        """The score types whose log entries are a measure (V, S) and not points of Q, and how to show them."""
        return score_measures(stored_task_type(obj))

    def get_relative_term_values(self, obj) -> dict:
        """
        What each measure is worth to the best contestant of the task (2.A3: 1000 for V = Vmax, 2.A4: Vs for S = Smax),
        so that a replay turns the measures of its log into points of Q as the server does (task_scoring
        _apply_relative_terms: value x measure / best measure).
        """
        return relative_term_values(obj.scorecard, stored_task_type(obj))

    def get_score_scale(self, obj) -> Optional[float]:
        """What the task score is out of (the task value, but 250 for the circle, whose score ignores it); null if unknown."""
        return scoring_parameters(obj).score_scale

    def get_qmax_absolute_reference(self, obj) -> Optional[float]:
        """For the absolute policy: the raw quality that scores the whole task value (P = task value x Q / this)."""
        return scoring_parameters(obj).absolute_reference

    def get_scoring_model(self, obj) -> str:
        return scoring_parameters(obj).model

    def get_qmax_policy(self, obj) -> str:
        return scoring_parameters(obj).qmax_policy

    def get_task_value(self, obj) -> float:
        return scoring_parameters(obj).task_value

    def get_scores_provisional(self, obj) -> bool:
        """True while a flight of a normalised-score task is not finished: a later, better flight lowers the others."""
        return task_scores_are_provisional(obj)

    def get_flown_contestants_count(self, obj) -> int:
        return obj.contestant_set.filter(contestanttrack__calculator_started=True).count()

    def get_guest_capacity_status(self, navigation_task) -> dict:
        """
        Mirrors the classic NavigationTaskDetailView's guest-pilot-capacity computation (shown as
        a warning banner on navigationtask_detail.html, now NavigationTaskDetailPage.tsx) - how
        many of this task's contestants are guest pilots (not the contest owner) relative to the
        resolved access tier's contestant limit.
        """
        contest = navigation_task.contest
        owner_person_id = None
        if contest.created_by_id:
            try:
                owner_person_id = contest.created_by.person.id
            except Exception:
                owner_person_id = None
        guest_created_contestants = (
            navigation_task.contestant_set.filter(is_test_flight=False)
            .exclude(team__crew__member1_id=owner_person_id)
            .count()
        )
        guest_started_slots = ContestUsageLedger.objects.filter(
            contest=contest,
            navigation_task=navigation_task,
            kind=ContestUsageLedger.TASK_PILOT_STARTED,
        ).count()
        guest_capacity_limit = resolve_contest_access(contest).contestant_limit
        return {
            "guest_created_contestants": guest_created_contestants,
            "guest_started_slots": guest_started_slots,
            "guest_capacity_limit": guest_capacity_limit,
            "guest_capacity_full": guest_capacity_limit is not None and guest_created_contestants >= guest_capacity_limit,
            "show_guest_capacity_warning": guest_capacity_limit is not None,
        }

    def get_task_catalogue_targets(self, obj) -> list[dict]:
        from display.flight_order_and_maps.effective_route_rendering import (
            get_hunt_compulsory_point_targets,
            get_task_catalogue_targets,
        )

        contestant = self.context.get("contestant")
        targets = get_task_catalogue_targets(obj, contestant=contestant) + get_hunt_compulsory_point_targets(obj)
        if is_organiser_view(self.context):
            return targets
        return public_catalogue_targets(targets, task_hidden_names(obj), obj)

    @staticmethod
    def setup_eager_loading(queryset):
        """
        This method is used by viewsets to optimise database queries
        """
        queryset = queryset.select_related("route", "scorecard", "contest").prefetch_related(
            # No more "scorecard__gatescore_set" (Phase 2e) - gate scores read from
            # scorecard.config now, which is already loaded with the row; nothing to
            # prefetch.
            "route__prohibited_set",
            Prefetch(
                "contestant_set",
                queryset=Contestant.objects.select_related(
                    "team__crew__member1",
                    "team__crew__member2",
                    "team__aeroplane",
                    "team__club",
                    "contestanttrack",
                    "contestanttaskconfiguration",
                )
                .prefetch_related("team__contestsummary_set")
                .order_by("pk"),
            ),
        )
        return queryset

    def get_user_has_change_permission(self, navigation_task) -> bool:
        user = self.context["request"].user
        return navigation_task.user_has_change_permissions(user) or user.is_superuser

    def get_task_subtype_definition(self, navigation_task) -> Optional[dict]:
        return describe_task_subtype(navigation_task)

    def get_task_information(self, navigation_task) -> dict:
        return navigation_task.task_information

    class Meta:
        model = NavigationTask
        fields = "__all__"

    def create(self, validated_data):
        user = self.context["request"].user
        try:
            contest = self.context["contest"]
        except KeyError:
            raise Http404("Contest not found")
        assert_can_add_navigation_task(contest, task_subtype=validated_data.get("task_subtype"), user=user)

        contestant_set = validated_data.pop("contestant_set", [])
        validated_data["contest"] = contest

        route = validated_data.pop("route", None)
        route_serialiser = RouteSerialiser(data=route)
        route_serialiser.is_valid(raise_exception=True)
        route = route_serialiser.save()
        assign_perm("display.view_route", user, route)
        assign_perm("display.delete_route", user, route)
        assign_perm("display.change_route", user, route)
        navigation_task = NavigationTask.create(**validated_data, route=route)
        if navigation_task.task_subtype:
            TaskCompiler(navigation_task).compile(force=True)
        for contestant_data in contestant_set:
            contestant_serialiser = ContestantNestedTeamSerialiser(
                data=contestant_data, context={"navigation_task": navigation_task}
            )
            contestant_serialiser.is_valid(raise_exception=True)
            contestant_serialiser.save()
        return navigation_task


class NavigationTaskNestedTeamRouteSerialiserNestedContest(NavigationTaskNestedTeamRouteSerialiser):
    contest = ContestSerialiser(read_only=True)


class MyRoutesField(serializers.PrimaryKeyRelatedField):
    def get_queryset(self):
        user = self.context["request"].user
        return EditableRoute.get_for_user(user)


class NavigationTaskEditableRoutReferenceSerialiser(serializers.ModelSerializer):
    original_scorecard = SlugRelatedField(
        slug_field="shortcut_name",
        queryset=Scorecard.get_originals(),
        required=True,
        help_text="Reference to an existing scorecard name. Use the shortcut_name to reference the scorecard",
    )
    editable_route = MyRoutesField(queryset=EditableRoute.objects.all())
    task_subtype = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    task_config = serializers.JSONField(required=False)
    corridor_width = serializers.FloatField(
        help_text="If the task type is ANR, Air Sports Race, or Air Sports Challenge, this value must be set.",
        write_only=True,
        required=False,
    )
    rounded_corners = serializers.BooleanField(
        help_text="If the task type is ANR, Air Sports Race, or Air Sports Challenge, this value must be set.",
        write_only=True,
        required=False,
    )
    warnings = serializers.SerializerMethodField(
        read_only=True,
        help_text="Non-fatal advisory warnings about the created route (e.g. corridor geometry issues).",
    )
    qmax_policy = serializers.ChoiceField(
        choices=QMAX_POLICIES,
        write_only=True,
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text=(
            "CIMA tasks only: what the pilots' raw points are divided by to get the task score (the task type's own "
            "default when left out). Stored in the task's own copy of the scorecard."
        ),
    )

    class Meta:
        model = NavigationTask
        exclude = ("route", "contest", "scorecard")

    def get_warnings(self, obj):
        return getattr(obj, "_creation_warnings", [])

    def validate(self, attrs):
        attrs = super().validate(attrs)
        subtype = attrs.get("task_subtype")
        original_scorecard = attrs.get("original_scorecard")
        if original_scorecard is not None:
            from display.utilities.task_types import validate_subtype_family_compatibility

            try:
                validate_subtype_family_compatibility(subtype, original_scorecard.calculator)
            except ValueError as e:
                raise ValidationError({"task_subtype": str(e)})
            editable_route = attrs.get("editable_route")
            if editable_route is not None:
                # Defense in depth: the dropdown filtering (task_templates/task_compatibility
                # endpoints) is only a UX affordance - this is the actual, non-bypassable check
                # that a hand-crafted request cannot pair an incompatible route/task-type.
                try:
                    assert_route_compatible_with_task_type(editable_route, original_scorecard.calculator, subtype)
                except CoreValidationError as e:
                    raise ValidationError({"editable_route": str(e)})
        qmax_policy = attrs.get("qmax_policy")
        if qmax_policy:
            definition = find_task_type(subtype)
            if definition is None or qmax_policy not in offered_qmax_policies(definition):
                raise ValidationError(
                    {"qmax_policy": "This way of scaling the task score is not available for the task type."}
                )
        return attrs

    def create(self, validated_data):
        with transaction.atomic():
            user = self.context["request"].user
            try:
                contest = self.context["contest"]
            except KeyError:
                raise Http404("Contest not found")
            # The Django wizards enforce this (views_wizards.py); the API create path
            # must too, or a gated/ungranted task-type group is only UI-hidden, not
            # actually blocked.
            assert_can_add_navigation_task(contest, task_subtype=validated_data.get("task_subtype"), user=user)

            editable_route: EditableRoute = validated_data["editable_route"]
            original_scorecard: Scorecard = validated_data["original_scorecard"]
            corridor_width = validated_data.get("corridor_width")
            try:
                route = editable_route.create_route(
                    original_scorecard.calculator,
                    original_scorecard,
                    validated_data.pop("rounded_corners", None),
                    validated_data.pop("corridor_width", None),
                    task_subtype=validated_data.get("task_subtype"),
                )
            except CoreValidationError as e:
                raise ValidationError(e)
            warnings = editable_route.get_corridor_warnings(route, corridor_width=corridor_width)

            validated_data["contest"] = contest
            validated_data["route"] = route
            assign_perm("display.view_route", user, route)
            assign_perm("display.delete_route", user, route)
            assign_perm("display.change_route", user, route)
            qmax_policy = validated_data.pop("qmax_policy", None)
            navigation_task = NavigationTask.create(**validated_data)
            if qmax_policy:
                # Stored with the task's other scoring values, in its own copy of the scorecard
                navigation_task.scorecard.config["qmax_policy"] = qmax_policy
                navigation_task.scorecard.save(update_fields=["config"])
            navigation_task._creation_warnings = warnings
        return navigation_task


class ExternalNavigationTaskNestedTeamSerialiser(serializers.ModelSerializer):
    contestant_set = ContestantNestedTeamSerialiser(many=True)
    original_scorecard = SlugRelatedField(
        slug_field="shortcut_name",
        queryset=Scorecard.get_originals(),
        required=False,
        help_text="Reference to an existing scorecard name. This forms the basis for the values available in the 'scorecard' field. Currently existing scorecards: {}".format(
            # ", ".join(["'{}'".format(item) for item in Scorecard.get_originals()])
            ""
        ),
    )
    scorecard = ScorecardNestedSerialiser(required=False)
    task_subtype = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    task_config = serializers.JSONField(required=False)
    route_file = serializers.CharField(write_only=True, required=True, help_text="Base64 encoded gpx file")
    internal_serialiser = ContestantNestedTeamSerialiser

    class Meta:
        model = NavigationTask
        exclude = ("route", "contest")

    def validate_route_file(self, value):
        if value:
            try:
                base64.decodebytes(bytes(value, "utf-8"))
            except Exception:
                raise ValidationError("route_file must be in a valid base64 string format.")
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        subtype = attrs.get("task_subtype")
        original_scorecard = attrs.get("original_scorecard")
        if original_scorecard is not None:
            from display.utilities.task_types import validate_subtype_family_compatibility

            try:
                validate_subtype_family_compatibility(subtype, original_scorecard.calculator)
            except ValueError as e:
                raise ValidationError({"task_subtype": str(e)})
        return attrs

    def create(self, validated_data):
        # TODO: Add support for ANR track
        with transaction.atomic():
            user = self.context["request"].user
            try:
                contest = self.context["contest"]
            except KeyError:
                raise Http404("Contest not found")
            assert_can_add_navigation_task(contest, task_subtype=validated_data.get("task_subtype"), user=user)

            contestant_set = validated_data.pop("contestant_set", [])
            route_file = validated_data.pop("route_file", None)
            try:
                route = create_precision_route_from_gpx(
                    base64.decodebytes(route_file.encode("utf-8")),
                    validated_data["original_scorecard"].use_procedure_turns,
                )
            except Exception as e:
                raise ValidationError("Failed building route from provided GPX: {}".format(e))

            validated_data["contest"] = contest
            validated_data["route"] = route
            assign_perm("display.view_route", user, route)
            assign_perm("display.delete_route", user, route)
            assign_perm("display.change_route", user, route)
            navigation_task = NavigationTask.create(**validated_data)
            for contestant_data in contestant_set:
                if isinstance(contestant_data["team"], Team):
                    contestant_data["team"] = contestant_data["team"].pk

            contestant_serialiser = self.internal_serialiser(
                data=contestant_set, many=True, context={"navigation_task": navigation_task}
            )
            contestant_serialiser.is_valid(raise_exception=True)
        contestant_serialiser.save()
        return navigation_task


class ExternalNavigationTaskTeamIdSerialiser(ExternalNavigationTaskNestedTeamSerialiser):
    """
    Does not provide team data input, only team ID for each contestant.
    """

    contestant_set = ContestantSerialiser(many=True)
    internal_serialiser = ContestantSerialiser

    class Meta:
        model = NavigationTask
        exclude = ("route", "contest")


class TrackAnnotationSerialiser(serializers.ModelSerializer):
    class Meta:
        model = TrackAnnotation
        fields = "__all__"


class ScoreLogEntrySerialiser(serializers.ModelSerializer):
    class Meta:
        model = ScoreLogEntry
        fields = "__all__"


class GateCumulativeScoreSerialiser(serializers.ModelSerializer):
    class Meta:
        model = GateCumulativeScore
        fields = "__all__"


########## Results service ##########
########## Write data ##########


########## Fetch data #############
class TeamTestScoreSerialiser(serializers.ModelSerializer):
    class Meta:
        model = TeamTestScore
        fields = "__all__"


class TaskSummarySerialiser(serializers.ModelSerializer):
    class Meta:
        model = TaskSummary
        fields = "__all__"


class TaskTestNestedSerialiser(serializers.ModelSerializer):
    teamtestscore_set = TeamTestScoreSerialiser(many=True)
    navigation_task_link = serializers.CharField()
    # How the score of a test that is linked to a navigation task is made, for the results table (null for a test that
    # is not): the same fields the live map reads, and the teams whose flight never started (DNF).
    scoring = serializers.SerializerMethodField()

    def get_scoring(self, test) -> Optional[dict]:
        navigation_task = test.navigation_task
        if navigation_task is None:
            return None
        parameters = scoring_parameters(navigation_task)
        if not parameters.is_quality:
            return {"scoring_model": parameters.model}
        tracks = list(
            ContestantTrack.objects.filter(contestant__navigation_task=navigation_task).values_list(
                "contestant__team_id", "calculator_started"
            )
        )
        return {
            "scoring_model": parameters.model,
            "qmax_policy": parameters.qmax_policy,
            "task_value": parameters.task_value,
            "qmax_absolute_reference": parameters.absolute_reference,
            "score_scale": parameters.score_scale,
            # Only where a flight of another pilot can change the score of this one
            "scores_provisional": scores_depend_on_other_pilots(
                navigation_task.scorecard, stored_task_type(navigation_task), parameters
            )
            and unfinished_flights_exist(navigation_task),
            "provisional_explanation": explain_navigation_task(navigation_task)["provisional"]["short"],
            "not_flown_team_ids": [team_id for team_id, started in tracks if not started],
        }

    class Meta:
        model = TaskTest
        fields = "__all__"


class TaskNestedSerialiser(serializers.ModelSerializer):
    tasktest_set = TaskTestNestedSerialiser(many=True)
    tasksummary_set = TaskSummarySerialiser(many=True)

    class Meta:
        model = Task
        fields = "__all__"


# Details entry
class ContestResultsDetailsSerialiser(CountryFieldMixin, serializers.ModelSerializer):
    contestsummary_set = ContestSummaryNestedSerialiser(many=True)
    task_set = TaskNestedSerialiser(many=True)
    time_zone = TimeZoneSerializerField(required=True)
    country = CountryField(required=False)
    # The place and the points of each team in each task when the overall result is made from standings points; null
    # for a contest that sums its task scores
    standings_points = serializers.SerializerMethodField()

    def get_standings_points(self, contest) -> Optional[dict]:
        return standings_points_details(contest)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Whatever the contest says, the highest total of standings points wins
        data["summary_score_sorting_direction"] = instance.overall_sorting_direction
        return data

    class Meta:
        model = Contest
        exclude = ("shared_with_squadrons",)


# Team summary entry
class TeamResultsSummarySerialiser(serializers.ModelSerializer):
    contestsummary_set = ContestSummaryNestedSerialiser(many=True)

    class Meta:
        model = Team
        fields = "__all__"


######################  write data #####################
class ContestSummaryWithoutReferenceSerialiser(serializers.ModelSerializer):
    contest = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = ContestSummary
        fields = "__all__"

    def create(self, validated_data):
        try:
            validated_data["contest"] = self.context["contest"]
        except KeyError:
            raise Http404("Contest not found")

        return ContestSummary.objects.create(**validated_data)


class TaskSummaryWithoutReferenceSerialiser(serializers.ModelSerializer):
    task = serializers.PrimaryKeyRelatedField(queryset=Task.objects.all())

    class Meta:
        model = TaskSummary
        fields = "__all__"


class TeamTestScoreWithoutReferenceSerialiser(serializers.ModelSerializer):
    task_test = serializers.PrimaryKeyRelatedField(queryset=TaskTest.objects.all(), required=True)

    class Meta:
        model = TeamTestScore
        fields = "__all__"


# TODO: Not used?
class TaskTestWithoutReferenceNestedSerialiser(serializers.ModelSerializer):
    teamtestscore_set = TeamTestScoreWithoutReferenceSerialiser(many=True)
    task = serializers.PrimaryKeyRelatedField(queryset=Task.objects.all())

    class Meta:
        model = TaskTest
        fields = "__all__"


class TaskWithoutReferenceNestedSerialiser(serializers.ModelSerializer):
    tasktest_set = TaskTestWithoutReferenceNestedSerialiser(many=True)
    tasksummary_set = TaskSummaryWithoutReferenceSerialiser(many=True)

    class Meta:
        model = Task
        exclude = ("contest",)

    def create(self, validated_data):
        task_test_data = validated_data.pop("tasktest_set", [])
        task_summary_data = validated_data.pop("tasksummary_set", [])
        try:
            validated_data["contest"] = self.context["contest"]
        except KeyError:
            raise Http404("Contest not found")

        task = Task.objects.create(**validated_data)
        for item in task_summary_data:
            item["task"] = task
            TaskSummary.objects.create(**item)
        for task_test_data in task_test_data:
            task_test_data["task"] = task
            team_test_score_data = task_test_data.pop("teamtestscore_set", [])
            task_test = TaskTest.objects.create(**task_test_data)
            for i in team_test_score_data:
                i["task_test"] = task_test
                TeamTestScore.objects.create(**i)
        return task


class TaskSerialiser(serializers.ModelSerializer):
    class Meta:
        model = Task
        fields = "__all__"
        # contest is pinned from the URL (TaskViewSet.perform_create) rather than
        # left client-writable - fields = "__all__" otherwise let an organiser with
        # change_contest on contest A create or move a task into contest B by
        # supplying {"contest": B} in the request body.
        read_only_fields = ("contest",)


class TaskTestSerialiser(serializers.ModelSerializer):
    navigation_task_link = serializers.CharField(read_only=True)

    class Meta:
        model = TaskTest
        fields = "__all__"


class EditableRouteLightSerialiser(ObjectPermissionsAssignmentMixin, serializers.ModelSerializer):
    editors = serializers.SerializerMethodField("get_editors", read_only=True)
    is_editor = serializers.SerializerMethodField("get_is_editor", read_only=True)
    compatible_task_types = serializers.SerializerMethodField()
    number_of_waypoints = serializers.IntegerField(read_only=True)
    route_length = serializers.FloatField(read_only=True)

    @extend_schema_field(UserSerialiser(many=True))
    def get_editors(self, obj):
        # Use bulk-fetched map if available in context
        editors_map = self.context.get("editors_map")
        if editors_map is not None:
            editors = editors_map.get(obj.id, [])
        else:
            # Fallback to model property if map is missing (e.g. single object retrieve)
            editors = obj.editors
        return UserSerialiser(editors, many=True).data

    class Meta:
        model = EditableRoute
        fields = (
            "id",
            "name",
            "number_of_waypoints",
            "route_length",
            "thumbnail",
            "editors",
            "is_editor",
            "intended_task_types",
            "compatible_task_types",
        )

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_compatible_task_types(self, editable_route) -> list[str]:
        return editable_route.get_current_compatible_task_types()

    def get_is_editor(self, editable_route) -> bool:
        return editable_route.id in self.context.get("editable_route_ids", set())


class EditableRouteSerialiser(ObjectPermissionsAssignmentMixin, serializers.ModelSerializer):
    route = serializers.JSONField(
        help_text=f"""
This is a JSON field that contains the elements of the route. It is a list of objects, where each block has a type field that determines which of the fields are in the object.
[
    {{
        "feature_type": <feature_type>, 
        "layer_type": <layer_type>, 
        ...
        ...
    }}
]    
Feature type and layer type are required fields in the following combinations are valid:
feature_type, layer_type
track, polyline # The route itself. This is always required.
to, polyline # Optional take-off gate
ldg, polyline # Optional landing gate
prohibited, polygon # Optional prohibited zone
penalty, polygon # Optional penalty zone
info, polygon # Optional information zone

Each line in the list above represents a route object type. Now follows a detailed description of each object type.

Track:
{{
    "feature_type": "track",
    "layer_type": "polyline", 
    "name": "Track", # Can be anything, but is not used anywhere
    "tooltip_position": [0, 0], Relative location of name, not relevant for track
    "track_points": [ # A list of all the waypoints in the route
        {{
            "name": "SP", # Any waypoint name you like
            "gateType": "tp", # The type of gate.The first must be of type "{STARTINGPOINT}" in the last must be of type "{FINISHPOINT}". Other valid values are {GATE_TYPES}
            "timeCheck": true, # Whether the gate is considered for time penalty
            "gateWidth": 1, # The width of the gate, NM
            "position": {{"lat": 60, "lng": 11}} # The position of the gate, must match what is at the same list index in the geojson  
        }}, 
        {{}}
    ], 
    "geojson": {{ # A geojson object that describes the line of the track
        "type": "Feature",
        "properties": {{}},
        "geometry": {{
            "type": "LineString",
            "coordinates": [[lng, lat] for item in track_points], # The list of coordinates similar to what is in track_points. Note the longitude, latitude order
        }},
    }},
}}

Takeoff and landing gate:
{{
    "name": "TO",
    "layer_type": "polyline",
    "track_points": [], # Leave empty
    "feature_type": "to", # to or ldg
    "tooltip_position": [0, 0],
    "geojson": {{
        "type": "Feature",
        "properties": {{}},
        "geometry": {{
            "type": "LineString", 
            "coordinates": [[lng, lat], [lng, lat]] # List of two (longitude, latitude) pairs.
        }},
    }},
}}

Prohibited, penalty, information zones
{{
    "name": "Prohibited 1",
    "layer_type": "polygon",
    "track_points": [], # Leave empty
    "feature_type": "prohibited", # prohibited, penalty, info
    "tooltip_position": [0, 0], # Useful if the polygon name overlaps anything in the map. The numbers of pixels from centre of object
    "geojson": {{
        "type": "Feature",
        "properties": {{}},
        "geometry": {{
            "type": "Polygon",
            "coordinates": [positions],  # Apparently a list of list of positions, i.e. multiple polygons. Should be lat, lon
        }},
    }},
}}

    """
    )

    def validate_route(self, value):
        """
        EditableRoute's internal representation (and every model method that reads it - see
        get_track()/get_feature_type()/calculate_number_of_waypoints()) has required the GeoJSON
        FeatureCollection shape since the 0120_auto_20251228_2126 data migration converted every
        stored row to it. The route field's own help_text above was never updated to match, so a
        client (Sentry PYTHON-DJANGO-1B: an external script) still submitting the legacy list
        format it documents got an unhandled 500 deep in a post_save signal instead of either a
        clean error or actually working - convert_legacy_json() (used by that same migration) can
        turn it into the same GeoJSON shape, so accept it here rather than just rejecting it.
        """
        if isinstance(value, dict) and value.get("type") == "FeatureCollection" and isinstance(value.get("features"), list):
            self._check_observation_photo_names(value)
            return value
        if isinstance(value, list):
            try:
                return convert_legacy_json(value)
            except (KeyError, TypeError, IndexError) as exc:
                raise serializers.ValidationError(f"Could not convert legacy route format: {exc}") from exc
        raise serializers.ValidationError(
            "route must be a GeoJSON FeatureCollection ({'type': 'FeatureCollection', 'features': [...]}) "
            "or a list of legacy route layer objects (see this field's description)."
        )

    @staticmethod
    def _check_observation_photo_names(feature_collection: dict):
        """The route is not saved with observation photos that share a name (see observation_photo_name_problems)."""
        from display.services.photo_management import observation_photo_name_problems

        problems = observation_photo_name_problems(EditableRoute(route=feature_collection))
        if problems:
            raise serializers.ValidationError(problems)

    settings = serializers.JSONField()
    editors = serializers.SerializerMethodField("get_editors", read_only=True)
    is_editor = serializers.SerializerMethodField("get_is_editor", read_only=True)
    number_of_waypoints = serializers.IntegerField(read_only=True)
    route_length = serializers.FloatField(read_only=True)

    @extend_schema_field(UserSerialiser(many=True))
    def get_editors(self, obj):
        # Use bulk-fetched map if available in context
        editors_map = self.context.get("editors_map")
        if editors_map is not None:
            editors = editors_map.get(obj.id, [])
        else:
            # Fallback to model property if map is missing (e.g. single object retrieve)
            editors = obj.editors
        return UserSerialiser(editors, many=True).data

    validation_errors = serializers.ListField(child=serializers.CharField(), read_only=True)
    compatible_task_types = serializers.SerializerMethodField()

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_compatible_task_types(self, editable_route) -> list[str]:
        return editable_route.get_current_compatible_task_types()

    class Meta:
        model = EditableRoute
        exclude = ("compatibility_ruleset_version",)

    def get_permissions_map(self, created):
        user = self.context["request"].user
        return {"change_editableroute": [user], "delete_editableroute": [user], "view_editableroute": [user]}

    def get_is_editor(self, editable_route) -> bool:
        return editable_route.id in self.context.get("editable_route_ids", set())

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        if "route" in ret and isinstance(ret["route"], dict) and "features" in ret["route"]:
            filtered_features = []
            for feature in ret["route"]["features"]:
                props = feature.get("properties", {})
                if props.get("featureType") == "waypoint_polygon":
                    continue
                if props.get("polygonType") == "waypoint":
                    continue
                filtered_features.append(feature)
            ret["route"]["features"] = filtered_features
        return ret


class NewsletterSubscriberSerialiser(serializers.ModelSerializer):
    class Meta:
        model = NewsletterSubscriber
        fields = ("email", "created_at")
