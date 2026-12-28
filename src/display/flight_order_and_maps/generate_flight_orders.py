import datetime
import json
import logging
import os.path
import random
import re
import urllib
import urllib.request
from io import BytesIO
from tempfile import NamedTemporaryFile
from types import SimpleNamespace
from typing import List, Literal, Optional, Tuple

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.figure import Figure
import typst
from cartopy import geodesic
from cartopy.io.img_tiles import GoogleTiles
from django.core.files.storage import default_storage
from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFont, ImageOps
from shapely.geometry import Polygon

from display.flight_order_and_maps.effective_route_rendering import get_effective_route_waypoints
from display.flight_order_and_maps.map_constants import A3, LANDSCAPE, SCALE_TO_FIT
from display.flight_order_and_maps.map_plotter import (
    MEMORY_THRESHOLD_MB,
    PSEUDO_MERCATOR_SPHERE,
    highest_zoom_level_within_memory_limit,
    lowest_fallback_zoom_level,
    plot_route,
    plot_route_within_memory_limit,
)
from display.flight_order_and_maps.map_plotter_shared_utilities import qr_code_image
from display.models import Contestant
from display.models.flight_order_configuration import FlightOrderConfiguration
from display.models.route import Photo
from display.services.photo_management import ordered_observation_photos
from display.services.photo_observations import get_contestant_observation_photos
from display.utilities.calculate_gate_times import PROCEDURE_TURN_DURATION
from display.utilities.task_information import task_type_display_name
from display.utilities.task_types import stored_task_type
from display.utilities.coordinate_utilities import normalise_bearing, utm_from_lat_lon
from display.utilities.cima_scoring_config import CimaScoringConfig
from display.utilities.gate_definitions import (
    CIRCLE_CENTER,
    CIRCLE_ENTRY,
    CIRCLE_EXIT,
    CIRCLE_START,
    DUMMY,
    FINISHPOINT,
    SECRETPOINT,
    STARTINGPOINT,
    UNKNOWN_LEG,
)
from display.utilities.task_types import ANR_CORRIDOR
from display.utilities.wind_utilities import (
    calculate_ground_speed,
    calculate_heading_for_ground_speed,
    calculate_wind_correction_angle,
)
from display.waypoint import Waypoint
from live_tracking_map.settings import MEDIA_ROOT_URL

logger = logging.getLogger(__name__)

_CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _typst_header_footer() -> str:
    return (
        "context [#align(center)[#image("
        + _typst_string("/src/static/img/AirSportsLiveTracking.png")
        + ", width: 35%)]]"
    )


def _typst_map_footer(flight_order_configuration: FlightOrderConfiguration) -> str:
    # "Fit page" has no nominal scale to compare against, so the disclaimer only applies
    # when the user picked a specific fixed scale.
    scale_disclaimer = (
        "The scale bar's printed ratio is this map's actual measured scale, which may differ "
        "very slightly from the scale selected above due to the map projection - this is not an error."
        if flight_order_configuration.map_scale != SCALE_TO_FIT
        else ""
    )
    return (
        # Fixed percentage columns, not (1fr, auto): the image's own "width: 30%" is relative
        # to its grid cell, and an auto-sized cell has no width to be 30% of, which shrank the
        # logo to near-nothing. A 70%/30% split gives the image cell a real width matching
        # what the old bare #align(right)[#image(..., width: 30%)] resolved against (the page).
        "context [#grid(columns: (70%, 30%), align: (left + horizon, right + horizon),"
        + f'[#text(size: 7pt, style: "italic")[#({_typst_string(scale_disclaimer)})]],'
        + "[#align(right)[#image("
        + _typst_string("/src/static/img/AirSportsLiveTrackingWhiteBG.png")
        + ", width: 100%)]])]"
    )


def _typst_string(value) -> str:
    """Render a Python value as a literal Typst string expression.

    Values inserted this way are never parsed as Typst markup, so this is the
    only safe way to embed contestant/team/rules text (which may contain
    "#", "*", "[", "]", etc.) into a generated .typ document.
    """
    text = _CONTROL_CHARACTERS.sub("", str(value))
    return json.dumps(text, ensure_ascii=False)


def _flow_text(text: str) -> str:
    """Collapses single newlines into spaces (as LaTeX's normal paragraph fill
    did) while keeping blank-line paragraph breaks, so free-form rule text
    doesn't hard-wrap at each source line."""
    paragraphs = re.split(r"\n\s*\n", text.strip())
    return "\n\n".join(" ".join(p.split("\n")).strip() for p in paragraphs)


def build_flight_order_map_plot_kwargs(
    navigation_task, flight_order_configuration: FlightOrderConfiguration, contestant=None
) -> dict:
    return {
        "zoom_level": flight_order_configuration.map_zoom_level,
        "landscape": flight_order_configuration.map_orientation == LANDSCAPE,
        "contestant": contestant,
        "include_contestant_declarations": bool(flight_order_configuration.map_include_contestant_declarations),
        "annotations": flight_order_configuration.map_include_annotations,
        "waypoints_only": not flight_order_configuration.map_plot_track_between_waypoints,
        "dpi": flight_order_configuration.map_dpi,
        "scale": flight_order_configuration.map_scale,
        "map_source": flight_order_configuration.map_source,
        "include_openaip_overlay": flight_order_configuration.map_include_openaip_overlay,
        "line_width": flight_order_configuration.map_line_width,
        "minute_mark_line_width": flight_order_configuration.map_minute_mark_line_width,
        "colour": flight_order_configuration.map_line_colour,
        "include_meridians_and_parallels_lines": flight_order_configuration.map_include_meridians_and_parallels_lines,
        # Must match this module's own page margin exactly (see "#set page(... margin: ..."
        # below: left/right 10mm+10mm=20mm, top/bottom 10mm+15mm=25mm) - scale_bar_y's "exactly
        # 10cm" calibration is relative to this figure's own physical cm size, so if that size
        # doesn't match what map_width/map_height (below) actually print at, the whole map -
        # scale bar included - comes out uniformly smaller than intended.
        "horizontal_margin_mm": 20,
        "vertical_margin_mm": 25,
    }


def flight_order_map_memory_error(navigation_task, flight_order_configuration: FlightOrderConfiguration) -> Optional[str]:
    """
    Why the configured flight order map cannot be made for [navigation_task]'s route within the memory limit, naming the
    highest zoom level that would fit, or None if it fits. Only estimates (no map tiles are fetched), from the task's route
    without any contestant's declaration.
    """
    map_plot_kwargs = build_flight_order_map_plot_kwargs(navigation_task, flight_order_configuration)
    zoom_level = map_plot_kwargs.pop("zoom_level")
    size = flight_order_configuration.document_size
    try:
        estimated_mb = plot_route(navigation_task, size, zoom_level=zoom_level, estimate_only=True, **map_plot_kwargs)
        if estimated_mb <= MEMORY_THRESHOLD_MB:
            return None
        highest_zoom_level = highest_zoom_level_within_memory_limit(navigation_task, size, zoom_level - 1, **map_plot_kwargs)
        lowest_zoom_level = lowest_fallback_zoom_level(**map_plot_kwargs)
    except Exception:
        # A task whose route cannot be drawn yet has nothing to check against
        logger.warning(f"Could not estimate the flight order map memory for task {navigation_task.pk}", exc_info=True)
        return None
    message = (
        f"With these settings the map at zoom level {zoom_level} needs about {estimated_mb:.0f} MB, more than the "
        f"{MEMORY_THRESHOLD_MB} MB available."
    )
    if highest_zoom_level is not None:
        return f"{message} The highest zoom level that fits is {highest_zoom_level}."
    return f"{message} It does not fit at zoom level {lowest_zoom_level} either: choose a smaller scale or page size."


