import copy
import datetime
import json

from django.urls import reverse
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout, ButtonHolder, Submit, Fieldset, Field, HTML, Div
from django import forms
from django.db import models
from guardian.shortcuts import get_objects_for_user
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.utils.safestring import mark_safe
from django.utils.text import capfirst

from display.flight_order_and_maps.map_constants import (
    MAP_SIZES,
    ORIENTATIONS,
    SCALES,
    SCALE_TO_FIT,
    A4,
    PORTRAIT,
)
from display.flight_order_and_maps.map_plotter_shared_utilities import (
    get_map_choices,
    get_available_map_source_choices_for_navigation_task,
    get_available_map_source_definitions_for_navigation_task,
    validate_map_zoom_level,
)
from display.flight_order_and_maps.mbtiles_facade import get_map_details

from display.models import (
    NavigationTask,
    Contest,
    Person,
    Team,
    Scorecard,
    FlightOrderConfiguration,
    UserUploadedMap,
    TokenType,
    UserTokenGrant,
    Club,
)

from display.models.contest import default_standings_points_table
from display.models.scorecard_and_gate_score import DURATION_NORMALIZATION_POLICIES, SCORECARD_CONFIG_FIELDS
from display.models.user_uploaded_map import validate_file_size
from display.models.my_user import MyUser
from display.utilities.country_code_utilities import get_country_code_from_location, CountryNotFoundException
from display.services.task_type_visibility import can_user_see_task_subtype
from display.services.task_scoring import validate_task_value
from display.utilities.task_types import (
    ANR_CORRIDOR,
    FAMILY_CHOICES,
    PRECISION,
    QMAX_POLICIES,
    SCORING_MODELS,
    SCORING_PENALTIES,
    SCORING_QUALITY,
    stored_task_type,
    task_types_in_family,
)

FILE_TYPE_CSV = "csv"
FILE_TYPE_FLIGHTCONTEST_GPX = "fcgpx"
FILE_TYPE_KML = "kml"
FILE_TYPES = (
    (FILE_TYPE_CSV, "CSV"),
    (FILE_TYPE_FLIGHTCONTEST_GPX, "FlightContest GPX file"),
    (FILE_TYPE_KML, "KML/KMZ file"),
)


class ShareForm(forms.Form):
    PUBLIC = "public"
    PRIVATE = "private"
    PUBLICITY = (
        (PUBLIC, "Public, visible by all"),
        (PRIVATE, "Private, visible to users with permission"),
    )
    publicity = forms.ChoiceField(widget=forms.RadioSelect, choices=PUBLICITY)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_class = "form mt-4"
        self.helper.layout = Layout(
            Field("publicity"),
            ButtonHolder(Submit("submit", "Save")),
        )


class ContestantMapForm(forms.Form):
    size = forms.ChoiceField(choices=MAP_SIZES, initial=A4)
    dpi = forms.IntegerField(initial=300, min_value=100, max_value=300)
    orientation = forms.ChoiceField(choices=ORIENTATIONS, initial=PORTRAIT)
    scale = forms.ChoiceField(choices=SCALES, initial=SCALE_TO_FIT)
    map_source = forms.ChoiceField(choices=[], required=False)
    include_openaip_overlay = forms.BooleanField(
        initial=False,
        required=False,
        help_text="Render OpenAIP on top of the selected map source.",
    )
    zoom_level = forms.TypedChoiceField(coerce=int, initial=12, choices=[(i, i) for i in range(1, 15)])

    include_annotations = forms.BooleanField(initial=True, required=False)
    include_contestant_declarations = forms.BooleanField(
        initial=True,
        required=False,
        help_text="If enabled, contestant-specific declaration route data will be rendered when available. Disable to render the generic task route.",
    )
    plot_track_between_waypoints = forms.BooleanField(initial=True, required=False)
    include_meridians_and_parallels_lines = forms.BooleanField(
        initial=True,
        required=False,
        help_text="If true, navigation map is overlaid with meridians and parallels. Disable if map source already has this",
    )

    line_width = forms.FloatField(initial=0.5, min_value=0.1, max_value=10)
    minute_mark_line_width = forms.FloatField(initial=0.5, min_value=0.1, max_value=10)
    colour = forms.CharField(initial="#0000ff", max_length=7, widget=forms.HiddenInput())

    def clean(self):
        cleaned_data = super().clean()
        # zoom_level is absent from cleaned_data (not None) when its own field-level
        # validation already failed - e.g. missing/invalid submission - in which case the
        # user already sees that field's own error and this cross-field check would just
        # crash with a raw TypeError (int <= None) instead of a graceful validation error.
        if "zoom_level" in cleaned_data:
            validate_map_zoom_level(cleaned_data.get("map_source"), None, cleaned_data["zoom_level"])
        return cleaned_data

    def __init__(self, *args, **kwargs):
        self.redirect_url = kwargs.pop("redirect_url", "#")
        self.map_source_choices = kwargs.pop("map_source_choices", None)
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_class = "form mt-4"
        self.helper.layout = Layout(
            Fieldset(
                "Map details",
                "size",
                "dpi",
                "orientation",
                "scale",
                "map_source",
                "include_openaip_overlay",
                "zoom_level",
                "include_annotations",
                "include_contestant_declarations",
                "plot_track_between_waypoints",
                "include_meridians_and_parallels_lines",
                "line_width",
                "minute_mark_line_width",
            ),
            Field("colour", type="hidden"),
            HTML(
                '<h5 class="text-lg font-semibold mt-4">Pick a colour for the route</h5><div id="picker" class="mx-auto mt-2" style="margin-bottom: 15px"></div>'
            ),
            HTML(
                """<div role="alert" class="alert alert-warning mt-4">
                <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="lucide lucide-triangle-alert stroke-current shrink-0 h-6 w-6"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4"/><path d="M12 17h.01"/></svg>
                <span><b>Caution:</b> Map generation may require several minutes. Using large zoom levels (e.g., above 12) with significant scales (e.g., 1:200,000 or higher) could result in an out of memory error. If this occurs, kindly decrease the zoom level (use a lower number).</span>
            </div>"""
            ),
            ButtonHolder(
                Submit("submit", "Submit"), HTML(f'<a href="{self.redirect_url}" class="btn btn-secondary">Back</a>')
            ),
        )
        self.fields["map_source"].choices = self.map_source_choices or get_map_choices()


