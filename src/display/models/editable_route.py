import logging
import typing
from io import BytesIO
from typing import Optional, TextIO

import gpxpy
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import models
from django.db.models import QuerySet
from guardian.shortcuts import get_objects_for_user, get_users_with_perms

from display.fields.my_pickled_object_field import MyPickledObjectField
from display.utilities.coordinate_utilities import calculate_distance_lat_lon
from display.utilities.editable_route_utilities import (
    create_information_zone,
    create_landing_gate,
    create_penalty_zone,
    create_prohibited_zone,
    create_takeoff_gate,
    create_track_block,
    get_quadratic_bezier_points,
)
from display.utilities.gate_definitions import (
    DUMMY,
    FINISHPOINT,
    SECRETPOINT,
    STARTINGPOINT,
    UNKNOWN_LEG,
)
from display.utilities.task_types import (
    AIRSPORTS,
    AIRSPORT_CHALLENGE,
    ANR_CORRIDOR,
    LANDING,
    POKER,
    PRECISION,
    task_type_or_unspecified,
)
from display.waypoint import Waypoint

if typing.TYPE_CHECKING:
    from display.models import Route, Scorecard

logger = logging.getLogger(__name__)


class EditableRoute(models.Model):
    """
    Model to hold the routes created by users in the Route editor.
    """

    name = models.CharField(max_length=200, help_text="User-friendly name")
    route = MyPickledObjectField(
        default=list,
        help_text="""
    List of route elements. Each route element is a dictionary with the required key "feature_type" which is used to 
    define the kind of route element that is being described. Legal values are: 
    ['track', 'to', 'ldg', 'prohibited_*', 'info_*', 'penalty_*']. 
    Each element can be included multiple times except for 'track' which can appear at most once.
    """,
    )
    settings = MyPickledObjectField(default=dict, help_text="Settings for the route editor")
    number_of_waypoints = models.IntegerField(default=0)
    route_length = models.FloatField(default=0, help_text="NM")
    thumbnail = models.ImageField(upload_to="route_thumbnails/", blank=True, null=True)
    updated_at = models.DateTimeField(
        auto_now=True, null=True, help_text="When this editable route's content was last saved."
    )
    intended_task_types = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "Task subtype keys (legacy shims and/or CIMA subtypes) this route was designed for. "
            "User-declared and purely advisory - it never restricts which task types can actually "
            "be created from this route; see compatible_task_types for that. An empty list means "
            "the route creator has not declared an intent."
        ),
    )
    compatible_task_types = models.JSONField(
        default=list,
        blank=True,
        help_text=(
            "Task subtype keys this route's authored content actually satisfies the requirements "
            "of, computed by display.services.route_compatibility from the route's features. "
            "Canonical: this is what gates task-type/route selection in the task creation wizards. "
            "Recomputed on every save()."
        ),
    )
    compatibility_ruleset_version = models.IntegerField(
        default=0,
        help_text="ROUTE_COMPATIBILITY_RULESET_VERSION compatible_task_types was last computed against.",
    )

    class Meta:
        ordering = ("name", "pk")

    @classmethod
    def get_for_user(cls, user: User) -> QuerySet:
        return get_objects_for_user(
            user, "display.change_editableroute", klass=EditableRoute, accept_global_perms=False
        )

    @property
    def editors(self) -> list:
        users = get_users_with_perms(self, attach_perms=True)
        return [user for user, permissions in users.items() if "change_editableroute" in permissions]

    def save(self, *args, **kwargs):
        """
        Overriding save to ensure no waypoint polygons are stored in the route data, and to keep
        compatible_task_types in sync with the route's current content.
        """
        if self.route and isinstance(self.route, dict) and "features" in self.route:
            filtered_features = []
            for feature in self.route["features"]:
                props = feature.get("properties", {})
                if props.get("featureType") == "waypoint_polygon":
                    continue
                if props.get("polygonType") == "waypoint":
                    continue
                filtered_features.append(feature)
            self.route["features"] = filtered_features

        self.refresh_compatible_task_types()

        super().save(*args, **kwargs)

    def refresh_compatible_task_types(self):
        """
        Recompute compatible_task_types from the route's current content against the canonical
        ruleset. Called automatically from save(); exposed separately so callers with an unsaved
        in-memory route (e.g. a compatibility dry-run) can reuse it without persisting.
        """
        from display.services.route_compatibility import (
            ROUTE_COMPATIBILITY_RULESET_VERSION,
            get_compatible_task_subtypes,
        )

        self.compatible_task_types = get_compatible_task_subtypes(self)
        self.compatibility_ruleset_version = ROUTE_COMPATIBILITY_RULESET_VERSION

    def get_current_compatible_task_types(self) -> list[str]:
        """
        compatible_task_types, recomputed (and stored) first when it was computed under an older ruleset, so a change of
        the ruleset reaches routes that have not been saved since.
        """
        from display.services.route_compatibility import ROUTE_COMPATIBILITY_RULESET_VERSION

        if self.pk is not None and self.compatibility_ruleset_version != ROUTE_COMPATIBILITY_RULESET_VERSION:
            self.refresh_compatible_task_types()
            # A queryset update leaves updated_at alone: the route's content did not change.
            EditableRoute.objects.filter(pk=self.pk).update(
                compatible_task_types=self.compatible_task_types,
                compatibility_ruleset_version=self.compatibility_ruleset_version,
            )
        return self.compatible_task_types

    def calculate_number_of_waypoints(self):
        if track := self.get_track():
            return len(track["geometry"]["coordinates"])
        return 0

    def calculate_route_length(self) -> float:
        """
        Returns the length of the route (m)
        """
        initial_length = 0
        if track := self.get_track():
            path = track["geometry"]["coordinates"]
            for index in range(0, len(path) - 1):
                initial_length += calculate_distance_lat_lon(
                    (path[index][1], path[index][0]), (path[index + 1][1], path[index + 1][0])
                )
        return initial_length

    def create_thumbnail(self) -> Optional[BytesIO]:
        """
        The route's thumbnail image, or None when the route has nothing located to frame.
        """
        from display.flight_order_and_maps.map_plotter import plot_editable_route

        return plot_editable_route(self)

    def __str__(self):
        return self.name

    @property
    def validation_errors(self) -> list[str]:
        """
        Returns a list of validation warnings/errors for the route using its default widths.
        """
        return self.get_validation_errors()

    def get_validation_errors(self, corridor_width: Optional[float] = None) -> list[str]:
        """
        Returns a list of validation warnings/errors for the route.
        :param corridor_width: Optional override for corridor width in NM.
        """
        from display.utilities.corridor_renderer import validate_corridor

        errors = []
        waypoint_list = self._create_waypoint_list(corridor_width=corridor_width)
        if waypoint_list:
            errors.extend(validate_corridor(waypoint_list))
        return errors

    def get_corridor_warnings(self, route, corridor_width: Optional[float] = None) -> list[str]:
        """
        The warnings about how the corridor of [route], a route made from this one for a task, will be drawn (sharp turns
        with a wide corridor). Nothing for a route without a corridor (precision tasks, 2.A1 to 2.A7, poker, landing):
        its turns draw no corridor, so there is nothing for the organiser to look at.
        """
        if not getattr(route, "corridor_polygon", None):
            return []
        return self.get_validation_errors(corridor_width=corridor_width)

    def get_features_type(self, feature_type: str) -> list[dict]:
        return [
            item for item in self.route["features"] if item.get("properties", {}).get("featureType") == feature_type
        ]

    def get_feature_type(self, feature_type: str) -> Optional[dict]:
        try:
            return self.get_features_type(feature_type)[0]
        except IndexError:
            return None

    def get_track(self) -> Optional[dict]:
        """
        Returns the route_path feature, or None if there isn't one with an actual drawn line.

        The route editor's canvas includes an empty route_path feature (a LineString with zero
        coordinates) by default, even for task templates that never ask the user to draw one -
        2.A6 Turnpoint hunt/2.B2 Limited fuel turnpoint hunt explicitly require no route backbone
        at all. Mere feature presence therefore isn't a reliable "this route has a backbone"
        signal: turnpoint_hunt_structural_errors (route_compatibility.py) checks exactly that to
        reject routes with one, so without this guard every route - including ones correctly
        built with no track - would always fail it, making those two subtypes permanently
        unselectable for any route ever authored in the editor. A line needs at least two points
        to represent any actual path, so anything short of that is treated as no track at all;
        every other caller (calculate_number_of_waypoints/calculate_route_length/
        extract_route_primitives's "route_path" primitive/validate_valid_corridor_route) already
        handles None/empty identically to a coordinate-less track, so this is safe everywhere.
        """
        track = self.get_feature_type("route_path")
        if track is None:
            return None
        coordinates = track.get("geometry", {}).get("coordinates") or []
        if len(coordinates) < 2:
            return None
        return track

    def get_track_waypoints(self) -> list[dict]:
        return self.get_features_type("route_waypoint")

    def get_catalogue_turnpoints(self) -> list[dict]:
        return self.get_features_type("catalogue_turnpoint")

    def get_circle_center_markers(self) -> list[dict]:
        return self.get_features_type("circle_center_marker")

    def get_circle_start_markers(self) -> list[dict]:
        return self.get_features_type("circle_start_marker")

    def get_circle_entry_markers(self) -> list[dict]:
        return self.get_features_type("circle_entry_marker")

    def get_circle_exit_markers(self) -> list[dict]:
        return self.get_features_type("circle_exit_marker")

    def get_route_to_sp_paths(self) -> list[dict]:
        return self.get_features_type("route_to_sp_path")

    def get_route_from_fp_paths(self) -> list[dict]:
        return self.get_features_type("route_from_fp_path")

    def get_known_time_gates(self) -> list[dict]:
        return [
            item
            for item in self.route["features"]
            if item.get("properties", {}).get("featureType") == "known_time_gate"
        ]

    def get_hidden_gates(self) -> list[dict]:
        return [
            item
            for item in self.route["features"]
            if item.get("properties", {}).get("featureType") == "route_waypoint"
            and item.get("properties", {}).get("pointType") == SECRETPOINT
        ]

    def get_unknown_leg_waypoints(self) -> list[dict]:
        return [
            item for item in self.get_track_waypoints() if item.get("properties", {}).get("pointType") == UNKNOWN_LEG
        ]

    def get_dummy_waypoints(self) -> list[dict]:
        return [item for item in self.get_track_waypoints() if item.get("properties", {}).get("pointType") == DUMMY]

    def get_observation_photos(self) -> list[dict]:
        return self.get_features_type("observation_photo")

    def get_duration_landing_area_polygons(self) -> list[dict]:
        return [
            item
            for item in self.get_features_type("zone")
            if item.get("properties", {}).get("polygonType") == "duration_landing_area"
        ]

    def get_ordered_track_waypoints(self) -> list[dict]:
        """
        Returns track waypoints sorted by their sequence number.
        """
        waypoints = [
            item
            for item in self.route["features"]
            if item.get("geometry", {}).get("type") == "Point"
            and item.get("properties", {}).get("featureType") == "route_waypoint"
        ]
        return sorted(waypoints, key=lambda x: x["properties"].get("sequence", 0))

    def get_curved_leg_waypoints(self) -> list[dict]:
        """
        The route waypoints that end a curved leg, one per leg. A leg runs from one route waypoint that is not a hidden
        gate to the next: the hidden gates on it split its curve into several curved segments, which are still one
        curved leg (as the route editor's guide counts them, routeLegs in routeIntegrity.ts). A segment is curved when
        the waypoint ending it says so and has a control point (the route builder draws no curve without one); the
        first waypoint ends no segment.
        """
        curved_legs = []
        leg_is_curved = False
        for item in self.get_ordered_track_waypoints()[1:]:
            properties = item["properties"]
            if (
                properties.get("segmentType") == "curved"
                and properties.get("controlLat") is not None
                and properties.get("controlLng") is not None
            ):
                leg_is_curved = True
            if properties.get("pointType") == SECRETPOINT:
                continue
            if leg_is_curved:
                curved_legs.append(item)
            leg_is_curved = False
        return curved_legs

    def get_takeoff_gates(self) -> list:
        return self.get_features_type("takeoff_gate")

    def get_landing_gates(self) -> list:
        return self.get_features_type("landing_gate")

    @staticmethod
    def get_feature_coordinates(feature: dict, flip: bool = True) -> list[tuple[float, float]]:
        """
        Switch lon, lat to lat, lon.
        :param feature:
        :return:
        """
        try:
            coordinates = feature["geometry"]["coordinates"]
            if feature["geometry"]["type"] == "Polygon":
                coordinates = coordinates[0]
            if flip:
                return [tuple(reversed(item)) for item in coordinates]
        except KeyError as e:
            raise ValidationError(f"Malformed internal route: {e}")
        return coordinates

    def validate_valid_corridor_route(self, route_type: str):
        """
        Check that there are no unknown leg waypoints or dummy waypoints in the route. Raise ValidationError.
        """
        track = self.get_track()
        if track is None:
            return
        track_points = self.get_track_waypoints()
        illegal_points = list(filter(lambda k: k["properties"]["pointType"] in (DUMMY, UNKNOWN_LEG), track_points))
        if len(illegal_points) > 0:
            raise ValidationError(
                f"Waypoints of type 'dummy' or 'unknown leg' are not allowed for a {route_type} route. Please remove this from your route or choose another task type."
            )

    def create_landing_route(self):
        from display.models import Route

        route = Route.objects.create(name="", waypoints=[], use_procedure_turns=False)
        self.amend_route_with_additional_features(route)
        if route.landing_gates is None:
            raise ValidationError("Route must have a landing gate")
        route.waypoints = route.landing_gates
        route.save()
        return route

    def _create_waypoint_list(
        self,
        precision_mode: bool = False,
        force_secret_type: bool = False,
        force_anrtp_type: bool = False,
        override_timing_passing_false: bool = False,
        corridor_width: float | None = None,
    ) -> list[Waypoint]:
        """
        Docstring for _create_waypoint_list

        :param self: Description
        :param precision_mode: Description
        :type precision_mode: bool
        :param force_secret_type: Description
        :type force_secret_type: bool
        :param force_anrtp_type: Description
        :param override_timing_passing_false: Description
        :param corridor_width: Width of the corridor in nautical miles
        :return: Description
        :rtype: list[Any]
        """
        from display.utilities.gate_definitions import ANR_TP
        from display.utilities.route_building_utilities import build_waypoint

        track_waypoints = self.get_ordered_track_waypoints()
        if not track_waypoints:
            return []

        waypoint_list = []

        for index, item in enumerate(track_waypoints):
            props = item["properties"]
            lon, lat = item["geometry"]["coordinates"]

            width = corridor_width if corridor_width else props["width"] / 1852

            # Determine type
            if force_anrtp_type:
                point_type = ANR_TP
            else:
                point_type = SECRETPOINT if force_secret_type else props["pointType"]

            # Determine timing/passing
            if override_timing_passing_false:
                is_timing = False
                is_passing = False
            else:
                is_timing = props.get("isTiming", True)
                is_passing = props.get("isPassing", True)

            # Check for curve from previous point
            if index > 0 and props.get("segmentType") == "curved":
                control_lat = props.get("controlLat")
                control_lng = props.get("controlLng")

                if control_lat is not None and control_lng is not None:
                    prev_item = track_waypoints[index - 1]
                    prev_lon, prev_lat = prev_item["geometry"]["coordinates"]

                    # Calculate Bezier points
                    num_points = 20
                    intermediate_points = get_quadratic_bezier_points(
                        (prev_lat, prev_lon),
                        (lat, lon),
                        (control_lat, control_lng),
                        num_points=num_points,
                    )

                    # Intermediate points (indices 1 to num_points-1)
                    for i in range(1, num_points):
                        p_lat, p_lon = intermediate_points[i]

                        if precision_mode:
                            w = 0.001
                        else:
                            # Linear interpolation
                            prev_width = corridor_width if corridor_width else prev_item["properties"]["width"] / 1852
                            curr_width = corridor_width if corridor_width else props["width"] / 1852
                            t = i / num_points
                            w = prev_width + (curr_width - prev_width) * t

                        waypoint_list.append(
                            build_waypoint(
                                f"Curve {index}.{i}", p_lat, p_lon, "secret", w, False, False, on_curved_segment=True
                            )
                        )

            # Add the current waypoint
            waypoint_list.append(
                build_waypoint(
                    props["name"],
                    lat,
                    lon,
                    point_type,
                    width,
                    is_timing,
                    is_passing,
                    control_latitude=props.get("controlLat"),
                    control_longitude=props.get("controlLng"),
                    end_curved=props.get("segmentType") == "curved",
                )
            )

        return waypoint_list

    def create_precision_route(self, use_procedure_turns: bool, scorecard: "Scorecard") -> Optional["Route"]:
        """
        Build a Route object self as a precision route using the provided scorecard.
        """
        from display.utilities.route_building_utilities import create_precision_route_from_waypoint_list

        waypoint_list = self._create_waypoint_list(precision_mode=True)
        if not waypoint_list:
            return None

        route = create_precision_route_from_waypoint_list(self.name, waypoint_list, use_procedure_turns, scorecard)
        self.amend_route_with_additional_features(route)
        return route

    def create_anr_route(
        self, rounded_corners: bool, corridor_width: float, scorecard: "Scorecard", task_subtype: str | None = None
    ) -> "Route|None":
        """
        Build a Route object self as a ANR route using the provided scorecard.
        """
        from display.utilities.route_building_utilities import create_anr_corridor_route_from_waypoint_list

        self.validate_valid_corridor_route("ANR")
        waypoint_list = self._create_waypoint_list(
            force_anrtp_type=True, override_timing_passing_false=True, corridor_width=corridor_width
        )
        if not waypoint_list:
            return None

        waypoint_list[0].type = STARTINGPOINT
        waypoint_list[0].gate_check = True
        waypoint_list[0].time_check = True
        # waypoint_list[0].width = scorecard.get_extended_gate_width_for_gate_type(STARTINGPOINT)

        waypoint_list[-1].type = FINISHPOINT
        waypoint_list[-1].gate_check = True
        waypoint_list[-1].time_check = True
        # waypoint_list[-1].width = scorecard.get_extended_gate_width_for_gate_type(FINISHPOINT)

        route = create_anr_corridor_route_from_waypoint_list(
            self.name,
            waypoint_list,
            rounded_corners,
            scorecard,
            corridor_width=corridor_width,
            time_gate_width_nm=task_type_or_unspecified(task_subtype).start_finish_gate_width_nm,
        )
        self.amend_route_with_additional_features(route)
        return route

    def create_airsports_route(self, rounded_corners: bool, scorecard: "Scorecard") -> "Route|None":
        """
        Build a Route object self as a airsports race/challenge route using the provided scorecard.
        """
        from display.utilities.route_building_utilities import create_anr_corridor_route_from_waypoint_list

        self.validate_valid_corridor_route("Air Sports Challenge and Air Sports Race")
        waypoint_list = self._create_waypoint_list()
        if not waypoint_list:
            return None

        route = create_anr_corridor_route_from_waypoint_list(self.name, waypoint_list, rounded_corners, scorecard)
        self.amend_route_with_additional_features(route)
        return route

    def amend_route_with_additional_features(self, route: "Route"):
        """
        Add common elements to the route, specifically information, penalty, prohibitive zones and gate polygons.
        """
        from display.models import Prohibited
        from display.utilities.route_building_utilities import create_gate_from_line

        takeoff_gates = self.get_takeoff_gates()
        for index, takeoff_gate in enumerate(takeoff_gates):
            takeoff_gate_line = self.get_feature_coordinates(takeoff_gate)
            if len(takeoff_gate_line) != 2:
                raise ValidationError("Take-off gate should have exactly 2 points")
            gate = create_gate_from_line(takeoff_gate_line, f"Takeoff {index + 1}", "to")
            gate.gate_line = takeoff_gate_line
            route.takeoff_gates.append(gate)
        landing_gates = self.get_landing_gates()
        for index, landing_gate in enumerate(landing_gates):
            landing_gate_line = self.get_feature_coordinates(landing_gate)
            if len(landing_gate_line) != 2:
                raise ValidationError("Landing gate should have exactly 2 points")
            gate = create_gate_from_line(landing_gate_line, f"Landing {index + 1}", "ldg")
            gate.gate_line = landing_gate_line
            route.landing_gates.append(gate)
        route.save()
        # Create prohibited zones
        for feature in self.get_features_type("zone"):
            poly_type = feature["properties"]["polygonType"]
            if poly_type == "waypoint":
                continue
            Prohibited.objects.create(
                name=feature["properties"]["name"],
                route=route,
                path=self.get_feature_coordinates(feature, flip=False),
                type=poly_type,
                # tooltip_position=feature.get("tooltip_position", []),
            )
        from display.models.route import Photo

        for photo in self.get_features_type("observation_photo"):
            # A route has one photo of a name: a second marker of the same name is the same photo
            p, created = Photo.objects.get_or_create(
                name=photo["properties"]["name"],
                route=route,
                defaults={
                    "latitude": photo["geometry"]["coordinates"][1],
                    "longitude": photo["geometry"]["coordinates"][0],
                },
            )
            if not created:
                continue
            try:
                p.generate_image()
            except:
                logger.exception(f"Failed to generate image for photo {p.name}")

    @classmethod
    def _create_route_and_thumbnail(cls, name: str, route: dict) -> "EditableRoute":
        """
        Helper function to create the editable route andgenerate a thumbnail image
        """
        editable_route = EditableRoute.objects.create(name=name, route=route)
        try:
            thumbnail_data = editable_route.create_thumbnail()
            if thumbnail_data:
                editable_route.thumbnail.save(
                    editable_route.name + "_thumbnail.png",
                    ContentFile(thumbnail_data.getvalue()),
                    save=True,
                )
        except Exception:
            logger.exception(
                f"Failed creating thumbnail for EditableRoute {editable_route.pk}. Editable route is still created."
            )
        return editable_route

    def update_thumbnail(self):
        """
        Update the thumbnail image for the editable route.
        """
        try:
            thumbnail_data = self.create_thumbnail()
            if thumbnail_data:
                self.thumbnail.save(
                    self.name + "_thumbnail.png",
                    ContentFile(thumbnail_data.getvalue()),
                    save=True,
                )
            elif self.thumbnail:
                # Nothing located to frame any more (every feature removed): the old picture no longer shows the route.
                self.thumbnail.delete(save=True)
        except Exception:
            logger.exception(f"Failed updating thumbnail for EditableRoute {self.pk}")

    @classmethod
    def create_from_kml(cls, route_name: str, kml_content: TextIO) -> tuple[Optional["EditableRoute"], list[str]]:
        """Create a ediable route from our own kml format."""
        messages = []
        from display.utilities.route_building_utilities import load_features_from_kml

        features = load_features_from_kml(kml_content)
        if "route" not in features:
            messages.append("Fatal: Did not find a 'route' element in the KML file")
            return None, messages
        positions = features.get("route", [])
        if len(positions) == 0:
            messages.append("Fatal: The provided the route has zero length")
            return None, messages

        feature_list = create_track_block([(item[0], item[1]) for item in positions])
        messages.append(f"Found route with {len(positions)} points")

        if take_off_gate_line := features.get("to"):
            if len(take_off_gate_line) == 2:
                feature_list.append(
                    create_takeoff_gate(
                        (
                            (take_off_gate_line[0][1], take_off_gate_line[0][0]),
                            (take_off_gate_line[1][1], take_off_gate_line[1][0]),
                        )
                    )
                )
                messages.append("Found takeoff gate")
        if landing_gate_line := features.get("ldg"):
            if len(landing_gate_line) == 2:
                feature_list.append(
                    create_landing_gate(
                        (
                            (landing_gate_line[0][1], landing_gate_line[0][0]),
                            (landing_gate_line[1][1], landing_gate_line[1][0]),
                        )
                    )
                )
                messages.append("Found landing gate")

        # Map zone types to their creator functions
        zone_creators = {
            "prohibited": create_prohibited_zone,
            "info": create_information_zone,
            "penalty": create_penalty_zone,
        }

        for name in features.keys():
            logger.debug(f"Found feature {name}")
            try:
                zone_type, zone_name = name.split("_", 1)
                if creator := zone_creators.get(zone_type):
                    # Should be lon, lat now.
                    zone_points = [(item[0], item[1]) for item in features[name]]
                    feature_list.append(creator(zone_points, zone_name))
                    messages.append(f"Found {zone_type} polygon {zone_name}")
            except ValueError:
                pass

        route_json = {"type": "FeatureCollection", "features": feature_list}
        editable_route = cls._create_route_and_thumbnail(route_name, route_json)
        logger.debug(messages)
        return editable_route, messages

    @classmethod
    def create_from_csv(cls, name: str, csv_content: list[str]) -> tuple[Optional["EditableRoute"], list[str]]:
        """Create a editable route from our own CSV format."""
        messages = []
        positions = []
        gate_widths = []
        names = []
        types = []
        try:
            for line in csv_content:
                line = [item.strip() for item in line.split(",")]
                positions.append((float(line[2]), float(line[1])))  # CSV contains longitude, latitude
                names.append(line[0])
                gate_widths.append(float(line[4]) * 1852)
                types.append(line[3])
            feature_list = create_track_block(positions, widths=gate_widths, names=names, types=types)
            editable_route = cls._create_route_and_thumbnail(
                name, {"type": "FeatureCollection", "features": feature_list}
            )
            return editable_route, messages
        except Exception as ex:
            logger.exception("Failure when creating route from csv")
            messages.append(str(ex))
        return None, messages

    @classmethod
    def create_from_gpx(cls, name: str, gpx_content: bytes) -> tuple[Optional["EditableRoute"], list[str]]:
        """
        Create a route from flight contest GPX format. Note that this does not include the waypoint lines that are
        defined in the GPX file, these will be calculated internally.
        """
        gpx = gpxpy.parse(gpx_content)
        waypoint_order = []
        waypoint_definitions = {}
        feature_list = []
        messages = []
        logger.debug(f"Routes {gpx.routes}")
        for route in gpx.routes:
            for extension in route.extensions:
                logger.debug(f"Extension {extension.find('route')}")
                if extension.find("route") is not None:
                    route_name = route.name
                    logger.debug("Loading GPX route {}".format(route_name))
                    for point in route.points:
                        waypoint_order.append(point.name)
                gate_extension = extension.find("gate")
                if gate_extension is not None:
                    gate_name = route.name
                    gate_type = gate_extension.attrib["type"].lower()
                    logger.debug(f"Gate {gate_name} is {gate_type}")
                    if gate_type == "to":
                        feature_list.append(
                            create_takeoff_gate(
                                (
                                    (route.points[0].latitude, route.points[0].longitude),
                                    (route.points[1].latitude, route.points[1].longitude),
                                )
                            )
                        )
                        messages.append("Found take-off gate")
                    elif gate_type == "ldg":
                        feature_list.append(
                            create_landing_gate(
                                (
                                    (route.points[0].latitude, route.points[0].longitude),
                                    (route.points[1].latitude, route.points[1].longitude),
                                )
                            )
                        )
                        messages.append("Found landing gate")
                    else:
                        waypoint_definitions[gate_name] = {
                            "position": (float(gate_extension.attrib["lat"]), float(gate_extension.attrib["lon"])),
                            "width": float(gate_extension.attrib["width"]) * 1852,
                            "type": gate_type,
                            "time_check": gate_extension.attrib["notimecheck"] == "no",
                        }

        track_features = create_track_block(
            [waypoint_definitions[name]["position"] for name in waypoint_order],
            names=waypoint_order,
            types=[waypoint_definitions[name]["type"] for name in waypoint_order],
            widths=[waypoint_definitions[name]["width"] for name in waypoint_order],
        )
        feature_list.extend(track_features)
        logger.debug(f"Found route with {len(waypoint_order)} gates")
        messages.append(f"Found route with {len(waypoint_order)} gates")
        editable_route = cls._create_route_and_thumbnail(name, {"type": "FeatureCollection", "features": feature_list})
        return editable_route, messages

    def create_route(
        self,
        task_type: str,
        scorecard: "Scorecard",
        rounded_corners: bool,
        corridor_width: float,
        task_subtype: str | None = None,
    ) -> "Route":
        from display.models import Route
        from display.services.photo_management import observation_photo_name_problems

        # A route saved before names were checked may still have photos of one name: not a task from it until it is fixed
        if problems := observation_photo_name_problems(self):
            raise ValidationError(" ".join(problems))
        if task_type in (PRECISION, POKER):
            if not task_type_or_unspecified(task_subtype).has_backbone:
                # These subtypes have no authored route backbone: the route
                # is entirely free-map markers, so there is no track to turn
                # into Route.waypoints.
                route = Route.objects.create(
                    name=self.name,
                    waypoints=[],
                    takeoff_gates=[],
                    landing_gates=[],
                    use_procedure_turns=False,
                )
                self.amend_route_with_additional_features(route)
            else:
                use_procedure_turns = scorecard.use_procedure_turns
                route = self.create_precision_route(use_procedure_turns, scorecard)
        elif task_type == ANR_CORRIDOR:
            if rounded_corners is None:
                raise ValidationError(f"Missing 'rounded_corners' for task type {task_type}")
            if corridor_width is None:
                raise ValidationError(f"Missing 'corridor_width' for task type {task_type}")
            route = self.create_anr_route(rounded_corners, corridor_width, scorecard, task_subtype)
        elif task_type in (AIRSPORTS, AIRSPORT_CHALLENGE):
            if rounded_corners is None:
                raise ValidationError(f"Missing 'rounded_corners' for task type {task_type}")
            route = self.create_airsports_route(rounded_corners, scorecard)
        elif task_type == LANDING:
            route = self.create_landing_route()
        else:
            raise ValidationError(f"Unknown task type {task_type}")
        return route