def get_flight_order_visual_waypoints(contestant: Contestant, include_contestant_declarations: bool) -> list[Waypoint]:
    effective_waypoints = get_effective_route_waypoints(
        contestant.navigation_task,
        contestant=contestant,
        include_contestant_declarations=include_contestant_declarations,
    )
    waypoints = [waypoint for waypoint in effective_waypoints if waypoint.type != "dummy"]
    payload = getattr(getattr(contestant, "contestanttaskconfiguration", None), "compiled_effective_route_payload", {}) or {}
    if stored_task_type(contestant.navigation_task).has_unknown_legs:
        actual_route_names = {
            item.get("name") for item in (payload.get("actual_route", {}) or {}).get("waypoints", []) if item.get("name")
        }
        if actual_route_names:
            waypoints = [waypoint for waypoint in waypoints if waypoint.name in actual_route_names]
    return waypoints


def _build_decoy_photo_waypoints(navigation_task) -> List[Waypoint]:
    """Decoy photos (2.A5) have no real trigger waypoint - build a synthetic
    one from the organizer-declared location/course so they can be rendered
    and shuffled in among the genuine unknown-leg photos via the same
    waypoint-based image pipeline.
    """
    from display.utilities.route_building_utilities import build_waypoint

    decoy_waypoints = []
    for photo in Photo.objects.filter(route=navigation_task.route, is_decoy=True):
        waypoint = build_waypoint(photo.name, photo.latitude, photo.longitude, "tp", 0.001, False, True)
        course = photo.decoy_course or 0
        # Set both: rendering picks bearing_next or bearing_from_previous
        # depending on the decoy's (randomised) position in the list.
        waypoint.bearing_next = course
        waypoint.bearing_from_previous = course
        decoy_waypoints.append(waypoint)
    return decoy_waypoints


def generate_turning_point_image(
    waypoints: List[Waypoint], index, meters_across: float, zoom_level: int, is_unknown_leg: bool = False
):
    """The parameter waypoints must be the full list of waypoints, otherwise the the plotted track will be wrong."""
    waypoint = waypoints[index]
    imagery = GoogleTiles(style="satellite")
    fig = Figure(figsize=(10, 10))
    ax = fig.add_subplot(projection=imagery.crs)
    ax.add_image(imagery, zoom_level)
    ax.set_aspect("auto")
    ax.plot(waypoint.longitude, waypoint.latitude, transform=PSEUDO_MERCATOR_SPHERE)
    if not is_unknown_leg:
        if index > 0:
            ax.plot(
                [waypoints[index - 1].longitude, waypoints[index].longitude],
                [waypoints[index - 1].latitude, waypoints[index].latitude],
                transform=PSEUDO_MERCATOR_SPHERE,
                color="blue",
                linewidth=2,
            )
        if index < len(waypoints) - 1:
            ax.plot(
                [waypoints[index].longitude, waypoints[index + 1].longitude],
                [waypoints[index].latitude, waypoints[index + 1].latitude],
                transform=PSEUDO_MERCATOR_SPHERE,
                color="blue",
                linewidth=2,
            )
    proj = PSEUDO_MERCATOR_SPHERE
    utm = utm_from_lat_lon(waypoint.latitude, waypoint.longitude)
    centre_x, centre_y = utm.transform_point(waypoint.longitude, waypoint.latitude, proj)
    size = meters_across / 2
    x0, y0 = proj.transform_point(centre_x - size, centre_y - size, utm)
    x1, y1 = proj.transform_point(centre_x + size, centre_y + size, utm)
    extent = [x0, x1, y0, y1]
    ax.set_extent(extent, crs=PSEUDO_MERCATOR_SPHERE)
    circle_points = geodesic.Geodesic().circle(
        lon=waypoint.longitude,
        lat=waypoint.latitude,
        radius=200,
        n_samples=50,
        endpoint=False,
    )
    geom = Polygon(circle_points)
    ax.add_geometries((geom,), crs=PSEUDO_MERCATOR_SPHERE, facecolor="none", edgecolor="red", linewidth=3)
    figdata = BytesIO()
    fig.savefig(figdata, format="png", dpi=200, transparent=True)
    fig.clear()
    figdata.seek(0)
    img = Image.open(figdata, formats=["PNG"])
    if index > 0:
        img2 = img.rotate(waypoint.bearing_from_previous)
    else:
        img2 = img.rotate(waypoint.bearing_next)
    width, height = img2.size
    overlap = 500
    left = overlap
    right = width - overlap
    new_width = right - left
    aspect = 16 / 13
    vertical_centre = height / 2
    vertical = new_width / (2 * aspect)
    top = int(vertical_centre - vertical)
    bottom = int(vertical_centre + vertical)
    cropped = img2.crop((left, top, right, bottom))
    draw = ImageDraw.Draw(cropped)
    if is_unknown_leg:
        fnt = ImageFont.truetype("/src/fonts/OpenSans-Bold.ttf", 100)
        draw.text(
            (10, 10),
            f"{int(round(waypoint.bearing_next))}",
            font=fnt,
            fill=(255, 0, 0, 0),
        )
    image_data = BytesIO()
    cropped.save(image_data, "PNG")
    image_data.seek(0)
    return image_data


def generate_photo(photo: Photo, waypoint: Waypoint, meters_across: float, zoom_level: int):
    imagery = GoogleTiles(style="satellite")
    fig = Figure(figsize=(10, 10))
    ax = fig.add_subplot(projection=imagery.crs)
    ax.add_image(imagery, zoom_level)
    ax.set_aspect("auto")
    ax.plot(photo.longitude, photo.latitude, transform=PSEUDO_MERCATOR_SPHERE)
    proj = PSEUDO_MERCATOR_SPHERE
    utm = utm_from_lat_lon(photo.latitude, photo.longitude)
    centre_x, centre_y = utm.transform_point(photo.longitude, photo.latitude, proj)
    range = meters_across / 2
    x0, y0 = proj.transform_point(centre_x - range, centre_y - range, utm)
    x1, y1 = proj.transform_point(centre_x + range, centre_y + range, utm)
    extent = [x0, x1, y0, y1]
    ax.set_extent(extent, crs=PSEUDO_MERCATOR_SPHERE)
    figdata = BytesIO()
    fig.savefig(figdata, format="png", dpi=200, transparent=True)
    fig.clear()
    figdata.seek(0)
    img = Image.open(figdata, formats=["PNG"])
    bearing = waypoint.bearing_next if waypoint.bearing_next is not None else 0
    img2 = img.rotate(bearing)
    width, height = img2.size
    overlap = 500
    left = overlap
    right = width - overlap
    new_width = right - left
    aspect = 16 / 13
    vertical_centre = height / 2
    vertical = new_width / (2 * aspect)
    top = int(vertical_centre - vertical)
    bottom = int(vertical_centre + vertical)
    cropped = img2.crop((left, top, right, bottom))
    # Nothing is printed on the picture: the photo's name could give away where it is in the route (the flight order
    # numbers the observation photos by their place instead)
    temporary_file = NamedTemporaryFile(suffix=".png", delete=False)
    cropped.save(temporary_file, "PNG")
    temporary_file.seek(0)
    return temporary_file