class UserUploadedMapForm(forms.ModelForm):
    class Meta:
        model = UserUploadedMap
        exclude = (
            "thumbnail",
            "unprotected",
            "minimum_zoom_level",
            "maximum_zoom_level",
            "processing_status",
            "processing_error",
            "published_service_key",
            "published_relative_path",
            "published_at",
        )
        # widgets = {"map_file": FileInput(attrs={'accept': 'application/vnd.mapbox-vector-tile'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_class = "form mt-4"
        self.helper.attrs = {"enctype": "multipart/form-data"}
        self.helper.layout = Layout(
            Fieldset("User map", "name", "default_zoom_level", "attribution", "map_file"),
            Field("user", type="hidden"),
            ButtonHolder(Submit("submit", "Submit")),
        )


class FlightOrderConfigurationForm(forms.ModelForm):
    class Meta:
        model = FlightOrderConfiguration
        exclude = ("navigation_task",)

    def clean_map_source(self):
        map_source = self.cleaned_data.get("map_source")
        if not map_source:
            return map_source

        valid_map_sources = {choice[0] for choice in self.fields["map_source"].choices}
        if map_source not in valid_map_sources:
            raise ValidationError("Select a valid choice. That choice is not one of the available choices.")

        return map_source

    def clean(self):
        cleaned_data = super().clean()
        if "map_source" in self.errors or not cleaned_data.get("map_source"):
            return cleaned_data

        validate_map_zoom_level(cleaned_data.get("map_source"), None, cleaned_data.get("map_zoom_level"))
        if not self.errors and self.instance.navigation_task_id:
            from display.flight_order_and_maps.generate_flight_orders import flight_order_map_memory_error

            configuration = copy.copy(self.instance)
            for field_name, value in cleaned_data.items():
                setattr(configuration, field_name, value)
            if error := flight_order_map_memory_error(self.instance.navigation_task, configuration):
                self.add_error("map_zoom_level", error)
        return cleaned_data

    def __init__(self, *args, **kwargs):
        self.map_source_choices = kwargs.pop("map_source_choices", None)
        super().__init__(*args, **kwargs)
        self.fields["map_source"].choices = self.map_source_choices or get_map_choices()
        self.instance._meta.get_field("map_source").choices = self.fields["map_source"].choices
        self.helper = FormHelper()
        self.helper.layout = Layout(
            HTML(
                """<div role="alert" class="alert alert-warning mt-4">
                <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="lucide lucide-triangle-alert stroke-current shrink-0 h-6 w-6"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4"/><path d="M12 17h.01"/></svg>
                <span><b>Caution:</b> Map generation may require several minutes. Using large zoom levels (e.g., above 12) with significant scales (e.g., 1:200,000 or higher) could result in an out of memory error. If this occurs, kindly decrease the zoom level (use a lower number). Be sure to test map generation when changing the values here.</span>
            </div>"""
            ),
            Fieldset(
                "Map options",
                "document_size",
                "map_source",
                "map_orientation",
                "map_zoom_level",
                "map_scale",
                "map_dpi",
                "map_include_annotations",
                "map_include_contestant_declarations",
                "map_plot_track_between_waypoints",
                "map_include_meridians_and_parallels_lines",
                "map_include_openaip_overlay",
                "map_line_width",
                "map_minute_mark_line_width",
            ),
            Fieldset(
                "Turning point photo options",
                "include_turning_point_images",
                "turning_point_photos_meters_across",
                "turning_point_photos_zoom_level",
            ),
            Fieldset(
                "Unknown leg photo options",
                HTML(
                    "Unknown leg photos are included automatically if unknown legs are present in the route. These are created through the route editor."
                ),
                "unknown_leg_photos_meters_across",
                "unknown_leg_photos_zoom_level",
            ),
            Fieldset(
                "Observation photo options",
                HTML(
                    "If the route includes photo markers, these will be included on one or more separate pages, numbered by "
                    "their place on the page (the photos' names are not printed, they could give away the order of the "
                    "route). The photos are in the order of their names unless randomised."
                ),
                "photos_meters_across",
                "photos_zoom_level",
                "randomize_observation_photos",
            ),
            Field("map_line_colour", type="hidden"),
            HTML(
                '<h3>Pick a colour for the map lines</h3><div id="picker" class="mx-auto mt-4" style="margin-bottom: 10px"></div>'
            ),
            ButtonHolder(Submit("submit", "Submit"), Submit("cancel", "Cancel", css_class="btn-secondary")),
        )