def get_turning_point_image(
    waypoints: List, index: int, meters_across: float, zoom_level: int, is_unknown_leg: bool = False
) -> NamedTemporaryFile:
    turning_point = generate_turning_point_image(
        waypoints, index, meters_across, zoom_level, is_unknown_leg=is_unknown_leg
    )
    temporary_file = NamedTemporaryFile(suffix=".png", delete=False)
    temporary_file.write(turning_point.read())
    temporary_file.seek(0)
    return temporary_file


def _gallery_columns(flight_order_configuration: FlightOrderConfiguration) -> Tuple[int, int]:
    if flight_order_configuration.document_size == A3:
        return 3, 4
    return 2, 3


def _typst_gallery_pages(cells: List[Tuple[str, Optional[str]]], cols: int, rows: int, header_prefix: str) -> str:
    """Renders `cells` (image path, caption-or-None) as a series of pagebroken gallery
    pages of `cols` columns each, headed "{header_prefix} N/M"."""
    if not cells:
        return ""
    images_per_page = cols * rows
    number_of_images = len(cells)
    number_of_pages = -(-number_of_images // images_per_page)
    pages = []
    for page_index, start in enumerate(range(0, number_of_images, images_per_page), start=1):
        page_cells = cells[start : start + images_per_page]
        heading = f"{header_prefix} {page_index}/{number_of_pages}"
        cell_snippets = []
        for path, caption in page_cells:
            if caption is not None:
                cell_snippets.append(
                    f"[#figure(image({_typst_string(path)}, width: 100%), caption: {_typst_string(caption)}, numbering: none)]"
                )
            else:
                cell_snippets.append(f"[#image({_typst_string(path)}, width: 100%)]")
        grid_body = ",\n    ".join(cell_snippets)
        pages.append(
            f"#pagebreak()\n"
            f"= #({_typst_string(heading)})\n"
            f"#grid(columns: {cols}, column-gutter: 4%, row-gutter: 12pt,\n    {grid_body}\n)"
        )
    return "\n".join(pages)


def _turning_point_gallery_cells(
    contestant, flight_order_configuration: FlightOrderConfiguration, waypoints: List[Waypoint]
) -> List[Tuple[str, Optional[str]]]:
    render_waypoints = [wp for wp in waypoints if wp.type not in (SECRETPOINT, DUMMY, UNKNOWN_LEG)]
    uploaded_photos = _uploaded_photos(contestant.navigation_task)
    cells = []
    for wp in render_waypoints:
        image_file = _waypoint_image(waypoints, waypoints.index(wp), flight_order_configuration, uploaded_photos)
        cells.append((image_file.name, wp.name))
    return cells


def _waypoint_image(
    waypoints: List[Waypoint],
    index: int,
    flight_order_configuration: FlightOrderConfiguration,
    uploaded_photos: dict[str, Photo],
) -> NamedTemporaryFile:
    """A route waypoint's picture: the organiser's own (photo management), or else one generated from satellite
    images with the route drawn on it"""
    if photo := uploaded_photos.get(waypoints[index].name):
        return get_uploaded_photo_image(photo)
    return get_turning_point_image(
        waypoints,
        index,
        flight_order_configuration.turning_point_photos_meters_across,
        flight_order_configuration.turning_point_photos_zoom_level,
    )


def _uploaded_photos(navigation_task) -> dict[str, Photo]:
    """The organisers' own pictures (photo management), by name: the flight order uses them instead of generating
    satellite images"""
    return {photo.name: photo for photo in Photo.objects.filter(route=navigation_task.route, uploaded=True) if photo.file}


def get_uploaded_photo_image(photo: Photo, course: Optional[float] = None) -> NamedTemporaryFile:
    """
    The organiser's own picture, upright (as the camera held it), with the course printed on it as on a generated
    unknown-leg picture when one is given
    """
    with open(_resolve_photo_filename(photo), "rb") as source:
        image = Image.open(source)
        image = ImageOps.exif_transpose(image).convert("RGB")
    if course is None:
        temporary_file = NamedTemporaryFile(suffix=".png", delete=False)
        image.save(temporary_file, "PNG")
        temporary_file.seek(0)
        return temporary_file
    draw = ImageDraw.Draw(image)
    # As large relative to the picture as on a generated image (100 px on 1000), outlined to stay readable on a photo
    size = max(24, image.width // 10)
    font = ImageFont.truetype("/src/fonts/OpenSans-Bold.ttf", size)
    draw.text(
        (size // 10, size // 10),
        f"{int(round(course))}",
        font=font,
        fill=(255, 0, 0),
        stroke_width=max(2, size // 20),
        stroke_fill=(255, 255, 255),
    )
    temporary_file = NamedTemporaryFile(suffix=".png", delete=False)
    image.save(temporary_file, "PNG")
    temporary_file.seek(0)
    return temporary_file


def _unknown_leg_gallery_cells(
    contestant, flight_order_configuration: FlightOrderConfiguration, waypoints: List[Waypoint]
) -> List[Tuple[str, Optional[str]]]:
    payload = getattr(getattr(contestant, "contestanttaskconfiguration", None), "compiled_effective_route_payload", {}) or {}
    compiled_unknown_leg_names = {item for item in payload.get("unknown_leg_names", []) if item}
    render_waypoints = [
        waypoint for waypoint in waypoints if waypoint.type == UNKNOWN_LEG or waypoint.name in compiled_unknown_leg_names
    ]
    if not render_waypoints:
        render_waypoints = [waypoint for waypoint in waypoints if waypoint.name in compiled_unknown_leg_names]
    render_waypoints = render_waypoints + _build_decoy_photo_waypoints(contestant.navigation_task)
    random.shuffle(render_waypoints)
    meters_across = flight_order_configuration.unknown_leg_photos_meters_across
    zoom_level = flight_order_configuration.unknown_leg_photos_zoom_level
    uploaded_photos = _uploaded_photos(contestant.navigation_task)
    cells = []
    for wp in render_waypoints:
        if photo := uploaded_photos.get(wp.name):
            # The same course as a generated image prints (generate_turning_point_image)
            cells.append((get_uploaded_photo_image(photo, wp.bearing_next).name, None))
            continue
        # is_unknown_leg rendering never draws the prev/next track lines (see
        # generate_turning_point_image), so unlike the turning-point gallery this
        # doesn't need the full declared route as index context - the shuffled
        # render_waypoints list (including decoys, which aren't part of the route
        # at all) is its own base, matching the pre-Typst renderer.
        image_file = get_turning_point_image(
            render_waypoints,
            render_waypoints.index(wp),
            meters_across,
            zoom_level,
            is_unknown_leg=True,
        )
        cells.append((image_file.name, None))
    return cells


def _resolve_photo_filename(photo: Photo) -> str:
    if not photo.file:
        raise ValueError("Photo has no file attached")
    try:
        return photo.file.path
    except NotImplementedError:
        with default_storage.open(photo.file.name, "rb") as src:
            suffix = os.path.splitext(photo.file.name)[1] or ".img"
            with NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                tmp.write(src.read())
                return tmp.name


def _compiled_observation_photos(contestant, flight_order_configuration: FlightOrderConfiguration) -> list:
    """
    Turnpoint-hunt style CIMA tasks may score observation photos that exist only
    as compiled targets (coordinates + a target waypoint name), with no real
    `Photo` row. Synthesise stand-in objects (matching the small `.name`,
    `.latitude`, `.longitude`, `.file`, `.leg` surface the gallery needs) from
    the compiled payload so those still appear in the flight order.
    """
    if not hasattr(contestant, "contestanttaskconfiguration") or not contestant.contestanttaskconfiguration.is_valid:
        return []
    payload = contestant.contestanttaskconfiguration.compiled_effective_route_payload or {}
    compiled_photos = payload.get("observation_photos", []) or []
    if not compiled_photos:
        return []

    fallback_waypoints = get_effective_route_waypoints(
        contestant.navigation_task,
        contestant=contestant,
        include_contestant_declarations=bool(flight_order_configuration.map_include_contestant_declarations),
    )
    fallback_waypoint = fallback_waypoints[0] if fallback_waypoints else None
    fallback_waypoint_by_name = {
        getattr(item, "name", None): item for item in fallback_waypoints if getattr(item, "name", None)
    }
    synthesised = []
    for item in compiled_photos:
        coordinates = item.get("coordinates") or []
        target_name = item.get("target_name") or item.get("name")
        photo_waypoint = fallback_waypoint_by_name.get(target_name) or fallback_waypoint
        if len(coordinates) != 2 or photo_waypoint is None:
            continue
        lon, lat = coordinates
        synthesised.append(
            SimpleNamespace(
                name=item.get("name") or item.get("target_name") or "Photo",
                latitude=lat,
                longitude=lon,
                file=None,
                leg=photo_waypoint,
            )
        )
    return synthesised


def _route_photos(contestant) -> list:
    """
    The photos for the "Photos" pages: the route's observation photos. The Photo table also holds the photos of the
    route's waypoints, which belong on the turning point pages in flight order, not mixed in here, and the decoys,
    which only go among the unknown-leg photos. A route without editable-route features cannot tell the waypoint
    photos apart and keeps all but the decoys.
    """
    navigation_task = contestant.navigation_task
    if navigation_task.editable_route is None:
        return list(navigation_task.route.photo_set.filter(is_decoy=False))
    # The ones the crew is to mark (what the app offers): also fewer than the route has when the declaration says so
    return get_contestant_observation_photos(contestant)


def _photo_gallery_cells(
    contestant, flight_order_configuration: FlightOrderConfiguration
) -> List[Tuple[str, Optional[str]]]:
    photos = _route_photos(contestant)
    if not photos:
        photos = _compiled_observation_photos(contestant, flight_order_configuration)
    meters_across = flight_order_configuration.photos_meters_across
    zoom_level = flight_order_configuration.photos_zoom_level
    cells = []
    # Numbered by place, as the app numbers them: a photo's name could give away the order of the route
    for number, photo in enumerate(ordered_observation_photos(contestant, photos), start=1):
        waypoint = photo.leg
        if not waypoint:
            continue
        if photo.file:
            image_filename = _resolve_photo_filename(photo)
        else:
            image_file = generate_photo(photo, waypoint, meters_across, zoom_level)
            image_filename = image_file.name
        cells.append((image_filename, str(number)))
    return cells


def round_seconds_timedelta(stamp: datetime.timedelta) -> datetime.timedelta:
    new_stamp = stamp
    if stamp.microseconds >= 500000:
        new_stamp = stamp + datetime.timedelta(seconds=1)
    return new_stamp - datetime.timedelta(microseconds=new_stamp.microseconds)


def _gate_times_table_rows(contestant: "Contestant", waypoints: List[Waypoint]) -> str:
    rows = []

    def add_row(cells):
        rows.append(", ".join(_typst_string(cell) for cell in cells))

    rows.append("[*Gate*], [*Leg (NM)*], [*Tot (NM)*], [*TT*], [*TH*], [*GS (kt)*], [*Leg time*], [*Gate Time*]")
    rows.append("table.hline()")

    local_time = "-"
    if contestant.navigation_task.route.first_takeoff_gate:
        local_time = contestant.gate_times.get(contestant.navigation_task.route.first_takeoff_gate.name, None)
        if local_time:
            local_time = local_time.astimezone(contestant.navigation_task.contest.time_zone).strftime("%H:%M:%S")
        add_row(["Takeoff gate", "-", "-", "-", "-", "-", "-", local_time])
        rows.append("table.hline()")

    if stored_task_type(contestant.navigation_task).has_unknown_legs:
        # The legs and times of the true route would tell where the unknown legs go: only the starting and finishing
        # points' times are given, the pilot plans the rest.
        for waypoint in waypoints:
            gate_time = contestant.gate_times.get(waypoint.name) if waypoint.type in (STARTINGPOINT, FINISHPOINT) else None
            if gate_time is not None:
                local_time = gate_time.astimezone(contestant.navigation_task.contest.time_zone).strftime("%H:%M:%S")
                add_row([waypoint.name, "-", "-", "-", "-", "-", "-", local_time])
        waypoints = []

    # Contract navigation: MP is T after SP and FP T after MP, whatever the legs' lengths. The gate times of the declared
    # turnpoints between them (not time checks) are those of a constant speed through each half, so the ground speed and
    # heading shown are what that takes, not the contestant's airspeed, and there is no procedure turn time in them.
    contract_navigation = stored_task_type(contestant.navigation_task).gate_times_from_declared_period
    accumulated_distance = 0
    last_record_distance = 0
    previous_waypoint = None
    last_recorded_time = None
    first_line = True
    waypoint: Waypoint
    for waypoint in waypoints:
        if not first_line:
            accumulated_distance += waypoint.distance_previous
        if waypoint.type not in ("secret", "dummy", "ul") or (
            contestant.navigation_task.scorecard.calculator == ANR_CORRIDOR and not waypoint.on_curved_segment
        ):
            bearing = waypoint.bearing_from_previous
            wind_correction_angle = calculate_wind_correction_angle(
                bearing,
                contestant.air_speed,
                contestant.wind_speed,
                contestant.wind_direction,
            )
            wind_bearing = normalise_bearing(bearing - wind_correction_angle)
            ground_speed = calculate_ground_speed(
                bearing,
                contestant.air_speed,
                wind_correction_angle,
                contestant.wind_speed,
                contestant.wind_direction,
            )
            gate_time = contestant.gate_times.get(waypoint.name, None)
            if gate_time is not None:
                local_waypoint_time = gate_time.astimezone(contestant.navigation_task.contest.time_zone)
                distance = accumulated_distance - last_record_distance
                if contract_navigation and last_recorded_time:
                    leg_seconds = (gate_time - last_recorded_time).total_seconds()
                    if leg_seconds > 0:
                        ground_speed = (distance / 1852) / (leg_seconds / 3600)
                        wind_bearing = calculate_heading_for_ground_speed(
                            bearing, ground_speed, contestant.wind_speed, contestant.wind_direction
                        )
                add_row(
                    [
                        waypoint.name,
                        f"{distance / 1852:.2f}" if not first_line else "-",
                        f"{accumulated_distance / 1852:.2f}" if not first_line else "-",
                        f"{bearing:.0f}" if not first_line else "-",
                        f"{wind_bearing:.0f}" if not first_line else "-",
                        f"{ground_speed:.1f}" if not first_line else "-",
                        (
                            str(
                                round_seconds_timedelta(
                                    local_waypoint_time
                                    - last_recorded_time
                                    - (
                                        PROCEDURE_TURN_DURATION
                                        if not contract_navigation
                                        and previous_waypoint is not None
                                        and previous_waypoint.is_procedure_turn
                                        else datetime.timedelta(seconds=0)
                                    )
                                )
                            )
                            if last_recorded_time
                            else "-"
                        ),
                        local_waypoint_time.strftime("%H:%M:%S"),
                    ]
                )
                first_line = False
            last_record_distance = accumulated_distance
            last_recorded_time = gate_time
            previous_waypoint = waypoint

    if contestant.navigation_task.route.first_landing_gate:
        local_time = contestant.gate_times.get(contestant.navigation_task.route.first_landing_gate.name, None)
        if local_time:
            local_time = local_time.astimezone(contestant.navigation_task.contest.time_zone).strftime("%H:%M:%S")
        rows.append("table.hline()")
        add_row(["Landing gate", "-", "-", "-", "-", "-", "-", local_time])

    return ",\n    ".join(rows)


_ROUTE_LESS_POINT_KINDS = {
    CIRCLE_START: "Circle start (SP)",
    CIRCLE_CENTER: "Circle centre (CM)",
    CIRCLE_ENTRY: "Circle entry (X)",
    CIRCLE_EXIT: "Circle exit (WP)",
}


def _local_time_string(contestant: "Contestant", value) -> str:
    if isinstance(value, str):
        try:
            value = datetime.datetime.fromisoformat(value)
        except ValueError:
            return "-"
    if not isinstance(value, datetime.datetime):
        return "-"
    return value.astimezone(contestant.navigation_task.contest.time_zone).strftime("%H:%M:%S")


def _format_points(value) -> str:
    if value is None:
        return "-"
    return f"{float(value):g}"


def _turnpoint_hunt_points_table(contestant: "Contestant", waypoints: List[Waypoint]) -> Tuple[int, str, List[str]]:
    """
    The compulsory points and the targets of a turnpoint hunt (2.A6, 2.B2), which has no route: the pilot's declared
    sequence with its legs, the declared time of each compulsory point and what each point is worth, then every point the
    sequence leaves out. Only the compulsory points have a time the pilot is scored on: the targets' times are not shown.
    Returns the number of columns, the table rows and the notes to print under the table.
    """
    navigation_task = contestant.navigation_task
    task_type = stored_task_type(navigation_task)
    config = getattr(contestant, "contestanttaskconfiguration", None)
    payload = (config.compiled_effective_route_payload if config is not None else None) or {}
    cima_config = CimaScoringConfig.from_scorecard(navigation_task.scorecard)
    compulsory_names = [name for name in payload.get("compulsory_point_names") or [] if isinstance(name, str)]
    if not compulsory_names and navigation_task.editable_route is not None:
        compulsory_names = [
            feature.get("properties", {}).get("name")
            for feature in navigation_task.editable_route.get_features_type("known_time_gate")
            if feature.get("properties", {}).get("name")
        ]
    compulsory_times = payload.get("compulsory_point_times") or {}
    target_values = {
        item.get("name"): item.get("score_value") for item in payload.get("free_targets") or [] if item.get("name")
    }
    if not target_values and navigation_task.editable_route is not None:
        for feature in navigation_task.editable_route.get_catalogue_turnpoints():
            properties = feature.get("properties", {})
            if properties.get("name"):
                score_value = properties.get("scoreValue")
                target_values[properties["name"]] = float(score_value) if score_value not in (None, "") else None
    declared_sequence = [name for name in payload.get("declared_sequence") or [] if isinstance(name, str)]

    rows = []

    def add_row(cells):
        rows.append(", ".join(_typst_string(cell) for cell in cells))

    def kind_and_value(name: str) -> Tuple[str, str, str]:
        if name in compulsory_names:
            declared_time = _local_time_string(contestant, compulsory_times.get(name)) if name in compulsory_times else "-"
            return "Compulsory time gate", _format_points(cima_config.turnpoint_hunt_time_gate_value), declared_time
        return "Target", _format_points(target_values.get(name)), "-"

    rows.append("[*\\#*], [*Point*], [*Kind*], [*Leg (NM)*], [*Tot (NM)*], [*TT*], [*Points*], [*Declared time*]")
    rows.append("table.hline()")
    if navigation_task.route.first_takeoff_gate:
        add_row(["", "Takeoff gate", "-", "-", "-", "-", "-", _local_time_string(contestant, contestant.takeoff_time)])
        rows.append("table.hline()")

    listed = set()
    waypoints_by_name = {waypoint.name: waypoint for waypoint in waypoints}
    if declared_sequence:
        accumulated_distance = 0.0
        for index, name in enumerate(declared_sequence):
            if name in listed:
                continue
            listed.add(name)
            kind, value, declared_time = kind_and_value(name)
            waypoint = waypoints_by_name.get(name)
            leg = total = track = "-"
            if index > 0 and waypoint is not None and (waypoint.distance_previous or -1) >= 0:
                accumulated_distance += waypoint.distance_previous
                leg = f"{waypoint.distance_previous / 1852:.2f}"
                total = f"{accumulated_distance / 1852:.2f}"
                track = f"{waypoint.bearing_from_previous:.0f}"
            add_row([str(len(listed)), name, kind, leg, total, track, value, declared_time])
    remaining_compulsory = [name for name in compulsory_names if name not in listed]
    remaining_targets = [name for name in target_values if name not in listed]
    if remaining_compulsory or remaining_targets:
        if declared_sequence:
            rows.append("table.hline()")
        for name in remaining_compulsory + remaining_targets:
            kind, value, declared_time = kind_and_value(name)
            add_row(["-", name, kind, "-", "-", "-", value, declared_time])
    if navigation_task.route.first_landing_gate:
        rows.append("table.hline()")
        add_row(["", "Landing gate", "-", "-", "-", "-", "-", "-"])

    notes = []
    if declared_sequence:
        if task_type.free_order_gate_matching:
            notes.append("Your declared sequence is your plan: the points may be flown in any order and every crossing scores.")
        else:
            notes.append("Fly the points in the order of your declared sequence.")
    elif task_type.free_order_gate_matching:
        notes.append("No sequence is declared: the points may be flown in any order and every crossing scores.")
    if cima_config.turnpoint_hunt_sequence_bonus and not task_type.free_order_gate_matching:
        notes.append(
            f"Sequence bonus: {_format_points(cima_config.turnpoint_hunt_sequence_bonus)} points when every point is "
            "flown in exactly the declared sequence."
        )
    if compulsory_names and any(name not in compulsory_times for name in compulsory_names):
        notes.append("A compulsory point without a declared time earns its value without a timing penalty.")
    if payload.get("maximum_task_duration_deadline"):
        notes.append(
            f"Maximum task duration: {payload.get('maximum_task_duration_minutes')} minutes from take-off, until "
            f"{_local_time_string(contestant, payload['maximum_task_duration_deadline'])}."
        )
    if payload.get("fuel_deadline"):
        endurance = (payload.get("fuel_metadata") or {}).get("declared_endurance_minutes")
        notes.append(
            f"Declared fuel endurance: {endurance} minutes. Each gate passed after "
            f"{_local_time_string(contestant, payload['fuel_deadline'])} costs "
            f"{_format_points(cima_config.fuel_deadline_penalty)} points."
        )
    return 8, ",\n    ".join(rows), notes


def _route_less_points_table(contestant: "Contestant", waypoints: List[Waypoint]) -> Tuple[int, str, List[str]]:
    """
    The points of a task without a route (2.A7 circle, 2.B3 duration): what each point is, without legs or gate times,
    which these task types do not score. Returns the number of columns, the table rows (empty when there is nothing to
    list) and the notes to print under the table.
    """
    navigation_task = contestant.navigation_task
    rows = []

    def add_row(cells):
        rows.append(", ".join(_typst_string(cell) for cell in cells))

    if navigation_task.route.first_takeoff_gate:
        add_row(["Takeoff gate", "Take-off", _local_time_string(contestant, contestant.takeoff_time)])
    for waypoint in waypoints:
        add_row([waypoint.name, _ROUTE_LESS_POINT_KINDS.get(waypoint.type, "Point"), "-"])
    if navigation_task.route.first_landing_gate:
        add_row(["Landing gate", "Landing", "-"])
    if not rows:
        return 3, "", []
    rows.insert(0, "[*Point*], [*Kind*], [*Time*]")
    rows.insert(1, "table.hline()")
    return 3, ",\n    ".join(rows), _circle_notes(navigation_task, waypoints)


def _circle_notes(navigation_task, waypoints: List[Waypoint]) -> List[str]:
    """How the 2.A7 circle is flown, with the radius limits of the scorecard; nothing for another task type."""
    if not any(waypoint.type == CIRCLE_CENTER for waypoint in waypoints):
        return []
    config = CimaScoringConfig.from_scorecard(navigation_task.scorecard)
    return [
        "Fly in a straight line over SP and CM and bank left. The first 180 degrees are not scored; the scored circle "
        "starts when you cross the entry line through CM and X and ends when you cross it again after 360 degrees. "
        "Then leave towards WP.",
        f"Keep the scored circle between {config.circle_radius_min_m:g} m and {config.circle_radius_max_m:g} m from CM "
        "(the rings on the map).",
    ]


def generate_flight_orders(contestant: "Contestant") -> bytes:
    flight_order_configuration: FlightOrderConfiguration = contestant.navigation_task.flightorderconfiguration
    task_type = stored_task_type(contestant.navigation_task)
    # A task without a route (turnpoint hunt, circle, duration) has no starting point, and so no starting point time.
    starting_point_time_local = contestant.starting_point_time_local
    starting_point_time_string = starting_point_time_local.strftime("%H:%M:%S") if starting_point_time_local else None
    flight_date_string = (starting_point_time_local or contestant.takeoff_time_local).strftime("%Y-%m-%d")
    tracking_start_time_string = f"{contestant.tracker_start_time_local.strftime('%H:%M:%S')}"
    finish_tracking_time = f"{contestant.finished_by_time_local.strftime('%H:%M:%S')}"
    facebook_share_url = "https://www.facebook.com/sharer/sharer.php?u="
    url = facebook_share_url + "https://app.airsports.no" + contestant.navigation_task.tracking_link
    qr = qr_code_image(url, "static/img/facebook_logo.png")
    qr_file = NamedTemporaryFile(suffix=".png")
    qr.save(qr_file)
    qr_file.seek(0)

    # The adaptive start sets the start time from the crossing of the starting line: a task without a starting point has
    # none, so its departure is the time the tracking window opens.
    adaptive_with_starting_point = contestant.adaptive_start and starting_point_time_string is not None
    starting_point_text = starting_point_time_string
    if adaptive_with_starting_point:
        starting_point_text = f"After {tracking_start_time_string}"
    if not contestant.adaptive_start:
        departure_text = contestant.takeoff_time_local.strftime("%H:%M:%S")
    elif adaptive_with_starting_point:
        departure_text = "Adaptive"
    else:
        departure_text = f"After {tracking_start_time_string}"
    starting_point_row = (
        f"[*Start Point:*], [#({_typst_string(starting_point_text)})]," if starting_point_text is not None else ""
    )

    if contestant.navigation_task.contest.logo:
        logo_url = f"{MEDIA_ROOT_URL}{contestant.navigation_task.contest.logo}"
        logo = f"/tmp/{contestant.navigation_task.contest.logo}"
        try:
            urllib.request.urlretrieve(logo_url, logo)
            lower_logo = logo.lower()
            if not (
                lower_logo.endswith(".png")
                or lower_logo.endswith(".jpg")
                or lower_logo.endswith(".jpeg")
                or lower_logo.endswith(".pdf")
            ):
                img = Image.open(logo)
                logo = logo.rsplit(".", 1)[0] + ".png"
                img.save(logo)
        except:
            logo = "/src/static/img/airsports_no_text.png"
    else:
        logo = "/src/static/img/airsports_no_text.png"

    is_a3 = flight_order_configuration.document_size == A3
    base_font_size = "12pt" if is_a3 else "11pt"
    paper = "a3" if is_a3 else "a4"

    header_footer = _typst_header_footer()
    map_footer = _typst_map_footer(flight_order_configuration)

    waypoints = get_flight_order_visual_waypoints(
        contestant,
        include_contestant_declarations=bool(flight_order_configuration.map_include_contestant_declarations),
    )
    uploaded_photos = _uploaded_photos(contestant.navigation_task)
    # Only a route has a starting and a finish point: the points of a task without one are listed in the points table
    # (and their pictures on the turning point pages).
    start_and_finish_images = ""
    if task_type.has_backbone and waypoints:
        starting_point_image_file = _waypoint_image(waypoints, 0, flight_order_configuration, uploaded_photos)
        finish_point_image_file = _waypoint_image(
            waypoints, len(waypoints) - 1, flight_order_configuration, uploaded_photos
        )
        start_and_finish_images = (
            "#v(10pt)\n#grid(columns: (45%, 45%), column-gutter: 10%,\n"
            f"  [#figure(image({_typst_string(starting_point_image_file.name)}, width: 100%), caption: [Starting point], numbering: none)],\n"
            f"  [#figure(image({_typst_string(finish_point_image_file.name)}, width: 100%), caption: [Finish point], numbering: none)],\n"
            ")"
        )

    # A configuration too heavy for this route gets a slightly coarser map rather than no flight order at all
    map_plot_kwargs = build_flight_order_map_plot_kwargs(
        contestant.navigation_task,
        flight_order_configuration,
        contestant=contestant,
    )
    map_image, _ = plot_route_within_memory_limit(
        contestant.navigation_task,
        flight_order_configuration.document_size,
        map_plot_kwargs.pop("zoom_level"),
        **map_plot_kwargs,
    )
    mapimage_file = NamedTemporaryFile(suffix=".png")
    mapimage_file.write(map_image.read())
    mapimage_file.seek(0)
    # Must match the page's own declared margin exactly (see "#set page(... margin: ..."
    # below): left+right = 10mm+10mm = 20mm, but top+bottom = 10mm+15mm = 25mm - these used
    # to both subtract a flat 20mm, so the map image (placed at this exact height/width, with
    # no auto-fit shrink) was 5mm taller than its actual vertical content box and overflowed
    # 2.5mm into each of the top/bottom margins (confirmed: measured 7.5mm/12.5mm instead of
    # the intended 10mm/15mm).
    map_width = flight_order_configuration.page_width_mm - 20
    map_height = flight_order_configuration.page_height_mm - 25

    adaptive_start_note = ""
    if adaptive_with_starting_point:
        adaptive_start_note = (
            "#v(10pt)\n#emph[Adaptive Start: Your start time is set to the nearest whole minute you cross the "
            "starting gate line (within +/- 1 hour).]"
        )

    # In the briefing table, not after the last line of the first page: a first page filled by the rules (a task without
    # a route has no point images to end it) pushed that line alone onto an otherwise empty second page.
    generated_at = (
        datetime.datetime.now().astimezone(contestant.navigation_task.contest.time_zone).strftime("%Y-%m-%d %H:%M:%S %Z")
    )

    points_notes: List[str] = []
    if task_type.has_backbone:
        points_heading = "Turning points and time gates"
        points_columns, points_rows = 8, _gate_times_table_rows(contestant, waypoints)
    elif task_type.scores_turnpoint_hunt_targets:
        points_heading = "Compulsory points and targets"
        points_columns, points_rows, points_notes = _turnpoint_hunt_points_table(contestant, waypoints)
    else:
        points_heading = "Points"
        points_columns, points_rows, points_notes = _route_less_points_table(contestant, waypoints)
    points_page = ""
    if points_rows:
        notes = "".join(f"\n#v(4pt)\n#({_typst_string(note)})" for note in points_notes)
        points_page = (
            f"#pagebreak()\n= #({_typst_string(points_heading)})\n"
            f"#text(size: {'14pt' if is_a3 else '12pt'})[\n"
            f"#table(\n  columns: {points_columns},\n  stroke: none,\n  inset: (x: 4pt, y: 4pt),\n  {points_rows}\n)\n"
            f"{notes}\n]"
        )

    cols, rows = _gallery_columns(flight_order_configuration)
    turning_point_pages = ""
    if flight_order_configuration.include_turning_point_images:
        turning_point_pages = _typst_gallery_pages(
            _turning_point_gallery_cells(contestant, flight_order_configuration, waypoints),
            cols,
            rows,
            "Turning point and time gate images",
        )

    unknown_leg_pages = ""
    if any(waypoint.type == UNKNOWN_LEG for waypoint in waypoints):
        unknown_leg_pages = _typst_gallery_pages(
            _unknown_leg_gallery_cells(contestant, flight_order_configuration, waypoints),
            cols,
            rows,
            "Unknown legs images",
        )

    photo_pages = ""
    if _route_photos(contestant) or _compiled_observation_photos(contestant, flight_order_configuration):
        photo_pages = _typst_gallery_pages(
            _photo_gallery_cells(contestant, flight_order_configuration),
            cols,
            rows,
            "Photos",
        )

    source = f"""
#set page(paper: {_typst_string(paper)}, margin: (left: 10mm, right: 10mm, top: 10mm, bottom: 15mm), footer: {header_footer})
#set text(size: {base_font_size})
#set par(first-line-indent: 0pt)

#align(center)[
  #text(size: 18pt)[Welcome to] \\
  #v(7pt)
  #text(size: 28pt, weight: "bold")[#({_typst_string(contestant.navigation_task.contest.name)})] \\
  #v(5pt)
  #text(size: 18pt, fill: red, weight: "bold")[#({_typst_string(contestant.navigation_task.name)})]
]

#v(10pt)

#grid(columns: (58%, 30%), column-gutter: 4%,
  [
    #block(fill: blue.lighten(90%), stroke: blue.darken(25%), radius: 4pt, inset: 10pt, width: 100%)[
      #text(weight: "bold", size: 14pt)[Flight Briefing]
      #v(6pt)
      #table(
        columns: (auto, 1fr),
        stroke: none,
        inset: (x: 0pt, y: 4pt),
        [*Contestant:*], [#({_typst_string(str(contestant))})],
        [*Task Type:*], [#({_typst_string(task_type_display_name(contestant.navigation_task))})],
        [*Date:*], [#({_typst_string(flight_date_string)})],
        [*Airspeed:*], [#({_typst_string("{:.0f}".format(contestant.air_speed) + " knots")})],
        [*Wind:*], [#({_typst_string("{:03.0f}".format(contestant.wind_direction) + "@" + "{:.0f}".format(contestant.wind_speed))})],
        [*Departure:*], [#({_typst_string(departure_text)})],
        {starting_point_row}
        [*Finish By:*], [#({_typst_string(finish_tracking_time)})],
        [*Generated:*], [#text(size: 9pt)[#({_typst_string(generated_at)})]],
      )
    ]
  ],
  [
    #align(center)[
      #image({_typst_string(qr_file.name)}, width: 90%)
      #v(5pt)
      #link({_typst_string(url)})[#text(size: 9pt)[Share on Facebook]]
    ]
  ]
)
{adaptive_start_note}

#v(15pt)

#block(fill: red.lighten(90%), stroke: red.darken(25%), radius: 4pt, inset: 10pt, width: 100%, breakable: true)[
  #text(weight: "bold")[Rules \\& Regulations]
  #v(6pt)
  #({_typst_string(_flow_text(contestant.get_formatted_rules_description()))})
]

#v(20pt)
#align(center)[#text(size: 22pt, weight: "bold")[Good Luck!]]
{start_and_finish_images}

{points_page}

#pagebreak()
#set page(footer: {map_footer})
#align(center + horizon)[
  #image({_typst_string(mapimage_file.name)}, {("height: " + str(map_height) + "mm") if flight_order_configuration.map_orientation == LANDSCAPE else ("width: " + str(map_width) + "mm")})
]

#set page(footer: {header_footer})
{turning_point_pages}
{unknown_leg_pages}
{photo_pages}
"""

    typ_file = NamedTemporaryFile(suffix=".typ", mode="w", delete=False)
    typ_file.write(source)
    typ_file.close()
    try:
        return typst.compile(typ_file.name, root="/")
    except typst.TypstError:
        logger.exception("Something failed when generating flight order PDF")
        raise


def embed_map_in_pdf(
    paper: Literal["a4paper", "a3paper"],
    map_image: bytes,
    width_mm: float,
    height_mm: float,
    landscape: bool,
) -> bytes:
    paper_size_mm = (297.0, 420.0) if paper == "a3paper" else (210.0, 297.0)

    class _MapFPDF(FPDF):
        def footer(self):
            logo_width = 0.3 * self.epw
            self.set_y(-25)
            self.set_x(self.w - self.r_margin - logo_width)
            self.image("/src/static/img/AirSportsLiveTracking.png", w=logo_width)

    pdf = _MapFPDF(format=paper_size_mm)
    pdf.set_margins(left=10, top=10, right=10)
    pdf.set_auto_page_break(False)
    pdf.add_page()
    map_image_file = BytesIO(map_image)
    if landscape:
        pdf.image(map_image_file, x=10, y=10, h=height_mm)
    else:
        pdf.image(map_image_file, x=10, y=10, w=width_mm)
    return bytes(pdf.output())


def speed_wind_stand_in_contestant(navigation_task, air_speed: float, wind_speed: float, wind_direction: float) -> Contestant:
    """
    An unsaved contestant that is nothing but an air speed and a wind, to make a map as for a real contestant before there
    is one. The adaptive start makes the gate times offsets from the start (minute 0 at the starting point), so the
    map's minute marks and times read the same whenever it is flown.
    """
    now = datetime.datetime.now(datetime.timezone.utc)
    return Contestant(
        navigation_task=navigation_task,
        air_speed=air_speed,
        wind_speed=wind_speed,
        wind_direction=wind_direction,
        adaptive_start=True,
        takeoff_time=now,
        tracker_start_time=now,
        finished_by_time=now + datetime.timedelta(hours=1),
        minutes_to_starting_point=navigation_task.minutes_to_starting_point,
    )


def _compile_typst(source: str) -> bytes:
    typ_file = NamedTemporaryFile(suffix=".typ", mode="w", delete=False)
    try:
        typ_file.write(source)
        typ_file.close()
        return typst.compile(typ_file.name, root="/")
    except typst.TypstError:
        logger.exception("Something failed when generating a PDF")
        raise
    finally:
        os.remove(typ_file.name)


def generate_speed_maps_pdf(
    navigation_task, air_speeds: List[float], wind_speed: float, wind_direction: float
) -> Tuple[bytes, Optional[str]]:
    """
    One PDF with the flight order's map (as the task's flight order configuration makes it, with the minute marks and
    headings) for each of the air speeds, all in the same wind, one map to a page, slowest first. For printing the maps in
    advance. Returns the PDF and a warning if a map had to be made with a lower zoom level than the configuration says.
    """
    configuration: FlightOrderConfiguration = navigation_task.flightorderconfiguration
    is_a3 = configuration.document_size == A3
    map_width = configuration.page_width_mm - 20
    map_height = configuration.page_height_mm - 25
    image_size = (
        f"height: {map_height}mm" if configuration.map_orientation == LANDSCAPE else f"width: {map_width}mm"
    )
    warning = None
    pages = []
    image_files = []
    for air_speed in sorted(set(air_speeds)):
        contestant = speed_wind_stand_in_contestant(navigation_task, air_speed, wind_speed, wind_direction)
        map_plot_kwargs = build_flight_order_map_plot_kwargs(navigation_task, configuration, contestant=contestant)
        # There is no declaration to draw: this is the task's route
        map_plot_kwargs["include_contestant_declarations"] = False
        map_plot_kwargs["name_contestant_in_title"] = False
        requested_zoom_level = map_plot_kwargs.pop("zoom_level")
        map_image, zoom_level = plot_route_within_memory_limit(
            navigation_task, configuration.document_size, requested_zoom_level, **map_plot_kwargs
        )
        if zoom_level < requested_zoom_level and warning is None:
            warning = (
                f"Zoom level {requested_zoom_level} needs too much memory for this map, so the maps were made with zoom "
                f"level {zoom_level} (or lower). Choose a smaller scale or page size to keep the higher zoom level."
            )
        image_file = NamedTemporaryFile(suffix=".png")
        image_file.write(map_image.read())
        image_file.seek(0)
        image_files.append(image_file)
        pages.append(f"#align(center + horizon)[#image({_typst_string(image_file.name)}, {image_size})]")
    page_setup = (
        f"#set page(paper: {_typst_string('a3' if is_a3 else 'a4')}, "
        f"margin: (left: 10mm, right: 10mm, top: 10mm, bottom: 15mm), footer: {_typst_map_footer(configuration)})"
    )
    source = page_setup + "\n" + "\n#pagebreak()\n".join(pages) + "\n"
    try:
        return _compile_typst(source), warning
    finally:
        for image_file in image_files:
            image_file.close()


def generate_task_images_pdf(navigation_task) -> bytes:
    """
    One PDF with the pictures of the flight order's picture pages that are the same for every contestant: the turning
    point and time gate images, the pictures of the unknown legs (with the decoys mixed in, as in the flight orders) and
    the observation photos, in the order and numbered as in the flight orders.
    """
    configuration: FlightOrderConfiguration = navigation_task.flightorderconfiguration
    is_a3 = configuration.document_size == A3
    contestant = speed_wind_stand_in_contestant(navigation_task, 100, 0, 0)
    # The task's own route, not a declaration of a contestant
    waypoints = get_flight_order_visual_waypoints(contestant, include_contestant_declarations=False)
    cols, rows = _gallery_columns(configuration)
    turning_point_cells = _turning_point_gallery_cells(contestant, configuration, waypoints) if waypoints else []
    unknown_leg_cells = (
        _unknown_leg_gallery_cells(contestant, configuration, waypoints)
        if any(waypoint.type == UNKNOWN_LEG for waypoint in waypoints)
        else []
    )
    photo_cells = _photo_gallery_cells(contestant, configuration) if _route_photos(contestant) else []
    if not turning_point_cells and not unknown_leg_cells and not photo_cells:
        raise ValueError("The task has no turning point images, unknown leg images or observation photos to put in a document.")
    pages = ""
    if turning_point_cells:
        pages += _typst_gallery_pages(
            turning_point_cells, cols, rows, f"{navigation_task.name}: Turning point and time gate images"
        )
    if unknown_leg_cells:
        pages += "\n" + _typst_gallery_pages(
            unknown_leg_cells, cols, rows, f"{navigation_task.name}: Unknown legs images"
        )
    if photo_cells:
        pages += "\n" + _typst_gallery_pages(photo_cells, cols, rows, f"{navigation_task.name}: Photos")
    # The first page starts the document: _typst_gallery_pages breaks to a new page before each one
    pages = pages.strip().removeprefix("#pagebreak()")
    source = f"""
#set page(paper: {_typst_string("a3" if is_a3 else "a4")}, margin: (left: 10mm, right: 10mm, top: 10mm, bottom: 15mm), footer: {_typst_header_footer()})
#set text(size: {"12pt" if is_a3 else "11pt"})
{pages}
"""
    return _compile_typst(source)