class NavigationTaskForm(forms.ModelForm):
    task_subtype = forms.ChoiceField(required=False, choices=[])

    class Meta:
        model = NavigationTask
        fields = (
            "name",
            "start_time",
            "finish_time",
            "display_background_map",
            "display_secrets",
            "minutes_to_starting_point",
            "planning_time",
            "original_scorecard",
            "task_subtype",
            "minutes_to_landing",
            "wind_speed",
            "wind_direction",
            "allow_self_management",
            "simulator_policy",
            "allow_observation_registration",
            "show_live_score_in_app",
            "calculation_delay_minutes",
        )

    def __init__(self, *args, **kwargs):
        task_family = kwargs.pop("task_family", None)
        user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        self.fields["original_scorecard"].queryset = Scorecard.get_originals()
        # Left out of a submission it keeps the task's value (a new task: the default, "not allowed")
        self.fields["simulator_policy"].required = False
        instance = getattr(self, "instance", None)
        if instance and instance.pk:
            self.fields["original_scorecard"].disabled = True

        subtype_choices = [("", "---------")]
        family_labels = dict(FAMILY_CHOICES)
        subtype_families = [task_family] if task_family else [PRECISION, ANR_CORRIDOR]
        for family in subtype_families:
            family_subtypes = [
                (item.key, item.display_name)
                for item in task_types_in_family(family)
                if can_user_see_task_subtype(user, task_type=family, task_subtype=item.key)
            ]
            if family_subtypes:
                subtype_choices.append((family_labels.get(family, family), family_subtypes))
        self.fields["task_subtype"].choices = subtype_choices

        datetime_widget = forms.DateTimeInput(attrs={"type": "datetime-local", "step": "60"}, format="%Y-%m-%dT%H:%M")
        self.fields["start_time"].widget = datetime_widget
        self.fields["finish_time"].widget = datetime_widget

        self.helper = FormHelper()
        self.helper.layout = Layout(
            Fieldset(
                "Navigation task details",
                "name",
                "start_time",
                "finish_time",
                "original_scorecard",
                "task_subtype",
                "allow_self_management",
                "simulator_policy",
                "allow_observation_registration",
                "show_live_score_in_app",
                "planning_time",
            ),
            Fieldset("Wind", "wind_speed", "wind_direction"),
            Fieldset("Getting to and from the track", "minutes_to_starting_point", "minutes_to_landing"),
            Fieldset(
                "Display control",
                "display_background_map",
                "display_secrets",
                "calculation_delay_minutes",
            ),
            ButtonHolder(Submit("submit", "Submit")),
        )

    def save(self, commit=True):
        instance = super().save(commit=False)
        if commit:
            instance.save()
        return instance


# class BasicScoreOverrideForm(forms.ModelForm):
#     for_gate_types = forms.MultipleChoiceField(initial=[TURNPOINT, SECRETPOINT, STARTINGPOINT, FINISHPOINT],
#                                                choices=GATES_TYPES)
#
#     def __init__(self, *args, **kwargs):
#         super().__init__(*args, **kwargs)
#         if self.instance:
#             # print("Setting initial:|{}".format( self.instance.for_gate_types))
#             self.initial["for_gate_types"] = self.instance.for_gate_types
#
#     class Meta:
#         model = BasicScoreOverride
#         exclude = ("navigation_task",)
#
#     def save(self, commit=True):
#         instance = super().save(commit=False)
#         # print(self.cleaned_data["for_gate_types"])
#         instance.for_gate_types = self.cleaned_data["for_gate_types"]
#         if commit:
#             instance.save()
#         # print(instance.for_gate_types)
#         return instance


# Where the location map of a new contest starts when the organiser has no earlier contest: Europe, with land in view
CONTEST_LOCATION_FALLBACK_VIEW = {"lat": 54, "lng": 12, "zoom": 4}


def last_contest_location(user) -> str:
    """
    The location ("lat,lon") of the most recently created contest the user can change, or "" if there is none.
    Same rule as the "my contests" filter: explicit change permission, superuser status ignored.
    """
    if user is None or not user.is_authenticated:
        return ""
    contests = get_objects_for_user(
        user, "display.change_contest", klass=Contest, accept_global_perms=False, with_superuser=False
    )
    return contests.exclude(location="").order_by("-pk").values_list("location", flat=True).first() or ""


class ContestForm(forms.ModelForm):
    initial_token_grant = forms.ModelChoiceField(queryset=UserTokenGrant.objects.none(), required=False)

    class Meta:
        model = Contest
        exclude = ("contest_teams", "is_featured", "is_public", "latitude", "longitude", "country")

    def clean_overall_result_method(self):
        # A post that leaves it out keeps what an existing contest has; only a new contest gets the default
        method = self.cleaned_data.get("overall_result_method")
        if method:
            return method
        return self.instance.overall_result_method if self.instance.pk else Contest.SUM_OF_SCORES

    def clean_standings_points_table(self):
        table = self.cleaned_data.get("standings_points_table")
        if table is not None:
            return table
        return self.instance.standings_points_table if self.instance.pk else default_standings_points_table()

    def __init__(self, *args, **kwargs):
        token_grant_queryset = kwargs.pop("token_grant_queryset", UserTokenGrant.objects.none())
        managed_club_queryset = kwargs.pop("managed_club_queryset", Club.objects.none())
        user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        self._set_up_location_start(user)
        self.fields["initial_token_grant"].queryset = token_grant_queryset.filter(
            quantity_total__gt=models.F("quantity_consumed")
        )
        self.fields["initial_token_grant"].label = "Initial token grant (optional)"
        self.fields[
            "initial_token_grant"
        ].help_text = "Assign a token immediately when creating the contest. Spent tokens are never restored."
        self.fields["organizing_club"].queryset = managed_club_queryset
        self.fields["organizing_club"].required = False
        # A post that does not mention the overall result (older pages, API clients of the form) keeps the defaults
        self.fields["overall_result_method"].required = False
        self.fields["standings_points_table"].required = False
        datetime_widget = forms.DateTimeInput(attrs={"type": "datetime-local", "step": "60"}, format="%Y-%m-%dT%H:%M")
        self.fields["start_time"].widget = datetime_widget
        self.fields["finish_time"].widget = datetime_widget
        self.helper = FormHelper()
        self.helper.form_class = "form"
        self.helper.attrs = {"enctype": "multipart/form-data"}
        self.helper.layout = Layout(
            Fieldset(
                "Contest details",
                "name",
                "time_zone",
                "start_time",
                "finish_time",
                "organizing_club",
            ),
            Fieldset(
                "Contest location",
                "location",
            ),
            Fieldset("Publicity", "contest_website", "header_image", "logo"),
            Fieldset(
                "Advanced (optional, can be changed later)",
                "initial_token_grant",
                "summary_score_sorting_direction",
                "autosum_scores",
                "overall_result_method",
                "standings_points_table",
            ),
            ButtonHolder(Submit("submit", "Submit")),
        )

    def _set_up_location_start(self, user):
        """
        A new contest has no location, and the widget would start its map at 0,0 (open sea). Start it at the
        organiser's last contest instead (also prefilled: the same club usually flies from the same field), or, when
        there is none, at a view of Europe with the field left empty so that the organiser must still click.
        """
        location_field = self.fields["location"]
        location_field.help_text = "Click the map where the contest takes place."
        if self.instance.pk:
            return
        # A posted form (shown again with errors) keeps what was posted; the script only uses the view if that is empty
        last_location = "" if self.is_bound else last_contest_location(user)
        if last_location:
            self.initial["location"] = last_location
            location_field.help_text += " Starts at your last contest's location. Click the map to change it."
        else:
            location_field.widget.attrs["data-start-view"] = json.dumps(CONTEST_LOCATION_FALLBACK_VIEW)

    def clean(self):
        cleaned_data = super().clean()
        location = cleaned_data.get("location")
        if not location:
            raise ValidationError("Please select a valid location for the contest.", code="invalid")

        try:
            lat, lon = [float(x) for x in location.split(",")]
            country_code = get_country_code_from_location(lat, lon)
            cleaned_data["country_code"] = country_code
        except (ValueError, TypeError):
            raise ValidationError("Invalid location format. Expected 'latitude,longitude'.", code="invalid")
        except CountryNotFoundException:
            raise ValidationError(
                f"The contest location {location} is not in a valid country",
                code="invalid",
            )
        return cleaned_data


class ImagePreviewWidget(forms.widgets.FileInput):
    def render(self, name, value, attrs=None, **kwargs):
        if attrs is None:
            attrs = {}
        attrs["class"] = (attrs.get("class", "") + " file-input file-input-bordered w-full max-w-xs").strip()
        input_html = super().render(name, value, attrs=attrs, **kwargs)
        if value and hasattr(value, "url"):
            image_html = mark_safe(
                f'<div class="mt-4"><img src="{value.url}" class="max-w-[200px] max-h-[200px] rounded-lg shadow-md object-cover"/></div>'
            )
            return mark_safe(f"<div>{input_html}{image_html}</div>")
        return input_html


class PersonForm(forms.ModelForm):
    picture = forms.ImageField(widget=ImagePreviewWidget, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_class = "form mt-4"
        self.helper.attrs = {"enctype": "multipart/form-data"}
        self.helper.layout = Layout(
            Fieldset(
                "Create new person", "first_name", "last_name", "phone", "email", "country", "picture", "biography"
            ),
            ButtonHolder(Submit("submit", "Submit")),
        )

    def clean_phone(self):
        phone = self.cleaned_data["phone"]
        if phone is not None and len(phone) > 0:
            existing = Person.objects.filter(phone=phone)
            if self.instance is not None:
                existing = existing.exclude(pk=self.instance.pk)
            if existing.exists():
                raise ValidationError("Phone number must be unique")
        return phone

    class Meta:
        model = Person
        fields = "__all__"


DECLARATION_SLOT_COUNT = 4


def _local_datetime_to_utc_iso(value):
    if value in (None, ""):
        return None
    dt = value if isinstance(value, datetime.datetime) else datetime.datetime.fromisoformat(str(value))
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt.astimezone(datetime.timezone.utc).isoformat()


def _catalogue_turnpoint_choices(navigation_task):
    editable_route = navigation_task.editable_route
    if editable_route is None:
        return []
    choices = []
    for item in editable_route.get_catalogue_turnpoints():
        name = item.get("properties", {}).get("name")
        if name and name not in {"SP", "MP", "FP"}:
            choices.append((name, name))
    return choices


def _known_time_gate_names(navigation_task):
    editable_route = navigation_task.editable_route
    if editable_route is None:
        return []
    result = []
    for item in editable_route.get_known_time_gates():
        name = item.get("properties", {}).get("name")
        if name:
            result.append(name)
    return result


from django import forms
from django.db.models import QuerySet
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout, Fieldset, Submit, HTML, ButtonHolder, Row, Column
from django.utils.translation import gettext_lazy as _
from .models import NavigationTask, ContestantTrack


class BatchContestantUpdateForm(forms.Form):
    contestant_ids = forms.MultipleChoiceField(
        widget=forms.CheckboxSelectMultiple,
        required=True,
        label="Contestants",
    )
    update_wind = forms.BooleanField(required=False, label="Update wind speed/direction")
    wind_speed = forms.FloatField(required=False, min_value=0, max_value=40, label="Wind speed (knots)")
    wind_direction = forms.FloatField(required=False, min_value=0, max_value=360, label="Wind direction (°)")
    shift_times = forms.BooleanField(required=False, label="Shift contestant times")
    time_shift_minutes = forms.FloatField(required=False, label="Shift by (minutes, use negative to move earlier)")

    def __init__(self, *args, navigation_task=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.navigation_task = navigation_task
        if navigation_task:
            from display.utilities.calculator_running_utilities import is_calculator_running, is_dispatch_pending

            choices = []
            for c in navigation_task.contestant_set.select_related("contestanttrack").order_by("takeoff_time"):
                # Exclude only contestants whose calculator is *currently* running - not merely
                # ones whose calculator has ever started. calculator_started is set once at
                # dispatch and never reverts to False on a normal finish, so filtering on it
                # instead would permanently lock out batch time edits (e.g. fixing a wrong
                # takeoff time) for any contestant who has already flown. See GH #29.
                currently_running = is_calculator_running(c.pk) or is_dispatch_pending(c.pk)
                if not currently_running:
                    choices.append((str(c.pk), str(c)))
            self.fields["contestant_ids"].choices = choices

        self.helper = FormHelper()
        self.helper.layout = Layout(
            Fieldset(
                "Select Contestants",
                "contestant_ids",
            ),
            Fieldset(
                "Operation: Update Wind",
                "update_wind",
                Row(
                    Column("wind_speed", css_class="form-group col-md-6 mb-0"),
                    Column("wind_direction", css_class="form-group col-md-6 mb-0"),
                ),
            ),
            Fieldset(
                "Operation: Shift Times",
                "shift_times",
                "time_shift_minutes",
            ),
            ButtonHolder(Submit("submit", "Apply Changes", css_class="btn-primary")),
        )

    def clean(self):
        cd = super().clean()
        if cd.get("update_wind"):
            if cd.get("wind_speed") is None:
                self.add_error("wind_speed", "Wind speed is required when updating wind.")
            if cd.get("wind_direction") is None:
                self.add_error("wind_direction", "Wind direction is required when updating wind.")
        if cd.get("shift_times") and cd.get("time_shift_minutes") is None:
            self.add_error("time_shift_minutes", "Shift amount is required when shifting times.")
        if not cd.get("update_wind") and not cd.get("shift_times"):
            raise forms.ValidationError("Please select at least one operation (update wind or shift times).")
        return cd


class ContestantRecalculateWithStartTimeForm(forms.Form):
    starting_point_time = forms.DateTimeField(
        label="New time at starting point",
        widget=forms.DateTimeInput(attrs={"type": "datetime-local", "step": "1"}, format="%Y-%m-%dT%H:%M:%S"),
        help_text="The time the contestant is expected to cross the starting point",
    )

    def __init__(self, *args, **kwargs):
        self.contestant = kwargs.pop("contestant")
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Fieldset(
                "Update Starting Point Time and Recalculate",
                "starting_point_time",
            ),
            HTML(
                "<p class='text-error font-bold mb-4'>Warning: This will delete the current contestant and create a new one with the same positions but updated timing. All current scores for this contestant will be lost.</p>"
            ),
            ButtonHolder(Submit("submit", "Recalculate")),
        )


PERMISSIONS_CHOICE = [("nothing", "Nothing"), ("view", "View"), ("change", "Change"), ("delete", "Delete")]


class AddPermissionsForm(forms.Form):
    """
    The user is normally chosen with the type-ahead picker (PersonPickerWidget), which fills in
    user_id. The email field is the fallback for pages without JavaScript, and still works for
    someone who knows the exact address.
    """

    user_id = forms.IntegerField(required=False, widget=forms.HiddenInput)
    email = forms.EmailField(required=False, label="Or enter an exact email address")
    permission = forms.ChoiceField(choices=PERMISSIONS_CHOICE)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_class = "form mt-4"
        self.helper.layout = Layout(
            Fieldset(
                "Add Permission",
                HTML(
                    '<label class="label">Search for a user by name</label>'
                    f'<div data-person-picker data-kind="user" data-search-url="{reverse("people_search")}" '
                    'data-target="id_user_id" data-placeholder="Type a name to search"></div>'
                ),
                "user_id",
                "email",
                "permission",
            ),
            ButtonHolder(Submit("submit", "Add")),
        )

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data.get("user_id") and not cleaned_data.get("email"):
            raise forms.ValidationError("Search for a user by name, or enter their exact email address.")
        return cleaned_data

    def target_user(self):
        """The chosen account, or None if it does not exist."""
        from display.models import MyUser

        if self.cleaned_data.get("user_id"):
            return MyUser.objects.filter(pk=self.cleaned_data["user_id"]).first()
        return MyUser.objects.filter(email__iexact=self.cleaned_data["email"]).first()


class ChangePermissionsForm(forms.Form):
    permission = forms.ChoiceField(choices=PERMISSIONS_CHOICE)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_class = "form mt-4"
        self.helper.layout = Layout(
            Fieldset(
                "Change Permission",
                "permission",
            ),
            ButtonHolder(Submit("submit", "Update")),
        )


class GPXTrackImportForm(forms.Form):
    track_file = forms.FileField(validators=[FileExtensionValidator(allowed_extensions=["gpx"])], required=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_class = "form mt-4"
        self.helper.attrs = {"enctype": "multipart/form-data"}
        self.helper.layout = Layout(
            Fieldset(
                "GPX Track upload",
                "track_file",
            ),
            ButtonHolder(Submit("submit", "Submit")),
        )


class ScorecardForm(forms.ModelForm):
    corridor_width = forms.FloatField()

    # Phase 2 of the scorecard-system review roadmap moved these 26 fields off of real
    # Scorecard columns and onto Scorecard.config (see ConfigField in
    # models/scorecard_and_gate_score.py). ModelForm's `exclude`-based auto-introspection
    # (construct_instance(), django/forms/models.py) only ever applies real model fields to
    # the instance on save - a plain (name-matching) declared field here would validate but
    # then be silently dropped, exactly like this form's pre-existing `corridor_width` (never
    # applied by construct_instance() either, applied manually - see save() below). Declared
    # explicitly, with save() below applying them, so the organizer-facing form keeps
    # actually writing what it lets you edit.
    backtracking_penalty = forms.FloatField()
    backtracking_bearing_difference = forms.FloatField()
    backtracking_grace_time_seconds = forms.FloatField()
    backtracking_maximum_penalty = forms.FloatField()
    # Blank means the percentage of the task type (see display.services.task_scoring).
    backtracking_penalty_percentage = forms.FloatField(required=False, min_value=0, max_value=100)
    prohibited_zone_penalty = forms.FloatField()
    prohibited_zone_grace_time = forms.FloatField()
    prohibited_zone_maximum = forms.FloatField()
    penalty_zone_grace_time = forms.FloatField()
    penalty_zone_penalty_per_second = forms.FloatField()
    penalty_zone_maximum = forms.FloatField()
    corridor_grace_time = forms.IntegerField()
    corridor_outside_penalty = forms.FloatField()
    corridor_maximum_penalty = forms.FloatField()
    corridor_maximum_penalty_is_per_leg = forms.BooleanField(required=False)
    anr_route_to_sp_penalty = forms.FloatField()
    anr_route_from_fp_penalty = forms.FloatField()
    compulsory_timing_tolerance_seconds = forms.IntegerField()
    compulsory_timing_penalty_per_second = forms.FloatField(min_value=0)
    turnpoint_hunt_time_gate_value = forms.FloatField(min_value=0)
    maximum_task_duration_minutes = forms.IntegerField(required=False)
    maximum_task_duration_penalty = forms.FloatField()
    fuel_deadline_penalty = forms.FloatField()
    duration_normalization_policy = forms.ChoiceField(choices=DURATION_NORMALIZATION_POLICIES, required=False)
    duration_residual_fuel_required = forms.BooleanField(required=False)
    duration_landing_area_penalty_percent = forms.FloatField(min_value=0, max_value=100)
    circle_radius_min_m = forms.FloatField()
    circle_radius_max_m = forms.FloatField()
    circle_altitude_band_ft = forms.FloatField(min_value=0)
    circle_altitude_penalty_percent = forms.FloatField(min_value=0, max_value=100)
    circle_centre_outside_penalty_percent = forms.FloatField(min_value=0, max_value=100)
    speed_keeping_enabled = forms.BooleanField(required=False)
    speed_keeping_tolerance_kt = forms.FloatField()
    speed_keeping_penalty_per_kt = forms.FloatField()
    speed_term_value = forms.FloatField(min_value=0)
    # min_value=0: see the matching comment in admin.py's ScorecardAdminForm.
    turnpoint_hunt_sequence_bonus = forms.FloatField(min_value=0)
    observation_hidden_gate_value = forms.FloatField(min_value=0)
    observation_photo_penalty = forms.FloatField(min_value=0)
    observation_photo_value = forms.FloatField(min_value=0)
    observation_photo_full_tolerance_mm = forms.FloatField(required=False, min_value=0)
    observation_photo_half_tolerance_mm = forms.FloatField(required=False, min_value=0)
    # Blank means the default of the task type (see display.services.task_scoring.scoring_parameters_for).
    scoring_model = forms.ChoiceField(choices=[("", "Task type default")] + list(SCORING_MODELS), required=False)
    qmax_policy = forms.ChoiceField(choices=[("", "Task type default")] + list(QMAX_POLICIES), required=False)
    task_value = forms.FloatField(required=False)

    def clean(self):
        cleaned_data = super().clean()
        navigation_task = getattr(self.instance, "navigation_task_override", None)
        default_model = stored_task_type(navigation_task).scoring_model if navigation_task else SCORING_PENALTIES
        if (cleaned_data.get("scoring_model") or default_model) == SCORING_QUALITY and cleaned_data.get("task_value"):
            problem = validate_task_value(cleaned_data["task_value"])
            if problem:
                self.add_error("task_value", problem)
        return cleaned_data

    class Meta:
        model = Scorecard
        # Phase 2e of the scorecard-system review roadmap dropped the legacy_* columns for
        # real (migration 0174) - no longer anything to exclude by name here.
        exclude = (
            "name",
            "original",
            "included_fields",
            "calculator",
            "task_type",
            "use_procedure_turns",
            "free_text",
            "config",
        )

    def save(self, commit=True):
        instance = super().save(commit=False)
        # See the class docstring comment above the declared fields: construct_instance()
        # only ever applies real model fields, so these 26 config-backed ones need applying
        # by hand.
        for field_name in SCORECARD_CONFIG_FIELDS:
            setattr(instance, field_name, self.cleaned_data[field_name])
        if commit:
            instance.save()
        return instance

    def __init__(self, *args, **kwargs):
        instance = kwargs.get("instance", None)
        if instance:
            # Only corridor_width used to need this - it isn't a model field at all. Now
            # that the 26 SCORECARD_CONFIG_FIELDS are declared form fields backed by
            # ConfigField properties rather than real model fields too, ModelForm's usual
            # instance-to-initial-data path (model_to_dict(), which only looks at real model
            # fields) can't see them either - without this, editing an existing scorecard
            # would render every one of them blank instead of its current value.
            initial = {"corridor_width": instance.corridor_width}
            initial.update({field: getattr(instance, field) for field in SCORECARD_CONFIG_FIELDS})
            initial.update(kwargs.get("initial") or {})
            kwargs["initial"] = initial
        super().__init__(*args, **kwargs)

        # ModelForm auto-generates a field's .label from the model field's verbose_name
        # (fields_for_model(), django/forms/models.py) - for a field with no explicit
        # verbose_name, Django defaults that to capfirst(name.replace("_", " ")). The 26
        # SCORECARD_CONFIG_FIELDS declared above aren't model fields, so they never go
        # through that path and keep label=None. Rendering through a BoundField (plain
        # template display) falls back to a pretty name anyway, masking this - but
        # views.py's _extract_values_from_form() (used by the scorecard detail page) reads
        # form.fields[name].label directly, so without this every one of these 26 rows
        # showed "None:" as its label instead of e.g. "Backtracking penalty".
        for field_name in SCORECARD_CONFIG_FIELDS:
            self.fields[field_name].label = capfirst(field_name.replace("_", " "))

        # __init__ runs on every construction, including every POST to the scorecard
        # override page - self.instance.included_fields is a live list stored in
        # Scorecard.config (see the included_fields property), so appending here
        # unconditionally added another copy of the matching block on every save of a
        # navigation task with one of these subtypes, growing without bound. Guard each
        # append with a check for whether a block with that title is already present.
        existing_block_titles = {block[0] for block in self.instance.included_fields}

        def _append_block_once(block: list) -> None:
            if block[0] not in existing_block_titles:
                self.instance.included_fields.append(block)
                existing_block_titles.add(block[0])

        navigation_task = getattr(self.instance, "navigation_task_override", None)
        if navigation_task and stored_task_type(navigation_task).scores_turnpoint_hunt_targets:
            _append_block_once(
                [
                    "Turnpoint hunt configuration",
                    "compulsory_timing_tolerance_seconds",
                    "compulsory_timing_penalty_per_second",
                    "turnpoint_hunt_time_gate_value",
                    "maximum_task_duration_minutes",
                    "maximum_task_duration_penalty",
                    "fuel_deadline_penalty",
                ]
            )
        if navigation_task and stored_task_type(navigation_task).has_auxiliary_route_checks:
            _append_block_once(
                [
                    "ANR catalogue configuration",
                    "anr_route_to_sp_penalty",
                    "anr_route_from_fp_penalty",
                ]
            )
        if navigation_task and stored_task_type(navigation_task).scores_duration:
            _append_block_once(
                [
                    "Duration configuration",
                    "duration_landing_area_penalty_percent",
                    "duration_residual_fuel_required",
                ]
            )
        if navigation_task and stored_task_type(navigation_task).scores_circle:
            _append_block_once(
                [
                    "Circle configuration",
                    "circle_radius_min_m",
                    "circle_radius_max_m",
                    "circle_altitude_band_ft",
                    "circle_altitude_penalty_percent",
                    "circle_centre_outside_penalty_percent",
                ]
            )
        if navigation_task and stored_task_type(navigation_task).hidden_gate_value_field:
            _append_block_once(["Hidden gates", "observation_hidden_gate_value"])
        if navigation_task and stored_task_type(navigation_task).scores_speed_keeping:
            _append_block_once(
                [
                    "Speed configuration",
                    "speed_term_value",
                    "speed_keeping_enabled",
                    "speed_keeping_tolerance_kt",
                    "speed_keeping_penalty_per_kt",
                ]
            )
        if navigation_task and stored_task_type(navigation_task).scoring_model == SCORING_QUALITY:
            _append_block_once(["Task score", "scoring_model", "qmax_policy", "task_value"])

        self.helper = FormHelper()
        self.helper.form_class = "form mt-4"
        self.helper.layout = Layout(
            Fieldset("Score sorting direction", "score_sorting_direction"),
            *[
                Fieldset(*[field for field in block if field != "corridor_width"])
                for block in self.instance.included_fields
            ],
            *[
                Field(key, type="hidden")
                for key in self.fields.keys()
                if (key not in self.instance.visible_fields and key != "score_sorting_direction")
                or key == "corridor_width"
            ],
            ButtonHolder(
                Submit("submit", "Submit"),
                Submit(
                    "cancel",
                    "Cancel",
                    css_class="btn-danger",
                ),
            ),
        )


class GateScoreForm(forms.Form):
    # Phase 2e of the scorecard-system review roadmap: GateScore is no longer a database
    # table - this form is bound to a Scorecard + gate_type (GateScoreForm(scorecard=...,
    # gate_type=...)) instead of a GateScore instance, and reads/writes
    # Scorecard.config["gates"][gate_type] via GateScoreValue
    # (models/scorecard_and_gate_score.py). Same 11 editable fields the previous ModelForm's
    # fields="__all__" ended up exposing once id/scorecard/gate_type were hidden by
    # views.py's visible_fields-based pop loop downstream - those three were never meant to
    # be user-editable, so they're not declared here either.
    extended_gate_width = forms.FloatField(required=False)
    bad_crossing_extended_gate_penalty = forms.FloatField(required=False)
    graceperiod_before = forms.FloatField(required=False)
    graceperiod_after = forms.FloatField(required=False)
    maximum_penalty = forms.FloatField(required=False)
    penalty_per_second = forms.FloatField(required=False)
    missed_penalty = forms.FloatField(required=False)
    missed_procedure_turn_penalty = forms.FloatField(required=False)
    backtracking_after_steep_gate_grace_period_seconds = forms.FloatField(required=False)
    backtracking_before_gate_grace_period_nm = forms.FloatField(required=False)
    backtracking_after_gate_grace_period_nm = forms.FloatField(required=False)

    def __init__(self, *args, scorecard, gate_type, **kwargs):
        self.scorecard = scorecard
        self.gate_type = gate_type
        # self.instance (not a Django/ModelForm convention here, just matching that naming so
        # _extract_values_from_form() - shared with ScorecardForm - keeps working unchanged):
        # a GateScoreValue has every field name below as a plain attribute, plus
        # included_fields/visible_fields/get_gate_type_display(), same as GateScore used to.
        self.instance = scorecard.get_gate_scorecard(gate_type)
        initial = dict(kwargs.get("initial") or {})
        for field_name in self.base_fields:
            initial.setdefault(field_name, getattr(self.instance, field_name))
        kwargs["initial"] = initial
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_class = "form mt-4"
        self.helper.layout = Layout(
            *[Fieldset(*block) for block in self.instance.included_fields],
            *[Field(key, type="hidden") for key in self.fields.keys() if key not in self.instance.visible_fields],
            ButtonHolder(
                Submit("submit", "Submit"),
                Submit(
                    "cancel",
                    "Cancel",
                    css_class="btn-danger",
                ),
            ),
        )

    def save(self):
        # Every field here is required=False and none of GateScoreValue's fields declare a
        # None default (all 11 have real numeric defaults, models/scorecard_and_gate_score.py)
        # - so a cleared numeric input's None must never be merged in, or it would permanently
        # overwrite the configured value with None on every future read of this gate.
        cleaned_values = {
            field_name: value for field_name, value in self.cleaned_data.items() if value is not None
        }
        gates = self.scorecard.config.setdefault("gates", {})
        gates.setdefault(self.gate_type, {}).update(cleaned_values)
        self.scorecard.save(update_fields=["config"])


class ScorecardFormSetHelper(FormHelper):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.form_method = "post"
        self.render_required_fields = True


kml_description = HTML(
    """
<p>The KML must contain at least the following:</p>
<ol class="list-decimal list-inside mb-2">
    <li><strong>route</strong>: A path with the name "route" which makes up the route that should be flown.</li>
</ol>
<p>The KML file can optionally also include:</p>
<ol class="list-decimal list-inside space-y-1">
    <li><strong>to</strong>: A path with the name "to" that defines the takeoff gate. This is typically located across the runway.</li>
    <li><strong>ldg</strong>: A path with the name "ldg" that defines the landing gate. This is typically located across the runway. It can be at the same location as the take off gate, but it must be a separate path.</li>
    <li><strong>prohibited</strong>: Zero or more polygons with the name "prohibited_*" where '*' can be replaced with an arbitrary text. These polygons describe prohibited zones either in an ANR context, or can be used to mark airspace that should not be infringed, for instance. Prohibited zones incur a fixed penalty for each entry.</li>
    <li><strong>penalty</strong>: Zero or more polygons with the name "penalty_*" where '*' can be replaced with an arbitrary text. These polygons describe penalty zones where points are added for each second spent inside the zone.</li>
    <li><strong>info</strong>: Zero or more polygons with the name "info_*" where '*' can be replaced with an arbitrary text. These polygons are for information only and not give any penalties. Can be used to indicate RMZ with frequency information, for instance.</li>
</ol>
    """
)


class ImportRouteForm(forms.Form):
    """Used to import routes as editable route."""

    name = forms.CharField(help_text="The name the route should be saved as.")
    file = forms.FileField(
        help_text="Route file to import. File type is inferred from the file suffix. Supported files are .csv, .kml, .kmz, and FlightContest .gpx. Note that the imported route does not respect the Flight Contest pre-calculated gate lines. Gate lines are calculated by airsports."
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Fieldset("Route import", "name", "file"),
            kml_description,
            ButtonHolder(Submit("submit", "Submit")),
        )


class DeleteUserForm(forms.Form):
    email = forms.EmailField(help_text="The e-mail of the user you wish to delete")
    send_email = forms.BooleanField(
        help_text="Should we automatically send a deletion acknowledgement email to the user", required=False
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Fieldset("User selection", "email", "send_email"),
            ButtonHolder(Submit("submit", "Submit")),
        )


class SignUpForm(forms.Form):
    first_name = forms.CharField(max_length=255)
    last_name = forms.CharField(max_length=255)
    email = forms.EmailField(max_length=255)
    country = forms.ChoiceField(choices=[])
    # min_length matches Firebase Auth's own password requirement (auth.create_user rejects
    # anything shorter) - without this, a too-short password passed Django's validation here and
    # then crashed signup() with an unhandled Firebase ValueError instead of a clean form error.
    password = forms.CharField(
        widget=forms.PasswordInput,
        min_length=6,
        error_messages={"min_length": "Password must be at least 6 characters long."},
    )
    password_confirm = forms.CharField(widget=forms.PasswordInput)
    # Against bots (display/utilities/signup_protection.py): when the form was shown, signed, and a field that is
    # hidden from people and so only ever filled in by something that fills in every field it finds.
    form_started = forms.CharField(required=False, widget=forms.HiddenInput)
    website = forms.CharField(
        required=False,
        label="Leave this field empty",
        widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["country"].choices = Person._meta.get_field("country").choices
        self.helper = FormHelper()
        self.helper.form_class = "form"
        self.helper.layout = Layout(
            Fieldset(
                "Personal Information",
                "first_name",
                "last_name",
                "email",
                "country",
            ),
            Fieldset(
                "Security",
                "password",
                "password_confirm",
            ),
            "form_started",
            Div("website", css_class="hidden", aria_hidden="true"),
            ButtonHolder(Submit("submit", "Sign Up")),
        )

    def clean_email(self):
        email = self.cleaned_data.get("email", "").lower()
        return email

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        password_confirm = cleaned_data.get("password_confirm")

        if password and password_confirm and password != password_confirm:
            self.add_error("password_confirm", "Passwords do not match.")

        return cleaned_data
