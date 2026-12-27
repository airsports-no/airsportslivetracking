import gc
import io
import itertools
import logging
import sqlite3
import threading
from io import BytesIO


class MemoryEstimationExceededError(ValueError):
    pass


class TileCountLimitExceededError(MemoryEstimationExceededError):
    """
    A single tile mosaic would need more than MAX_TILES_PER_IMAGE tiles. A subclass of MemoryEstimationExceededError, so
    plot_route_within_memory_limit steps the zoom level down for it as well.
    """


def memory_estimation_exceeded_message(estimated_mb, final_image_mb, tiles_mb, threshold_mb, zoom_level) -> str:
    # tiles_mb depends only on zoom level and the route's geographic extent, not DPI or page size
    # - for anything but a small-area task, tile memory (not the final image) is almost always
    # what pushes this over the limit (confirmed against real production Sentry data: the same
    # user hit this 38 times in 26h, always at zoom_level=14, varying DPI/page size). Name zoom
    # level explicitly instead of leaving it implicit in "map size", so the user knows which
    # setting to actually change.
    return (
        f"Estimated memory usage of {estimated_mb:.0f}MB ({final_image_mb:.0f}MB for map + {tiles_mb:.0f}MB for tiles) exceeds the limit of {threshold_mb}MB. "
        f"Please lower the map zoom level (currently {zoom_level}) - this is usually the biggest "
        "lever for tile memory - or reduce the map size, choose a smaller scale, or lower the DPI."
    )


def estimate_memory_usage(figure_width_cm, figure_height_cm, dpi):
    """Estimates memory usage in MB for an RGBA image based on output dimensions and DPI."""
    figure_width_inches = figure_width_cm / 2.54
    figure_height_inches = figure_height_cm / 2.54
    pixels_width = figure_width_inches * dpi
    pixels_height = figure_height_inches * dpi
    bytes_per_pixel = 4  # RGBA
    total_bytes = pixels_width * pixels_height * bytes_per_pixel
    return total_bytes / (1024 * 1024)  # Convert to MB


# Each tile is 256x256 RGBA -> 0.25 MB on the wire, but that drastically underestimates real peak
# memory: cartopy's GoogleWTS.image_for_domain() fetches every tile intersecting the domain at the
# exact requested zoom via a thread pool - holding every decoded tile array in memory simultaneously
# - then _merge_tiles() builds a SINGLE mosaic array spanning the union of all their
# native-resolution coordinates, which matplotlib then resamples/composites onto the figure canvas.
#
# Two fixes already address most of the real underlying cost: TileDownsamplingMixin (below) shrinks
# the mosaic to the output page's own resolution before matplotlib sees it, and requirements.txt
# pins matplotlib below 3.10 to avoid an upstream Figure.savefig() memory regression for large
# imshow() images (~4.2x memory and ~2.5x slower - see
# https://github.com/matplotlib/matplotlib/issues/29434, caused by PR #28061 changing default
# `image.interpolation` and `image.interpolation_stage` to 'auto', which switches downsampled
# images to RGBA-stage antialiasing; if upgrading to matplotlib>=3.10, set
# `matplotlib.rcParams["image.interpolation_stage"] = "data"` and
# `matplotlib.rcParams["image.interpolation"] = "bilinear"` to restore pre-3.10 memory usage).
# Even with both fixes, profiling a real
# production task (A3/300dpi/zoom14/scale=0 "zoom to fit", 792 tiles) that was OOM-crashing
# tracker-celery pods found the naive per-tile estimate (198MB) still ~4.7x under the actual
# measured peak RSS attributable to the tile pipeline (~1026MB) - fetching/merging/downsampling 792
# tiles concurrently and the subsequent PNG encoding at that resolution still carry real overhead
# per tile. This multiplier is calibrated to that measurement (rounded slightly above it) so the
# safety check below still catches configurations like that instead of letting them OOM-kill a
# shared pod.
TILE_MEMORY_OVERHEAD_MULTIPLIER = 5.5

# Raised from 750 after a production investigation (Sentry: one user hit the old threshold 38
# times in 26h, always at zoom_level=14 - the form's max - across routes whose tiles_mb alone
# ranged ~770-1134MB, regardless of DPI/page size). 1500 comfortably covers that range plus the
# 792-tile/A3/300dpi config this module's calibration was originally profiled against (~1092MB
# measured post-fix peak, see test_map_memory_estimation.py) while leaving ~1.5GB of headroom
# under tracker-celery's 3Gi pod memory limit (--concurrency 1, so no concurrent task shares
# that headroom while a map renders).
MEMORY_THRESHOLD_MB = 1500
# Hard backstop, independent of any caller's own estimate: no single tile mosaic (one ax.add_image) may fetch more than
# this many tiles. MEMORY_THRESHOLD_MB already keeps a flight order map at ~1100 tiles, so this never limits a map that
# passes that check; it exists for callers that make no estimate at all. A route thumbnail framed at world extent once
# asked for every zoom 11 tile in the world (~4 million): the Celery worker grew to 10 GB, ignored SIGTERM, and blocked
# every task behind it.
MAX_TILES_PER_IMAGE = 2000
# plot_route_within_memory_limit never goes below this zoom level: the map would be too coarse to
# navigate by, so the configuration has to change (smaller scale or page) instead.
MINIMUM_FALLBACK_ZOOM_LEVEL = 9


def estimate_tile_memory_mb(total_tiles: int) -> float:
    """Estimates peak memory usage in MB for cartopy fetching/compositing `total_tiles` tiles."""
    return total_tiles * 0.25 * TILE_MEMORY_OVERHEAD_MULTIPLIER


def total_tile_count(base_tile_count: int, include_openaip_overlay: bool, provider: str) -> int:
    """
    The OpenAIP overlay (see plot_route's ax.add_image(openaip_overlay, zoom_level)) fetches a
    second GoogleWTS mosaic for the same domain/zoom when enabled - account for its tile cost too,
    unless the base provider already IS openaip (no separate overlay fetch happens in that case).
    """
    if include_openaip_overlay and provider != "openaip":
        return base_tile_count * 2
    return base_tile_count


import math


def deg2num(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0**zoom
    xtile = int(n * ((lon_deg + 180.0) / 360.0))
    ytile = int(n * (1.0 - math.log(math.tan(lat_rad) + (1 / math.cos(lat_rad))) / math.pi) / 2.0)
    return xtile, ytile


import PIL
import requests
import six
import datetime
import os
import sys
import textwrap
from typing import Optional, Tuple, List

from django.db import models
from PIL import Image
from cartopy.io.img_tiles import OSM, GoogleWTS
from cartopy import geodesic
import matplotlib.pyplot as plt
import numpy as np
import cartopy.crs as ccrs
import matplotlib
import matplotlib.colors as mcolors

matplotlib.use("Agg")
from matplotlib import patheffects
import matplotlib.ticker as mticker
from pymbtiles import MBtiles
from shapely.geometry import Polygon

from display.flight_order_and_maps.map_plotter_shared_utilities import (
    MAP_ATTRIBUTIONS,
    BUILTIN_NON_MBTILES_SOURCES,
    resolve_map_source_definition,
    resolve_uploaded_map_from_token,
)
from display.flight_order_and_maps.mbtiles_facade import get_map_details
from display.utilities.coordinate_utilities import (
    calculate_distance_lat_lon,
    calculate_bearing,
    calculate_fractional_distance_point_lat_lon,
    get_heading_difference,
    project_position_lat_lon,
    create_perpendicular_line_at_end_lonlat,
    utm_from_lat_lon,
    bearing_difference,
    normalise_bearing,
)
from display.flight_order_and_maps.map_constants import A3
from display.utilities.cima_scoring_config import CimaScoringConfig
from display.utilities.calculate_gate_times import PROCEDURE_TURN_DURATION
from display.utilities.editable_route_utilities import get_quadratic_bezier_points
from display.utilities.gate_definitions import (
    SECRETPOINT,
    ANR_TP,
    UNKNOWN_LEG,
    DUMMY,
    TURNPOINT,
    STARTINGPOINT,
    FINISHPOINT,
    INTERMEDIARY_STARTINGPOINT,
    INTERMEDIARY_FINISHPOINT,
)
from display.utilities.task_types import AIRSPORTS, AIRSPORT_CHALLENGE, ANR_CORRIDOR, POKER, PRECISION, stored_task_type
from display.utilities.wind_utilities import (
    calculate_ground_speed_combined,
    calculate_wind_correction_angle,
)
from live_tracking_map.settings import MBTILES_SERVER_URL

A4_WIDTH = 21.0
A4_HEIGHT = 29.7
A3_HEIGHT = 42
A3_WIDTH = 29.7

if __name__ == "__main__":
    sys.path.append("../../")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "live_tracking_map.settings")
    import django

    django.setup()

from display.models import (
    Route,
    Contestant,
    NavigationTask,
    EditableRoute,
    Scorecard,
    UserUploadedMap,
)
from display.flight_order_and_maps.effective_route_rendering import get_effective_route_waypoints, get_task_catalogue_targets
from display.utilities.task_type_group_definitions import get_task_type_group, CIMA_TASK_TYPE_GROUP
from display.waypoint import Waypoint

LINEWIDTH = 0.5

# Every tile provider in this file (MyGoogleWTS/GoogleWTS subclasses) sets self.crs =
# ccrs.Mercator.GOOGLE, and tile positions are computed by GoogleWTS.tile_bbox() as pure
# fractional interpolation over that CRS's native extent - never through a PlateCarree
# transform. That fractional math implicitly assumes the "Web/Pseudo-Mercator" convention
# every real XYZ tile provider (OSM, CyclOSM, and any MBTiles chart ever produced) actually
# uses: WGS84 lon/lat treated as if on a perfect sphere, not the true WGS84 ellipsoid. But
# PSEUDO_MERCATOR_SPHERE defaults to the real WGS84 ellipsoid, so any vector data (waypoints,
# corridor polygons, gate lines, gridlines, the UTM scale-fit extent math) plotted with
# transform=PSEUDO_MERCATOR_SPHERE gets projected through a genuine ellipsoid-to-sphere
# conversion that the tiles never go through - a latitude-dependent north/south offset (zero
# at the equator, ~9 NM at 42N) between the vector overlay and the tiles it's drawn on top
# of. Use this sphere-based equivalent everywhere in this file instead, so vector data lines
# up with the tiles the same way every other web map does.
PSEUDO_MERCATOR_SPHERE = ccrs.PlateCarree(globe=ccrs.Globe(ellipse="sphere", semimajor_axis=6378137.0, semiminor_axis=6378137.0))

logger = logging.getLogger(__name__)

TILE_RATE_LIMIT_ABORT_THRESHOLD = 10
# Fraction of a rendered map's tiles that may come back blank (fetch error, rate limit,
# or the background-fetch-aborted short-circuit) before the map is treated as too
# degraded to serve - see MapTileRenderingDegradedError below.
BLANK_TILE_ABORT_FRACTION = 0.1


class MapTileRenderingDegradedError(Exception):
    """Raised when too many of a rendered map's tiles came back blank due to fetch
    failures/rate limiting, instead of silently returning a degraded map that would
    otherwise be stored and emailed as a contestant's competition navigation map."""


def _blank_tile(fill=(250, 250, 250)):
    return Image.fromarray(np.full((256, 256, 3), fill, dtype=np.uint8))


# How far (in seconds) a minute may be from the start or the end of a track and still count as on it: the times of hidden
# gates and curve points are interpolated, so they are a fraction of a second off.
MINUTE_MARK_TOLERANCE_SECONDS = 0.01


def create_minute_lines(
    start: Tuple[float, float],
    finish: Tuple[float, float],
    air_speed: float,
    wind_speed: float,
    wind_direction: float,
    gate_start_time: datetime.datetime,
    route_start_time: datetime.datetime,
    resolution_seconds: int = 60,
    line_width_nm=0.5,
) -> List[
    Tuple[
        Tuple[Tuple[float, float], Tuple[float, float]],
        Tuple[float, float],
        datetime.datetime,
    ]
]:
    """

    :param start:
    :param finish:
    :param air_speed:
    :param wind_speed:
    :param wind_direction:
    :param gate_start_time: The time of the contestant crosses out from the gate (so remember to factor in procedure turns in that time)
    :param route_start_time:
    :param resolution_seconds:
    :param line_width_nm:
    :return:
    """
    bearing = calculate_bearing(start, finish)
    ground_speed = calculate_ground_speed_combined(bearing, air_speed, wind_speed, wind_direction)
    length = calculate_distance_lat_lon(start, finish) / 1852  # NM
    leg_time = length / ground_speed * 3600  # seconds

    def time_to_position(seconds):
        return calculate_fractional_distance_point_lat_lon(start, finish, seconds / leg_time)

    lines = []
    gate_start_elapsed = (gate_start_time - route_start_time).total_seconds()
    time_to_next_line = resolution_seconds - gate_start_elapsed % resolution_seconds
    if time_to_next_line == 0:
        time_to_next_line += resolution_seconds
    while time_to_next_line < leg_time:
        line_position = time_to_position(time_to_next_line)
        lines.append(
            (
                create_perpendicular_line_at_end_lonlat(
                    *reversed(start), *reversed(line_position), line_width_nm * 1852
                ),
                line_position,
                gate_start_time + datetime.timedelta(seconds=time_to_next_line),
            )
        )
        time_to_next_line += resolution_seconds
    return lines


def create_minute_lines_track(
    track: List[Tuple[float, float]],
    air_speed: float,
    wind_speed: float,
    wind_direction: float,
    gate_start_time: datetime.datetime,
    route_start_time: datetime.datetime,
    start_offset: Optional[float] = None,
    end_offset: Optional[float] = None,
    resolution_seconds: int = 60,
    line_width_nm=0.5,
    leg_total_seconds: Optional[float] = None,
    mark_at_start: bool = False,
) -> List[
    Tuple[
        Tuple[Tuple[float, float], Tuple[float, float]],
        Tuple[float, float],
        datetime.datetime,
    ]
]:
    """
    Generates a track that goes through the centre of the route (or corridor if it exists)

    :param end_offset: The distance from the centre of the track to place the minute number near the end of the track. If this is omitted, the start of that is used all the way.
    :param start_offset: The distance from the centre of track to place the minute number (nm). If this is none, line width is used
    :param track: List of positions that represents the path between two gates
    :param air_speed:
    :param wind_speed:
    :param wind_direction:
    :param gate_start_time: The time of the contestant crosses out from the gate (so remember to factor in procedure turns in that time)
    :param route_start_time:
    :param resolution_seconds:
    :param line_width_nm:
    :param leg_total_seconds: The time the track takes (the time between its gates); from the airspeed if omitted
    :param mark_at_start: Draw a mark that falls on the start of the track. A visible gate has its own time instead, but
        a hidden gate or a point of a curved leg has no mark of its own, so the minute sequence goes on through it:
        a mark that falls on it is drawn there (the track before it never draws a mark at its end).
    :return:
    """
    gate_start_elapsed = (gate_start_time - route_start_time).total_seconds()
    remainder = gate_start_elapsed % resolution_seconds
    if mark_at_start and min(remainder, resolution_seconds - remainder) < MINUTE_MARK_TOLERANCE_SECONDS:
        # An interpolated time is a fraction of a second off: the mark is the one at the start
        time_to_next_line = -remainder if remainder < MINUTE_MARK_TOLERANCE_SECONDS else resolution_seconds - remainder
    else:
        time_to_next_line = resolution_seconds - remainder
        # A mark at the start or the end of a track is not drawn (it is the gate's own time, or the next track's)
        if time_to_next_line < MINUTE_MARK_TOLERANCE_SECONDS:
            time_to_next_line += resolution_seconds
    accumulated_time = 0
    lines = []
    total_track_distance_nm = 0.0
    for index in range(0, len(track) - 1):
        total_track_distance_nm += calculate_distance_lat_lon(track[index], track[index + 1]) / 1852
    for index in range(0, len(track) - 1):
        start = track[index]
        finish = track[index + 1]
        bearing = calculate_bearing(start, finish)
        length = calculate_distance_lat_lon(start, finish) / 1852
        if leg_total_seconds is not None and total_track_distance_nm > 0:
            leg_time = leg_total_seconds * length / total_track_distance_nm
        else:
            ground_speed = calculate_ground_speed_combined(bearing, air_speed, wind_speed, wind_direction)
            leg_time = 3600 * length / ground_speed  # seconds
        is_last_segment = index == len(track) - 2
        end = leg_time + accumulated_time - (MINUTE_MARK_TOLERANCE_SECONDS if is_last_segment else 0)
        while time_to_next_line < end:
            internal_leg_time = time_to_next_line - accumulated_time
            fraction = max(internal_leg_time / leg_time, 0.0)
            line_position = calculate_fractional_distance_point_lat_lon(start, finish, fraction)
            minute_mark = create_perpendicular_line_at_end_lonlat(
                *reversed(start), *reversed(line_position), line_width_nm * 1852
            )
            if start_offset is None:
                number_distance = line_width_nm
            elif end_offset is None:
                number_distance = start_offset
            else:
                number_distance = start_offset + (fraction * (end_offset - start_offset))
                if number_distance > 2:
                    number_distance = line_width_nm

            text_position = extend_point_to_the_right(
                bearing,
                (tuple(reversed(minute_mark[0])), tuple(reversed(minute_mark[1]))),
                1852 * number_distance / 2,
            )
            # To the second: an interpolated start time is a fraction of a second off the minute
            timestamp = gate_start_time + datetime.timedelta(seconds=time_to_next_line)
            timestamp = (timestamp + datetime.timedelta(microseconds=500000)).replace(microsecond=0)
            lines.append((minute_mark, text_position, timestamp))
            time_to_next_line += resolution_seconds
        accumulated_time += leg_time
    for line in lines:
        logger.debug(line)
    return lines


def build_effective_route_distance(route_waypoints: List[Waypoint]) -> float:
    total_distance = 0.0
    for index in range(1, len(route_waypoints)):
        total_distance += float(route_waypoints[index].distance_previous or 0.0)
    return total_distance


def get_plot_extent(
    route: Route,
    render_waypoints: Optional[List[Waypoint]] = None,
    task_catalogue_targets: Optional[list[dict]] = None,
) -> tuple[float, float, float, float]:
    """
    Build the plotted extent from the actual rendered geometry rather than only
    the shared persisted route backbone.

    This keeps declaration-aware contestant maps/flight-order maps aligned with
    gate-times/live-map rendering by ensuring contestant-specific effective
    waypoints can expand the plotted bounds. Generic task maps also include
    standalone catalogue/circle targets so authored off-backbone primitives are
    not clipped out of view.
    """
    latitudes = []
    longitudes = []

    for waypoint in list(render_waypoints or route.waypoints):
        latitude = getattr(waypoint, "latitude", None)
        longitude = getattr(waypoint, "longitude", None)
        if latitude is not None and longitude is not None:
            latitudes.append(latitude)
            longitudes.append(longitude)

        gate_line = getattr(waypoint, "gate_line", []) or []
        for point in gate_line:
            if len(point) != 2:
                continue
            latitudes.append(point[0])
            longitudes.append(point[1])

    for prohibited in route.prohibited_set.all():
        latitudes.extend([item[1] for item in prohibited.path])
        longitudes.extend([item[0] for item in prohibited.path])

    for target in task_catalogue_targets or []:
        coordinates = target.get("coordinates") or []
        if len(coordinates) != 2:
            continue
        lon, lat = coordinates
        latitudes.append(lat)
        longitudes.append(lon)
        # A curved leg bows towards its control point and stays within the triangle it makes with the leg's ends
        control = target.get("curve_control") or []
        if len(control) == 2:
            longitudes.append(control[0])
            latitudes.append(control[1])

    if not latitudes or not longitudes:
        # A task without a route and without targets or zones (2.B3 with only its take-off and landing gates)
        for gate in list(route.takeoff_gates or []) + list(route.landing_gates or []):
            for point in getattr(gate, "gate_line", []) or []:
                if len(point) == 2:
                    latitudes.append(point[0])
                    longitudes.append(point[1])
    if not latitudes or not longitudes:
        raise ValueError(f"Route {route.pk} has nothing located to put on a map")

    return min(latitudes), max(latitudes), min(longitudes), max(longitudes)


first = True


class TileDownsamplingMixin:
    """
    Downsamples the merged tile mosaic to roughly the final output's pixel size before handing
    it to matplotlib, instead of letting matplotlib's own resample/composite step in savefig()
    process the full fetched-at-zoom-level resolution.

    Empirically measured (real production task that was OOM-crashing tracker-celery pods, A3/
    300dpi/zoom14/scale=0 "zoom to fit"): the fetched mosaic (8416x6121px) was ~1.7x finer per
    axis than the ~4960x3507px the output page can even display, and matplotlib's own resample
    of that oversized array during savefig() accounted for ~1.8GB of a ~3.3GB peak - entirely
    wasted, since the extra tile resolution isn't visible on the final page. Downsampling here
    first (target_pixel_size includes a 10% linear headroom margin, to stay just above native
    output resolution rather than risk a hair under it) cut peak memory for that task by ~1GB
    with no measurable quality loss.

    target_pixel_size is set by plot_route() on the imagery instance before add_image(); it's
    None outside of a plot_route() render, so a bare imagery instance is unaffected.
    """

    target_pixel_size: Optional[Tuple[int, int]] = None

    def image_for_domain(self, target_domain, target_z):
        # Counting stops one past the limit, so even a world-sized domain is refused straight away.
        tile_count = sum(1 for _ in itertools.islice(self.find_images(target_domain, target_z), MAX_TILES_PER_IMAGE + 1))
        if tile_count > MAX_TILES_PER_IMAGE:
            raise TileCountLimitExceededError(
                f"The map would need more than {MAX_TILES_PER_IMAGE} tiles at zoom level {target_z}. "
                "Please lower the map zoom level or choose a smaller map area."
            )
        img, extent, origin = super().image_for_domain(target_domain, target_z)
        target = self.target_pixel_size
        if target is not None:
            target_width, target_height = target
            source_height, source_width = img.shape[0], img.shape[1]
            # Clamp each axis independently rather than requiring both to be oversized - a
            # narrow-but-tall (or wide-but-short) mosaic is just as wasteful in whichever single
            # axis exceeds the target, and imshow() maps the array onto `extent` regardless of the
            # array's own pixel aspect ratio, so shrinking one axis without the other is safe.
            new_width = min(source_width, target_width)
            new_height = min(source_height, target_height)
            if new_width < source_width or new_height < source_height:
                img = np.array(Image.fromarray(img).resize((new_width, new_height), Image.BILINEAR))
        return img, extent, origin

    def _merge_tiles(self, tiles):
        """
        Streams decoded tiles into a single pre-allocated uint8 mosaic (and downsamples inline via
        PIL if target_pixel_size is smaller) instead of running Cartopy's upstream _merge_tiles(),
        which builds full-size float64 coordinate arrays and holds multiple copies of all decoded
        tiles simultaneously.
        """
        if not tiles:
            raise ValueError("No tiles were found to merge.")
        img0, extent0, _ = tiles[0]
        channels = img0.shape[2] if img0.ndim == 3 else 1
        x_ranges = {}
        y_ranges = {}
        for _, (x0, x1, y0, y1), _ in tiles:
            x_ranges[(x0, x1)] = None
            y_ranges[(y0, y1)] = None
        sorted_x = sorted(x_ranges.keys(), key=lambda pair: pair[0])
        sorted_y = sorted(y_ranges.keys(), key=lambda pair: pair[0])
        x_index = {pair: idx for idx, pair in enumerate(sorted_x)}
        y_index = {pair: idx for idx, pair in enumerate(sorted_y)}
        tile_h, tile_w = img0.shape[0], img0.shape[1]
        total_w = len(sorted_x) * tile_w
        total_h = len(sorted_y) * tile_h
        domain_extent = [sorted_x[0][0], sorted_x[-1][1], sorted_y[0][0], sorted_y[-1][1]]

        mosaic_shape = (total_h, total_w, channels) if channels > 1 else (total_h, total_w)
        mosaic = np.empty(mosaic_shape, dtype=np.uint8)
        while tiles:
            tile_img, (x0, x1, y0, y1), origin = tiles.pop()
            ix = x_index[(x0, x1)] * tile_w
            iy = y_index[(y0, y1)] * tile_h
            tile_arr = np.asarray(tile_img, dtype=np.uint8)
            if origin == "upper":
                tile_arr = tile_arr[::-1]
            mosaic[iy : iy + tile_h, ix : ix + tile_w] = tile_arr
        return mosaic, domain_extent, "lower"


def compute_tile_target_pixel_size(
    figure_width_cm: float, figure_height_cm: float, dpi: int, headroom: float = 1.1
) -> Tuple[int, int]:
    """
    The pixel size TileDownsamplingMixin should downsample fetched tile mosaics to: the output
    page's own pixel dimensions, with a linear headroom margin so a modest amount of panning/
    resampling slack doesn't visibly soften the map.
    """
    width_px = int(figure_width_cm / 2.54 * dpi * headroom)
    height_px = int(figure_height_cm / 2.54 * dpi * headroom)
    return width_px, height_px


class MyGoogleWTS(TileDownsamplingMixin, GoogleWTS):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._tile_fetch_lock = threading.Lock()
        self._tile_rate_limit_errors = 0
        self._background_fetch_aborted = False
        # Tracks how much of the rendered map is real imagery vs a blank fetch-failure
        # placeholder - see check_tile_fetch_health(), called after rendering completes.
        self._tile_fetch_count = 0
        self._blank_tile_count = 0

    def _record_rate_limit_and_should_abort(self) -> bool:
        with self._tile_fetch_lock:
            self._tile_rate_limit_errors += 1
            if self._tile_rate_limit_errors > TILE_RATE_LIMIT_ABORT_THRESHOLD:
                self._background_fetch_aborted = True
            return self._background_fetch_aborted

    def get_image(self, tile):

        if self.cache_path is not None:
            filename = "_".join([str(i) for i in tile]) + ".npy"
            cached_file = self._cache_dir / filename
        else:
            cached_file = None

        with self._tile_fetch_lock:
            self._tile_fetch_count += 1

        if cached_file in self.cache:
            img = np.load(cached_file, allow_pickle=False)
        else:
            is_fallback_tile = False
            if self._background_fetch_aborted:
                with self._tile_fetch_lock:
                    self._blank_tile_count += 1
                img = _blank_tile()
                return img.convert(self.desired_tile_form), self.tileextent(tile), "lower"
            url = self._image_url(tile)
            try:
                headers = {"User-Agent": self.user_agent, "Referer": "https://app.airsports.no/"}
                response = requests.get(url, headers=headers, timeout=5)
                if response.status_code == 429:
                    should_abort = self._record_rate_limit_and_should_abort()
                    logger.warning(
                        "Rate limited fetching tile for url %s (%s/%s)%s",
                        url,
                        self._tile_rate_limit_errors,
                        TILE_RATE_LIMIT_ABORT_THRESHOLD,
                        "; abandoning background rendering" if should_abort else "",
                    )
                    img = _blank_tile()
                    is_fallback_tile = True
                    with self._tile_fetch_lock:
                        self._blank_tile_count += 1
                else:
                    response.raise_for_status()
                    im_data = io.BytesIO(response.content)
                    img = Image.open(im_data)

            except requests.RequestException as err:
                # A single tile failing is expected and recoverable - it's covered by
                # check_tile_fetch_health's blank-tile budget and, since generate_map_async now
                # retries the whole render with a fallback provider on
                # MapTileRenderingDegradedError, a sustained outage no longer needs every failed
                # tile to raise its own Sentry error (a single outage previously produced dozens
                # of near-identical ERROR events, one per tile).
                logger.warning("Failed fetching tile for url %s: %s", url, err)
                if getattr(getattr(err, "response", None), "status_code", None) == 429:
                    self._record_rate_limit_and_should_abort()
                img = _blank_tile()
                is_fallback_tile = True
                with self._tile_fetch_lock:
                    self._blank_tile_count += 1

            img = img.convert(self.desired_tile_form)
            # Never disk-cache a fallback/blank tile: a later get_image() call for the same
            # coordinate would hit the cache branch above and load it as if it were real
            # imagery, incrementing _tile_fetch_count but not _blank_tile_count - silently
            # defeating check_tile_fetch_health's blank-tile detection on any subsequent
            # render that reuses this cache (cache_path is currently never enabled by any
            # caller in this file, so this path is unreachable today, but stays correct if
            # that changes).
            if self.cache_path is not None and not is_fallback_tile:
                np.save(cached_file, img, allow_pickle=False)
                self.cache.add(cached_file)

        return img, self.tileextent(tile), "lower"


def check_tile_fetch_health(imagery) -> None:
    """
    Call after rendering (once cartopy has actually fetched every tile via
    imagery.get_image, i.e. after plt.savefig) - raises MapTileRenderingDegradedError
    if too many tiles came back blank due to fetch failures/rate limiting, so callers
    treat a degraded map as a failure instead of silently storing/emailing it.
    """
    fetch_count = getattr(imagery, "_tile_fetch_count", 0)
    blank_count = getattr(imagery, "_blank_tile_count", 0)
    if fetch_count == 0 or blank_count == 0:
        return
    blank_fraction = blank_count / fetch_count
    if blank_fraction > BLANK_TILE_ABORT_FRACTION:
        raise MapTileRenderingDegradedError(
            f"{blank_count}/{fetch_count} map tiles ({blank_fraction:.0%}) came back blank "
            f"due to fetch failures/rate limiting - refusing to return a degraded map."
        )


class AirsportsOSM(MyGoogleWTS):
    def _image_url(self, tile):
        x, y, z = tile
        return f"https://a.tile.openstreetmap.org/{z}/{x}/{y}.png"


class _ThreadSafeMBtiles(MBtiles):
    """
    pymbtiles.MBtiles opens sqlite3 with Python's default check_same_thread=True, which raises
    sqlite3.ProgrammingError when Cartopy's GoogleWTS.image_for_domain() dispatches get_image()
    across its ThreadPoolExecutor worker threads. Opening the read-only connection with
    check_same_thread=False (serialized by UserUploadedMBTiles._mbtiles_lock) lets worker threads
    reuse the single connection safely.
    """

    def __init__(self, filename):
        if not os.path.exists(filename):
            raise OSError(f"mbtiles not found: {filename}")
        self._db = sqlite3.connect(
            f"file:{filename}?mode=ro",
            uri=True,
            isolation_level=None,
            check_same_thread=False,
        )
        self._cursor = self._db.cursor()


class UserUploadedMBTiles(TileDownsamplingMixin, GoogleWTS):
    def __init__(self, user_uploaded_map: UserUploadedMap, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.mbtiles_file = user_uploaded_map.get_local_file_path()
        self._mbtiles_lock = threading.Lock()
        self._mbtiles_src = None

    def _image_url(self, tile):
        return "something"

    def image_for_domain(self, target_domain, target_z):
        with _ThreadSafeMBtiles(self.mbtiles_file) as src:
            self._mbtiles_src = src
            try:
                return super().image_for_domain(target_domain, target_z)
            finally:
                self._mbtiles_src = None

    def get_image(self, tile):
        global first
        x, y, z = tile
        y = (2**z) - y - 1
        try:
            if self._mbtiles_src is not None:
                with self._mbtiles_lock:
                    data = self._mbtiles_src.read_tile(z=z, x=x, y=y)
            else:
                with MBtiles(self.mbtiles_file) as src:
                    data = src.read_tile(z=z, x=x, y=y)
            try:
                img = Image.open(BytesIO(data))
            except PIL.UnidentifiedImageError:
                img = Image.fromarray(np.full((256, 256, 3), (250, 250, 250), dtype=np.uint8))
        except ValueError:
            img = Image.fromarray(np.full((256, 256, 3), (255, 255, 255), dtype=np.uint8))
        except Exception:
            logger.exception("bad ")
            raise

        img = img.convert(self.desired_tile_form)
        first = False
        return img, self.tileextent(tile), "lower"


class FlightContest(MyGoogleWTS):
    def _image_url(self, tile):
        x, y, z = tile
        y = (2**z) - y - 1
        return f"https://tiles.flightcontest.de/{z}/{x}/{y}.png"

    def get_image(self, tile):
        from urllib.request import urlopen, Request

        with self._tile_fetch_lock:
            self._tile_fetch_count += 1

        if self._background_fetch_aborted:
            with self._tile_fetch_lock:
                self._blank_tile_count += 1
            img = _blank_tile()
            return img.convert(self.desired_tile_form), self.tileextent(tile), "lower"

        url = self._image_url(tile)
        try:
            headers = {"User-Agent": self.user_agent, "Referer": "https://app.airsports.no/"}
            request = Request(url, headers=headers)
            fh = urlopen(request)
            im_data = six.BytesIO(fh.read())
            fh.close()
            img = Image.open(im_data)

        except Exception as err:
            print(err)
            if getattr(err, "code", None) == 429:
                should_abort = self._record_rate_limit_and_should_abort()
                logger.warning(
                    "Rate limited fetching FlightContest tile for url %s (%s/%s)%s",
                    url,
                    self._tile_rate_limit_errors,
                    TILE_RATE_LIMIT_ABORT_THRESHOLD,
                    "; abandoning background rendering" if should_abort else "",
                )
            img = _blank_tile((255, 255, 255))
            with self._tile_fetch_lock:
                self._blank_tile_count += 1

        img = img.convert(self.desired_tile_form)
        return img, self.tileextent(tile), "lower"


class OpenAIP(MyGoogleWTS):
    def _image_url(self, tile):
        x, y, z = tile
        return f"https://api.tiles.openaip.net/api/data/openaip/{z}/{x}/{y}.png?apiKey=3d5d3f82528731731362a23f445951d8"


class MapTilerOutdoor(MyGoogleWTS):
    def _image_url(self, tile):
        x, y, z = tile
        return f"https://api.maptiler.com/maps/outdoor/{z}/{x}/{y}.png?key=YxHsFU6aEqsEULL34uJT"


class CyclOSM(MyGoogleWTS):
    def _image_url(self, tile):
        x, y, z = tile
        return f"https://a.tile-cyclosm.openstreetmap.fr/cyclosm/{z}/{x}/{y}.png"


class LocalMapServer(MyGoogleWTS):
    def __init__(self, map_key: str, **kwargs):
        super().__init__(**kwargs)
        self.map_key = map_key
        details = get_map_details(self.map_key)
        if not details:
            raise requests.RequestException("MBTiles server unavailable or map key missing")
        self.format = details.get("format", "png")

    def _image_url(self, tile):
        x, y, z = tile
        return f"{MBTILES_SERVER_URL}/services/{self.map_key}/tiles/{z}/{x}/{y}.{self.format}"


def set_extent_matching_ground_distance(ax, utm_extent, utm, proj_pc):
    """
    Sets ax's view directly in its own display CRS instead of the more obvious
    ax.set_extent(utm_extent, crs=utm), which would make cartopy reproject the UTM-aligned
    utm_extent rectangle into the axes' display CRS (every tile provider in this file sets
    self.crs = ccrs.Mercator.GOOGLE) to establish the view. A UTM rectangle isn't a rectangle
    once reprojected into Mercator, so the axes ends up displaying measurably more ground
    than intended - worse at higher latitudes - making every rendered map several percent
    more zoomed-out than its configured scale (confirmed: a map configured at 1:250,000
    rendered as 1:262,000 at 60N).

    Converts utm_extent's centre and half-width/half-height into the display CRS's own units
    using the standard Web Mercator local scale factor (1/cos(latitude)), which is exact for
    a conformal projection like this at a single reference latitude - so no reprojection, no
    bounding-box distortion, and the rendered ground distance matches utm_extent exactly
    (confirmed: the same map above now measures 1:249,927 before also fixing scale_bar_y's
    own reference-point lookup below, 1:249,999 after - see that function's docstring).
    """
    x0, x1, y0, y1 = utm_extent
    centre_x_utm = (x0 + x1) / 2
    centre_y_utm = (y0 + y1) / 2
    centre_lon, centre_lat = proj_pc.transform_point(centre_x_utm, centre_y_utm, utm)
    mercator_scale_factor = 1 / math.cos(math.radians(centre_lat))
    centre_display_x, centre_display_y = ax.projection.transform_point(centre_lon, centre_lat, proj_pc)
    half_width_display = (x1 - x0) / 2 * mercator_scale_factor
    half_height_display = (y1 - y0) / 2 * mercator_scale_factor
    ax.set_extent(
        [
            centre_display_x - half_width_display,
            centre_display_x + half_width_display,
            centre_display_y - half_height_display,
            centre_display_y + half_height_display,
        ],
        crs=ax.projection,
    )


def scale_bar_y(
    ax,
    proj,
    location=(0.05, 0.5),
    linewidth=3,
    units="km",
    m_per_unit=1000,
):
    """
    http://stackoverflow.com/a/35705477/1072212
    ax is the axes to draw the scalebar on.
    proj is the projection the axes are in
    location is center of the scalebar in axis coordinates ie. 0.5 is the middle of the plot
    linewidth is the thickness of the scalebar.
    units is the name of the unit
    m_per_unit is the number of meters in a unit

    The bar is always drawn at a fixed 10cm on paper - measured directly from the axes'
    actual rendering transform (ax.transData), not derived from the nominal scale the
    caller requested (formerly a `scale` parameter here, now removed - see below).
    ax.set_extent()'s CRS round-trip (reprojecting a UTM-aligned rectangle into the axes'
    own display CRS, e.g. Mercator) can silently make the axes display several percent more
    ground than the requested scale implies - worse at higher latitudes - so trusting that
    requested scale alone to size a physically-exact bar produced one that measured
    consistently short when printed (confirmed empirically: ~4-6% short on a real
    Nordic-latitude task, in both "fit to page" and fixed-scale modes). Calibrating against
    a known real geodesic distance's actual rendered pixel size sidesteps that distortion
    regardless of its cause, since it reflects what the axes truly renders rather than what
    the extent-setting code assumed it would - hence no scale/length input is needed here at
    all any more, and the printed "1:X" label reflects the measured effective scale, not the
    nominal one.

    The reference point itself is read directly in the axes' own display CRS
    (ax.get_extent(ax.projection), no crs= conversion) and converted to lon/lat with a
    single-point transform - not via ax.get_extent(utm), which would reproject the axes'
    four corners into UTM and take their bounding box. A bounding box of reprojected corners
    isn't the same point-for-point as the original region (the same distortion this whole fix
    is about), so it very slightly biased the reference latitude the geodesic calibration
    below uses - small on its own, but why this function was still measurably off (1:249,927
    instead of 1:250,000 - confirmed on the same real task set_extent_matching_ground_distance
    documents above) even after the main extent fix. Fixed, the residual is ~1:249,999 - the
    remaining ~10ppm is the linear Web Mercator scale-factor approximation itself (exact only
    at a single latitude, and this map spans a small range around it), not a bug.
    """
    x0, x1, y0, y1 = ax.get_extent(ax.projection)
    sbc_x, sbc_y = x0 + (x1 - x0) * location[0], y0 + (y1 - y0) * location[1]
    center_lon, center_lat = proj.transform_point(sbc_x, sbc_y, ax.projection)

    # Sphere matching PSEUDO_MERCATOR_SPHERE exactly, so the geodesic math below is
    # internally consistent with how everything else on this map is projected.
    sphere_geodesic = geodesic.Geodesic(radius=6378137.0, flattening=0.0)

    def _point_at_bearing(distance_metres, bearing_degrees):
        (lon, lat, _) = sphere_geodesic.direct([(center_lon, center_lat)], [bearing_degrees], [distance_metres])[0]
        return lon, lat

    calibration_metres = 10000.0
    north_lon, north_lat = _point_at_bearing(calibration_metres / 2, 0)
    south_lon, south_lat = _point_at_bearing(calibration_metres / 2, 180)
    north_pixels = ax.transData.transform(ax.projection.transform_point(north_lon, north_lat, proj))
    south_pixels = ax.transData.transform(ax.projection.transform_point(south_lon, south_lat, proj))
    calibration_pixels = math.hypot(north_pixels[0] - south_pixels[0], north_pixels[1] - south_pixels[1])
    calibration_cm = (calibration_pixels / ax.figure.dpi) * 2.54
    measured_metres_per_cm = calibration_metres / calibration_cm

    # Size the bar to genuinely measure 10cm on paper, and label it with the scale that
    # measurement actually represents - not the nominal `scale`, which the calibration
    # above may have shown to be inaccurate for this particular map.
    bar_length_metres = measured_metres_per_cm * 10
    effective_scale = measured_metres_per_cm / 10  # same convention as `scale`: 1:effective_scale*1000
    bar_length = bar_length_metres / m_per_unit
    bar_north_lon, bar_north_lat = _point_at_bearing(bar_length_metres / 2, 0)
    bar_south_lon, bar_south_lat = _point_at_bearing(bar_length_metres / 2, 180)
    # buffer for scalebar
    buffer = [patheffects.withStroke(linewidth=5, foreground="w")]
    # Plot the scalebar with buffer
    x, y0 = bar_north_lon, bar_south_lat
    y1 = bar_north_lat
    # Label offset is a fraction of the bar's own real-world length, not a fixed distance:
    # the bar's length in metres varies by orders of magnitude with scale, so a fixed offset
    # (e.g. a constant 400m) looks fine at one scale but overlaps the bar at zoomed-out scales
    # or leaves it floating far away at zoomed-in ones. A fixed fraction keeps the label a
    # visually consistent distance from the bar at any scale.
    label_offset = bar_length_metres * 0.08
    xc, yc = _point_at_bearing(label_offset, 90)
    ax.plot(
        [x, x],
        [y0, y1],
        transform=proj,
        color="k",
        linewidth=linewidth,
        path_effects=buffer,
        solid_capstyle="butt",
    )
    # buffer for text
    buffer = [patheffects.withStroke(linewidth=3, foreground="w")]
    # Plot the scalebar label
    ax.text(
        xc,
        yc,
        # round(), not int()/truncation: the measured effective_scale is already accurate to a
        # small fraction of a percent (see this function's own docstring), so truncating it
        # systematically shows a value up to 999 short of the true nearest-thousand scale
        # (e.g. a genuinely-1:250,000 map measuring 1:249,999.8 displayed as "1:249,999"
        # instead of "1:250,000") - not a precision change, just correct rounding instead of
        # always rounding down.
        "1:{:,d} {:.2f} {} = {:.0f} cm".format(round(effective_scale * 1000), bar_length, units, 10),
        transform=proj,
        horizontalalignment="center",
        verticalalignment="bottom",
        path_effects=buffer,
        zorder=2,
        rotation=-90,
        ha="center",
        va="center",
    )

    # Plot the scalebar without buffer, in case covered by text buffer
    ax.plot(
        [x, x],
        [y0, y1],
        transform=proj,
        color="k",
        linewidth=linewidth,
        zorder=3,
        solid_capstyle="butt",
    )


def inch2cm(inch: float) -> float:
    return inch * 2.54


def cm2inch(cm: float) -> float:
    return cm / 2.54


def calculate_extent(width: float, height: float, centre: Tuple[float, float]):
    left_edge = project_position_lat_lon(centre, 270, width / 2)[1]
    right_edge = project_position_lat_lon(centre, 90, width / 2)[1]
    top_edge = project_position_lat_lon(centre, 0, height / 2)[0]
    bottom_edge = project_position_lat_lon(centre, 180, height / 2)[0]
    return [left_edge, right_edge, bottom_edge, top_edge]


def plot_leg_bearing(
    current_waypoint,
    next_waypoint,
    air_speed,
    wind_speed,
    wind_direction,
    character_offset: int = 4,
    fontsize: int = 14,
    colour: str = "red",
):
    left_of_leg_start = current_waypoint.get_gate_position_left_of_track(True)
    left_of_leg_finish = next_waypoint.get_gate_position_left_of_track(True)
    if calculate_distance_lat_lon(left_of_leg_start, left_of_leg_finish) == 0:
        return

    bearing = current_waypoint.bearing_next
    course_position = calculate_fractional_distance_point_lat_lon(left_of_leg_start, left_of_leg_finish, 0.5)
    course_text = "{:03.0f}".format(normalise_bearing(bearing))
    label = course_text + " " * (len(course_text) + 1)
    # Try to keep it out of the way of the next leg
    # bearing_difference_next = get_heading_difference(next_waypoint.bearing_from_previous, next_waypoint.bearing_next)
    # bearing_difference_previous = get_heading_difference(
    #     current_waypoint.bearing_from_previous, current_waypoint.bearing_next
    # )
    # if bearing_difference_next > 60 or bearing_difference_previous > 60:  # leftSide
    #     label = "" + course_text + " " * len(course_text) + " " * character_offset
    # else:  # Right-sided is preferred
    #     label = "" + " " * len(course_text) + " " * character_offset + course_text
    plt.text(
        course_position[1],
        course_position[0],
        label,
        verticalalignment="center",
        color=colour,
        horizontalalignment="center",
        transform=PSEUDO_MERCATOR_SPHERE,
        fontsize=fontsize,
        rotation=-bearing,
        linespacing=1,
        family="monospace",
    )


def waypoint_bearing(waypoint, index) -> float:
    bearing = waypoint.bearing_from_previous
    if index == 0:
        bearing = waypoint.bearing_next
    return bearing


PROHIBITED_COLOURS = {
    "prohibited": ("red", "darkred", 4),
    "penalty": ("orange", "darkorange", 4),
    "info": ("lightblue", "Lightskyblue", 10),
    "gate": ("blue", "darkblue", 4),
    # Matches the route editor's duration_landing_area colour (#22c55e) - an
    # allowed landing area, not a prohibited/penalty zone, so it should not
    # fall back to the default blue/darkblue used for unrecognised types.
    "duration_landing_area": ("lightgreen", "darkgreen", 10),
}


def plot_prohibited_polygon(
    target_projection, ax, polygon_path, fill_colour: str, line_colour: str, font_size: int, name
):
    if len(polygon_path) < 3:
        return
    line = []
    for element in polygon_path:
        line.append(target_projection.transform_point(*list(element), PSEUDO_MERCATOR_SPHERE))
    polygon = Polygon(line)
    centre = polygon.centroid
    ax.add_geometries(
        [polygon],
        crs=target_projection,
        facecolor=fill_colour,
        alpha=0.4,
        # linewidth=2,
        edgecolor=line_colour,
    )
    plt.text(centre.x, centre.y, name, {"fontsize": font_size}, horizontalalignment="center")


def plot_prohibited_zones(route: Route, target_projection, ax):
    for prohibited in route.prohibited_set.all():
        fill_colour, line_colour, font_size = PROHIBITED_COLOURS.get(prohibited.type, ("blue", "darkblue", 4))
        plot_prohibited_polygon(
            target_projection,
            ax,
            prohibited.path,
            fill_colour,
            line_colour,
            font_size,
            prohibited.name,
        )


def extend_point_to_the_right(
    track_bearing: float,
    line: Tuple[Tuple[float, float], Tuple[float, float]],
    distance: float,
) -> Tuple[float, float]:
    gate_line_bearing = calculate_bearing(*line)
    right = (gate_line_bearing - track_bearing) % 360.0 > 0
    if not right:
        line = reversed(line)
        gate_line_bearing = (gate_line_bearing + 180) % 360
    if distance == 0:
        return line[1]
    return project_position_lat_lon(line[1], gate_line_bearing, distance)


def plot_waypoint_name(
    route: Route,
    waypoint: Waypoint,
    bearing: float,
    annotations: bool,
    waypoints_only: bool,
    contestant: Optional[Contestant],
    line_width: float,
    colour: str,
    character_padding: int = 2,
):
    if waypoint.on_curved_segment:
        return
    waypoint_name = "{}".format(waypoint.name)
    timing = ""
    if contestant is not None and annotations:
        waypoint_time = contestant.gate_times.get(waypoint.name)  # type: datetime.datetime
        if waypoint_time is not None:
            local_waypoint_time = waypoint_time.astimezone(route.navigationtask.contest.time_zone)
            timing = " {}".format(local_waypoint_time.strftime("%M:%S"))

    name_position = []
    timing_position = []
    rotation = -bearing
    logger.debug(f"Waypoint {waypoint.name}")
    if len(waypoint.gate_line):
        timing_position = waypoint.get_gate_position_right_of_track()
        name_position = waypoint.get_gate_position_left_of_track()
        bearing_to_the_right = calculate_bearing(name_position, timing_position)
        rotation = -bearing_to_the_right + 90

    if waypoints_only:
        name_position = []
    if len(timing):
        timing = " " * (0 + len(timing)) + timing
        plt.text(
            timing_position[1] if len(timing_position) else waypoint.longitude,
            timing_position[0] if len(timing_position) else waypoint.latitude,
            timing,
            verticalalignment="center",
            color=colour,
            horizontalalignment="center",
            transform=PSEUDO_MERCATOR_SPHERE,
            fontsize=12,
            rotation=rotation,
            # linespacing=2,
            family="monospace",
            clip_on=True,
        )
    waypoint_name = waypoint_name + " " * ((2 if not waypoints_only else 6) + len(waypoint_name))
    plt.text(
        name_position[1] if len(name_position) else waypoint.longitude,
        name_position[0] if len(name_position) else waypoint.latitude,
        waypoint_name,
        verticalalignment="center",
        color=colour,
        horizontalalignment="center",
        transform=PSEUDO_MERCATOR_SPHERE,
        fontsize=10,
        rotation=rotation,
        # linespacing=2,
        family="monospace",
        clip_on=True,
    )


def plot_unknown_legs_point_name(
    route: Route,
    name: str,
    latitude: float,
    longitude: float,
    contestant: Optional[Contestant],
    annotations: bool,
    colour: str,
):
    """
    Labels a point of the route as an unknown-legs task shows it (backbone and dummy points, never the unknown-leg points).
    Only the starting and finishing points are given a time: the times of the others would give away the true route.
    """
    plt.text(
        longitude,
        latitude,
        name + " " * (2 + len(name)),
        verticalalignment="center",
        color=colour,
        horizontalalignment="center",
        transform=PSEUDO_MERCATOR_SPHERE,
        fontsize=10,
        family="monospace",
        clip_on=True,
    )
    waypoints = route.waypoints
    if contestant is None or not annotations or not waypoints or name not in (waypoints[0].name, waypoints[-1].name):
        return
    waypoint_time = contestant.gate_times.get(name)
    if waypoint_time is None:
        return
    timing = " {}".format(waypoint_time.astimezone(route.navigationtask.contest.time_zone).strftime("%M:%S"))
    plt.text(
        longitude,
        latitude,
        " " * len(timing) + timing,
        verticalalignment="center",
        color=colour,
        horizontalalignment="center",
        transform=PSEUDO_MERCATOR_SPHERE,
        fontsize=12,
        family="monospace",
        clip_on=True,
    )


def lowest_fallback_zoom_level(map_source: str = "osm", user_map_source: Optional[UserUploadedMap] = None, **_kwargs) -> int:
    """
    MINIMUM_FALLBACK_ZOOM_LEVEL, or the lowest zoom level of the map source if that is higher: below it an uploaded map has
    no tiles, so the map would come out blank.
    """
    if user_map_source is None and map_source in BUILTIN_NON_MBTILES_SOURCES:
        return MINIMUM_FALLBACK_ZOOM_LEVEL
    try:
        source_minimum = resolve_map_source_definition(map_source, user_map_source)["min_zoom"] or 0
    except Exception:
        # plot_route falls back to OSM for a source it cannot resolve
        return MINIMUM_FALLBACK_ZOOM_LEVEL
    return max(MINIMUM_FALLBACK_ZOOM_LEVEL, source_minimum)


def plot_route_within_memory_limit(task: NavigationTask, map_size: str, zoom_level: int, **kwargs) -> tuple[BytesIO, int]:
    """
    plot_route, lowering the zoom level one step at a time (not below lowest_fallback_zoom_level) while the map would
    need more memory than MEMORY_THRESHOLD_MB, rather than not making the map at all. Returns the image and the zoom level
    it was made with.
    """
    lowest_zoom_level = lowest_fallback_zoom_level(**kwargs)
    while True:
        try:
            return plot_route(task, map_size, zoom_level=zoom_level, **kwargs), zoom_level
        except MemoryEstimationExceededError:
            if zoom_level <= lowest_zoom_level:
                raise
            logger.warning(f"Map for task {task.pk} at zoom level {zoom_level} needs too much memory, trying {zoom_level - 1}")
            zoom_level -= 1


def highest_zoom_level_within_memory_limit(task: NavigationTask, map_size: str, zoom_level: int, **kwargs) -> Optional[int]:
    """
    The highest zoom level, at most [zoom_level] and not below lowest_fallback_zoom_level, at which the map fits within
    MEMORY_THRESHOLD_MB, or None if it fits at none of them. Only estimates: no map tiles are fetched.
    """
    for candidate in range(zoom_level, lowest_fallback_zoom_level(**kwargs) - 1, -1):
        if plot_route(task, map_size, zoom_level=candidate, estimate_only=True, **kwargs) <= MEMORY_THRESHOLD_MB:
            return candidate
    return None


def get_contrasting_anr_gate_colour(colour: str) -> str:
    """
    Returns a colour that contrasts well with the provided ANR corridor colour.
    If the corridor is reddish, it returns blue. Otherwise it returns red.
    """
    try:
        rgb = mcolors.to_rgb(colour)
        # Distance to red (1, 0, 0)
        dist_to_red = np.sqrt((rgb[0] - 1) ** 2 + rgb[1] ** 2 + rgb[2] ** 2)
        if dist_to_red < 0.6:
            return "blue"
        return "red"
    except Exception:
        return "red"


def plot_anr_corridor_track(
    route: Route,
    contestant: Optional[Contestant],
    annotations,
    line_width: float,
    minute_mark_line_width: float,
    colour: str,
    plot_center_line: bool,
):
    gate_colour = get_contrasting_anr_gate_colour(colour)
    polygon_track = [(item["lat"], item["lng"]) for item in route.corridor_polygon]
    if polygon_track and polygon_track[0] != polygon_track[-1]:
        polygon_track.append(polygon_track[0])
    path = np.array(polygon_track)
    ys, xs = path.T
    plt.plot(xs, ys, transform=PSEUDO_MERCATOR_SPHERE, color=colour, linewidth=line_width)

    center_track = []
    for index, waypoint in enumerate(route.waypoints):
        ys, xs = np.array(waypoint.gate_line).T
        bearing = waypoint_bearing(waypoint, index)

        if waypoint.type not in (SECRETPOINT, ANR_TP) or (
            contestant
            and contestant.navigation_task.scorecard.calculator == ANR_CORRIDOR
            and not waypoint.on_curved_segment
        ):
            plot_waypoint_name(
                route,
                waypoint,
                bearing,
                annotations,
                False,
                contestant,
                line_width,
                gate_colour,
                character_padding=1,
            )
        center_track.append((waypoint.latitude, waypoint.longitude))
        if waypoint.type not in (SECRETPOINT, ANR_TP):
            is_sp_fp = waypoint.type in (STARTINGPOINT, FINISHPOINT)
            plt.plot(
                xs,
                ys,
                transform=PSEUDO_MERCATOR_SPHERE,
                color=gate_colour if is_sp_fp else colour,
                linewidth=line_width * 2 if is_sp_fp else line_width,
            )
        if index < len(route.waypoints) - 1 and annotations and contestant is not None:
            plot_minute_marks(
                waypoint,
                contestant,
                route.waypoints,
                index,
                minute_mark_line_width,
                colour,
                mark_offset=2,
                line_width_nm=0.5,
                adaptive=True,
            )
            maybe_plot_leg_bearing_anr(waypoint, index, route.waypoints, contestant, 2, 12, gate_colour)
    if plot_center_line:
        path = np.array(center_track)
        ys, xs = path.T
        plt.plot(xs, ys, transform=PSEUDO_MERCATOR_SPHERE, color=colour, linewidth=line_width / 2)
    return [path]


def maybe_plot_leg_bearing_anr(
    waypoint: Waypoint,
    index: int,
    track: List[Waypoint],
    contestant: Contestant,
    character_offset: int,
    font_size: int,
    colour: str,
):
    next_index = index + 1
    if next_index >= len(track) or waypoint.on_curved_segment:
        return
    if (
        track[next_index].type not in (UNKNOWN_LEG, DUMMY) and track[next_index].distance_previous / 1852 > 1
    ):  # Distance between waypoints must be more than 1 nautical miles
        plot_leg_bearing(
            waypoint,
            track[next_index],
            contestant.air_speed,
            contestant.wind_speed,
            contestant.wind_direction,
            character_offset,
            font_size,
            colour,
        )


def maybe_plot_leg_bearing(
    waypoint: Waypoint, index: int, track: List[Waypoint], contestant: Contestant, character_offset: int, font_size: int
):
    if waypoint.type != SECRETPOINT and not waypoint.on_curved_segment:
        # Only plot bearing if there is a straight line between one not secret gate and the next
        next_index = index + 1
        accumulated_distance = 0
        while next_index < len(track):
            if (
                abs(
                    bearing_difference(
                        waypoint.bearing_next,
                        track[next_index].bearing_from_previous,
                    )
                )
                > 3
            ):
                break
            accumulated_distance += track[next_index].distance_previous
            if (
                track[next_index].type not in (SECRETPOINT, UNKNOWN_LEG, DUMMY) and accumulated_distance / 1852 > 1
            ):  # Distance between waypoints must be more than 1 nautical miles
                plot_leg_bearing(
                    waypoint,
                    track[next_index],
                    contestant.air_speed,
                    contestant.wind_speed,
                    contestant.wind_direction,
                    character_offset,
                    font_size,
                )
                break
            next_index += 1


# The waypoints the contestant is not given a time for: the hidden gates, and the points of a curved leg (secret points
# as well). The minute marks pass them at the pace of the leg they lie on.
_MINUTE_MARK_UNTIMED_TYPES = (SECRETPOINT, ANR_TP)


def minute_mark_gate_times(gate_times: dict, track: List[Waypoint]) -> dict:
    """
    The time at each waypoint of [track] that the minute marks follow. A waypoint the contestant is given a time for has
    its own gate time, a declared one included. A hidden gate (or a point of a curved leg) between two of them is at the
    time its place on the leg gives, by the distance flown, between the time the leg starts (after a procedure turn) and
    the time it ends. Its own gate time is not used: a declared time replaces only the time of the point it is declared
    for (see KnownCircuitStrategy.update_gate_times), so the hidden gates keep the times the airspeed gives. Marks that
    followed those would change pace at the hidden gate, which gives its place away, and not keep to the declared time.
    A waypoint that is not between two timed ones keeps its own gate time.
    """
    distances = [0.0]
    for previous, current in zip(track, track[1:]):
        distances.append(
            distances[-1]
            + calculate_distance_lat_lon((previous.latitude, previous.longitude), (current.latitude, current.longitude))
        )
    timed = [
        index
        for index, waypoint in enumerate(track)
        if waypoint.type not in _MINUTE_MARK_UNTIMED_TYPES and gate_times.get(waypoint.name) is not None
    ]
    times = {}
    for index, waypoint in enumerate(track):
        before = next((timed_index for timed_index in reversed(timed) if timed_index <= index), None)
        after = next((timed_index for timed_index in timed if timed_index >= index), None)
        if before == index or before is None or after is None:
            if gate_times.get(waypoint.name) is not None:
                times[waypoint.name] = gate_times[waypoint.name]
            continue
        leg_start = gate_times[track[before].name]
        if track[before].is_procedure_turn:
            leg_start += PROCEDURE_TURN_DURATION
        leg_end = gate_times[track[after].name]
        # A procedure turn at a point between the two (a legacy route can have one at a hidden gate) is time not spent
        # flying the leg: the flying is shared by distance, and each turn passed adds its duration
        turns = [k for k in range(before + 1, after) if track[k].is_procedure_turn]
        flying = leg_end - leg_start - PROCEDURE_TURN_DURATION * len(turns)
        span = distances[after] - distances[before]
        fraction = (distances[index] - distances[before]) / span if span > 0 else 0.0
        turns_passed = sum(1 for k in turns if k < index)
        times[waypoint.name] = leg_start + flying * fraction + PROCEDURE_TURN_DURATION * turns_passed
    return times


def plot_minute_marks(
    waypoint: Waypoint,
    contestant: Contestant,
    track: List[Waypoint],
    index,
    line_width: float,
    colour: str,
    mark_offset=1,
    line_width_nm: float = 0.5,
    adaptive: bool = False,
    route_start_time: Optional[datetime.datetime] = None,
    gate_times: Optional[dict] = None,
):

    """

    :param waypoint:
    :param contestant:
    :param track:
    :param index:
    :param line_width:
    :param colour:
    :param mark_offset:
    :param line_width_nm:
    :param adaptive: If true, place the minute mark according to the gate width, otherwise use the static line width
    :param gate_times: The times the marks follow (see minute_mark_gate_times); the contestant's gate times if omitted
    :return:
    """
    if gate_times is None:
        gate_times = contestant.gate_times
    next_waypoint = track[index + 1]
    gate_start_time = gate_times.get(waypoint.name)
    if waypoint.is_procedure_turn and gate_start_time is not None:
        gate_start_time += datetime.timedelta(minutes=1)
    next_gate_time = gate_times.get(next_waypoint.name)
    base_route_start_time = route_start_time if route_start_time is not None else gate_times.get(track[0].name)
    if gate_start_time is None or base_route_start_time is None or next_gate_time is None:
        return
    planned_leg_seconds = max((next_gate_time - gate_start_time).total_seconds(), 0.0)
    first_segments = waypoint.get_centre_track_segments()
    last_segments = track[index + 1].get_centre_track_segments()
    track_points = first_segments[len(first_segments) // 2 :] + last_segments[: (len(last_segments) // 2) + 1]
    # print(f"track_points: {track_points}")
    ys, xs = np.array(track_points).T
    # plt.plot(xs, ys, transform=PSEUDO_MERCATOR_SPHERE, color="green", linewidth=LINEWIDTH)
    minute_lines = create_minute_lines_track(
        track_points,
        contestant.air_speed,
        contestant.wind_speed,
        contestant.wind_direction,
        gate_start_time,
        base_route_start_time,
        line_width_nm=line_width_nm,
        start_offset=waypoint.width if adaptive else line_width_nm,
        end_offset=next_waypoint.width if adaptive else None,
        leg_total_seconds=planned_leg_seconds,
        # The minute sequence goes on through a hidden gate or curve point: it has no time of its own on the map
        mark_at_start=waypoint.type in _MINUTE_MARK_UNTIMED_TYPES,
    )
    for mark_line, text_position, timestamp in minute_lines:
        xs, ys = np.array(mark_line).T  # Already comes in the format lon, lat
        plt.plot(xs, ys, transform=PSEUDO_MERCATOR_SPHERE, color=colour, linewidth=line_width)
        time_format = "%M"
        if timestamp.second != 0:
            time_format = "%M:%S"
        time_string = timestamp.strftime(time_format)
        text = " " * mark_offset + time_string
        plt.text(
            text_position[1],
            text_position[0],
            text,
            verticalalignment="center",
            color=colour,
            horizontalalignment="center",
            transform=PSEUDO_MERCATOR_SPHERE,
            fontsize=8,
            rotation=-waypoint.bearing_next,
            linespacing=2,
            family="monospace",
        )


def plot_precision_track(
    route: Route,
    contestant: Optional[Contestant],
    waypoints_only: bool,
    annotations: bool,
    line_width: float,
    minute_mark_line_width: float,
    colour: str,
    task_type: List[str] = [],
    render_waypoints: Optional[List[Waypoint]] = None,
    task_catalogue_targets: Optional[list[dict]] = None,
    use_circle_markers: bool = False,
):
    if render_waypoints is None:
        render_waypoints = list(route.waypoints)
    tracks = [[]]
    previous_waypoint = None  # type: Optional[Waypoint]
    includes_unknown_legs = any(waypoint.type == "ul" for waypoint in render_waypoints)
    unknown_leg_targets_by_segment = {}
    for target in task_catalogue_targets or []:
        if target.get("kind") == "catalogue_turnpoint" and target.get("segment_name"):
            unknown_leg_targets_by_segment.setdefault(target["segment_name"], []).append(target)
    on_unknown_leg = False
    is_poker = POKER in task_type
    
    for index, waypoint in enumerate(render_waypoints):
        if index < len(render_waypoints) - 1:
            next_waypoint = render_waypoints[index + 1]
        else:
            next_waypoint = None
        if waypoint.type == "ul":
            on_unknown_leg = True
        if waypoint.type in (
            TURNPOINT,
            STARTINGPOINT,
            FINISHPOINT,
            INTERMEDIARY_STARTINGPOINT,
            INTERMEDIARY_FINISHPOINT,
        ):
            on_unknown_leg = False
        if previous_waypoint and previous_waypoint.type in (DUMMY, UNKNOWN_LEG) and waypoint.type != DUMMY:
            tracks.append([])
        if waypoint.type == INTERMEDIARY_STARTINGPOINT:
            tracks.append([])
        if waypoint.type in (
            TURNPOINT,
            STARTINGPOINT,
            FINISHPOINT,
            INTERMEDIARY_STARTINGPOINT,
            INTERMEDIARY_FINISHPOINT,
            SECRETPOINT,
            ANR_TP,
            DUMMY,
            UNKNOWN_LEG,
        ):
            # Do not show unknown leg gates, these are to be considered secret unless followed by a dummy
            if waypoint.type == UNKNOWN_LEG and not unknown_leg_targets_by_segment.get(f"segment_{len(tracks)}"):
                continue
            # Secret checkpoints on unknown legs should not be displayed
            if on_unknown_leg and waypoint.type in (SECRETPOINT, ANR_TP):
                continue
            tracks[-1].append(waypoint)
        previous_waypoint = waypoint
    paths = []
    route_start_time = contestant.gate_times.get(tracks[0][0].name) if contestant is not None and tracks and tracks[0] else None
    for track in tracks:  # type: List[Waypoint]
        line = []
        # The marks keep to the times of the points the contestant is given a time for, declared ones included
        mark_times = minute_mark_gate_times(contestant.gate_times, track) if contestant is not None else None
        for index, waypoint in enumerate(track):  # type: int, Waypoint
            if waypoint.type not in (SECRETPOINT, ANR_TP, UNKNOWN_LEG, DUMMY):
                bearing = waypoint_bearing(waypoint, index)
                
                # Special rendering for Poker Run gates as circular zones
                if is_poker:
                    # Half width in NM
                    radius_nm = waypoint.width / 2
                    
                    circle_points = []
                    for angle in range(0, 360, 10):
                        rad = math.radians(angle)
                        d_lat = (radius_nm / 60.0) * math.cos(rad)
                        d_lon = (radius_nm / (60.0 * math.cos(math.radians(waypoint.latitude)))) * math.sin(rad)
                        circle_points.append((waypoint.latitude + d_lat, waypoint.longitude + d_lon))
                    
                    circle_poly = np.array(circle_points)
                    plt.plot(
                        circle_poly[:, 1],
                        circle_poly[:, 0],
                        transform=PSEUDO_MERCATOR_SPHERE,
                        color=colour,
                        linewidth=line_width,
                        alpha=0.6
                    )
                    plt.fill(
                        circle_poly[:, 1],
                        circle_poly[:, 0],
                        transform=PSEUDO_MERCATOR_SPHERE,
                        color=colour,
                        alpha=0.1
                    )
                
                # CIMA waypoints are always represented as circles rather
                # than the legacy gate-line tick mark.
                elif use_circle_markers:
                    plt.scatter(
                        waypoint.longitude,
                        waypoint.latitude,
                        transform=PSEUDO_MERCATOR_SPHERE,
                        color=colour,
                        s=0.5,
                        edgecolor="none",
                    )
                    plt.plot(
                        waypoint.longitude,
                        waypoint.latitude,
                        transform=PSEUDO_MERCATOR_SPHERE,
                        color=colour,
                        marker="o",
                        markersize=20,
                        fillstyle="none",
                    )

                # Standard gate line rendering
                elif len(waypoint.gate_line):
                    ys, xs = np.array(waypoint.gate_line).T
                    if not waypoints_only:
                        plt.plot(
                            xs,
                            ys,
                            transform=PSEUDO_MERCATOR_SPHERE,
                            color=colour,
                            linewidth=line_width,
                        )
                    else:
                        plt.scatter(
                            waypoint.longitude,
                            waypoint.latitude,
                            transform=PSEUDO_MERCATOR_SPHERE,
                            color=colour,
                            s=0.5,
                            edgecolor="none",
                        )
                        plt.plot(
                            waypoint.longitude,
                            waypoint.latitude,
                            transform=PSEUDO_MERCATOR_SPHERE,
                            color=colour,
                            marker="o",
                            markersize=20,
                            fillstyle="none",
                        )
                
                plot_waypoint_name(
                    route,
                    waypoint,
                    bearing,
                    annotations,
                    waypoints_only,
                    contestant,
                    line_width,
                    "red",
                )
            if contestant is not None:
                if index < len(track) - 1:
                    if annotations:
                        maybe_plot_leg_bearing(waypoint, index, track, contestant, 4, 14)
                        if not includes_unknown_legs:
                            plot_minute_marks(
                                waypoint,
                                contestant,
                                track,
                                index,
                                minute_mark_line_width,
                                colour,
                                route_start_time=route_start_time,
                                gate_times=mark_times,
                            )

            if waypoint.is_procedure_turn and waypoint.type != UNKNOWN_LEG:
                line.extend(waypoint.procedure_turn_points)
            else:
                line.append((waypoint.latitude, waypoint.longitude))
        if len(line):
            path = np.array(line)
            paths.append(path)
            if not waypoints_only:
                ys, xs = path.T
                plt.plot(
                    xs,
                    ys,
                    transform=PSEUDO_MERCATOR_SPHERE,
                    color=colour,
                    linewidth=line_width,
                )
    return paths


def _build_circle_outline(center_lon_lat: tuple[float, float], radius_m: float, samples: int = 72) -> list[tuple[float, float]]:
    center_lon, center_lat = center_lon_lat
    outline = []
    for index in range(samples + 1):
        bearing = (360 / samples) * index
        latitude, longitude = project_position_lat_lon((center_lat, center_lon), bearing, radius_m)
        outline.append((longitude, latitude))
    return outline


def hidden_gate_names_of(targets: Optional[list[dict]]) -> set[str]:
    """The names of the route's hidden (secret) gates, which a navigation map does not show to contestants."""
    return {target.get("name") for target in targets or [] if target.get("kind") == "hidden_gate"}


def without_hidden_gate_markers(targets: list[dict]) -> list[dict]:
    """The targets a navigation map marks and names: the unknown-legs view lists a hidden gate as a point of its segment as well."""
    hidden_gate_names = hidden_gate_names_of(targets)
    return [
        target
        for target in targets
        if not (target.get("kind", "catalogue_turnpoint") == "catalogue_turnpoint" and target.get("name") in hidden_gate_names)
    ]


def unknown_legs_segment_line(ordered_segment_points: list[tuple], curve_by_name: dict, hidden_gate_names: set[str]) -> list:
    """
    The line of one segment of an unknown-legs route on a navigation map, as (latitude, longitude) points, from the
    segment's (name, latitude, longitude, is_unknown_leg_trigger) points. It runs from visible point to visible point:
    a hidden gate on a straight leg is left out, however far from the straight line it lies, so the line neither bends
    to it nor shows where it is. A hidden gate on a curved leg is on the curve, which is drawn through it.
    """
    curve_starts = {tuple(start) for _, start in curve_by_name.values() if start}
    line = []
    for position, (name, lat, lon, _) in enumerate(ordered_segment_points):
        control, start = curve_by_name.get(name, (None, None))
        if name in hidden_gate_names and not control and (lon, lat) not in curve_starts:
            continue
        if control and position > 0 and line:
            # The curve may start at a hidden gate the view leaves out: the line runs there first
            start_point = (start[1], start[0])
            if line[-1] != start_point:
                line.append(start_point)
            line.extend(get_quadratic_bezier_points(start_point, (lat, lon), (control[1], control[0]))[1:-1])
        line.append((lat, lon))
    return line


def plot_unknown_legs_segments(
    route: Route,
    contestant: Optional[Contestant],
    task_catalogue_targets: list[dict],
    waypoints_only: bool,
    annotations: bool,
    line_width: float,
    colour: str,
) -> list:
    """
    Draws the segments of an unknown-legs route as a navigation map shows them, and returns their lines. The hidden gates
    (the targets of kind hidden_gate) are not shown: not marked, not named and not bent to (unknown_legs_segment_line).
    """
    hidden_gate_names = hidden_gate_names_of(task_catalogue_targets)
    new_paths = []
    segment_lookup = {}
    for target in task_catalogue_targets:
        if target.get("kind") == "catalogue_turnpoint" and target.get("segment_name"):
            segment_lookup.setdefault(target["segment_name"], []).append(target)
    for index, segment_targets in sorted(segment_lookup.items()):
        if not segment_targets:
            continue
        ordered_segment_points = []
        curve_by_name = {}
        previous_point_was_branch = False
        for target in segment_targets:
            coordinates = target.get("coordinates")
            if not isinstance(coordinates, list) or len(coordinates) != 2:
                continue
            is_unknown_leg_trigger = bool(target.get("is_unknown_leg_trigger"))
            is_branch_point = bool(target.get("trigger_point_id"))
            if previous_point_was_branch and not is_branch_point:
                break
            ordered_segment_points.append(
                (
                    target.get("name") or "",
                    coordinates[1],
                    coordinates[0],
                    is_unknown_leg_trigger,
                )
            )
            if target.get("curve_control") and target.get("curve_start"):
                curve_by_name[target.get("name") or ""] = (target["curve_control"], target["curve_start"])
            previous_point_was_branch = is_branch_point
        path_points = unknown_legs_segment_line(ordered_segment_points, curve_by_name, hidden_gate_names)
        if len(path_points) >= 2:
            path = np.array(path_points)
            new_paths.append(path)
            if not waypoints_only:
                ys, xs = path.T
                plt.plot(
                    xs,
                    ys,
                    transform=PSEUDO_MERCATOR_SPHERE,
                    color=colour,
                    linewidth=line_width,
                )
            # Without a contestant plot_catalogue_targets already marks and names the points
            if contestant is not None:
                for name, lat, lon, is_unknown_leg_trigger in ordered_segment_points:
                    if is_unknown_leg_trigger or name in hidden_gate_names:
                        continue
                    plt.plot(
                        lon,
                        lat,
                        transform=PSEUDO_MERCATOR_SPHERE,
                        color=colour,
                        marker="o",
                        markersize=20,
                        fillstyle="none",
                    )
                    plot_unknown_legs_point_name(route, name, lat, lon, contestant, annotations, "red")
    return new_paths


def plot_runway_gates(route: Route, colour: str, line_width: float) -> int:
    """
    The take-off and landing gate lines of a task without a route (2.A6, 2.B2, 2.A7, 2.B3), which plot_precision_track
    only draws along a route: a 2.B3 map with only its gates is framed on them (get_plot_extent) and must show them.
    Returns the number of gates drawn.
    """
    drawn = 0
    for gate in list(route.takeoff_gates or []) + list(route.landing_gates or []):
        points = [point for point in (getattr(gate, "gate_line", None) or []) if len(point) == 2]
        if len(points) < 2:
            continue
        latitudes, longitudes = zip(*points)
        plt.plot(longitudes, latitudes, transform=PSEUDO_MERCATOR_SPHERE, color=colour, linewidth=line_width * 2)
        name = getattr(gate, "name", "")
        if name:
            plt.text(
                longitudes[-1],
                latitudes[-1],
                " " + name,
                transform=PSEUDO_MERCATOR_SPHERE,
                color=colour,
                fontsize=8,
                verticalalignment="center",
                clip_on=True,
            )
        drawn += 1
    return drawn


def plot_catalogue_targets(targets: list[dict], colour: str, scorecard: Optional["Scorecard"] = None):
    marker_style_by_kind = {
        "catalogue_turnpoint": {"marker": "o", "markersize": 10, "fillstyle": "none"},
        "circle_center_marker": {"marker": "x", "markersize": 10, "fillstyle": "full"},
        "circle_start_marker": {"marker": "o", "markersize": 10, "fillstyle": "none"},
        "circle_entry_marker": {"marker": ">", "markersize": 10, "fillstyle": "full"},
        "circle_exit_marker": {"marker": "s", "markersize": 9, "fillstyle": "none"},
    }
    points_by_kind = {}
    for target in targets:
        coordinates = target.get("coordinates") or []
        if len(coordinates) != 2:
            continue
        kind = target.get("kind") or "catalogue_turnpoint"
        if kind in ("unknown_leg_trigger", "unknown_leg_connector_end", "hidden_gate"):
            continue
        if kind == "catalogue_turnpoint" and target.get("is_unknown_leg_trigger"):
            continue
        points_by_kind[kind] = tuple(coordinates)
        lon, lat = coordinates
        marker_style = marker_style_by_kind.get(kind, marker_style_by_kind["catalogue_turnpoint"])
        plt.plot(
            lon,
            lat,
            transform=PSEUDO_MERCATOR_SPHERE,
            color=colour,
            marker=marker_style["marker"],
            markersize=marker_style["markersize"],
            fillstyle=marker_style["fillstyle"],
        )
        plt.text(
            lon,
            lat,
            " " + (target.get("name") or ""),
            verticalalignment="center",
            color=colour,
            horizontalalignment="left",
            transform=PSEUDO_MERCATOR_SPHERE,
            fontsize=8,
            family="monospace",
            clip_on=True,
        )

    center = points_by_kind.get("circle_center_marker")
    if center is None:
        return

    # circle_radius_min_m/max_m live on the Scorecard (see CircleCalculator's
    # own lookup) - task_config never carries them, so reading task_config
    # here always drew the 200/750 defaults regardless of the configured
    # scorecard values.
    cima_config = CimaScoringConfig() if scorecard is None else CimaScoringConfig.from_scorecard(scorecard)
    min_radius_m = cima_config.circle_radius_min_m
    max_radius_m = cima_config.circle_radius_max_m
    for radius, edge_colour, line_width, dash_pattern in (
        (min_radius_m, "#0f9d58", 2.4, (0, (3, 3))),
        (max_radius_m, "#b91c1c", 1.6, (0, (10, 4))),
    ):
        outline = _build_circle_outline(center, radius)
        plt.plot(
            tuple(point[0] for point in outline),
            tuple(point[1] for point in outline),
            transform=PSEUDO_MERCATOR_SPHERE,
            color=edge_colour,
            linewidth=line_width,
            linestyle=dash_pattern,
            alpha=0.95,
        )

    for start_kind, finish_kind, style in (
        ("circle_start_marker", "circle_entry_marker", {"color": colour, "linewidth": 1.5, "linestyle": (0, (8, 6))}),
        ("circle_entry_marker", "circle_center_marker", {"color": "#7c3aed", "linewidth": 1.0, "linestyle": (0, (4, 4))}),
        ("circle_center_marker", "circle_exit_marker", {"color": "#7c3aed", "linewidth": 1.0, "linestyle": (0, (4, 4))}),
    ):
        start = points_by_kind.get(start_kind)
        finish = points_by_kind.get(finish_kind)
        if start is None or finish is None:
            continue
        plt.plot(
            (start[0], finish[0]),
            (start[1], finish[1]),
            transform=PSEUDO_MERCATOR_SPHERE,
            **style,
        )


# def add_geotiff_background(path: str, ax):
#     import xarray as xr
#     from affine import Affine
#     da = xr.open_rasterio(path)
#     transform = Affine.from_gdal(
#         *da.attrs['transform'])  # this is important to retain the geographic attributes from the file
#     # Create meshgrid from geotiff
#     nx, ny = da.sizes['x'], da.sizes['y']
#     x, y = np.meshgrid(np.arange(nx), np.arange(ny)) * transform
# The route thumbnail is a 3x3 inch figure at 100 dpi (300 px): a few tiles across are plenty.
THUMBNAIL_ZOOM_LEVEL = 11
THUMBNAIL_MAX_TILES = 36
# Pad a single point, or a cluster of close points, out to at least this ground span so the thumbnail shows some
# surroundings instead of one tile's worth of a street map.
THUMBNAIL_MINIMUM_SPAN_METRES = 5000
# A route larger than this (degrees of latitude or longitude) is framed around its centre at this size instead.
THUMBNAIL_MAXIMUM_SPAN_DEGREES = 10.0
THUMBNAIL_MARGIN_FRACTION = 0.1
_THUMBNAIL_MAXIMUM_LATITUDE = 80.0


def _collect_lon_lat_pairs(coordinates) -> list[tuple[float, float]]:
    """Every (lon, lat) pair in a GeoJSON coordinates value of any nesting depth (Point, LineString, Polygon...)."""
    if not isinstance(coordinates, (list, tuple)) or len(coordinates) == 0:
        return []
    if len(coordinates) >= 2 and all(isinstance(value, (int, float)) for value in coordinates[:2]):
        return [(float(coordinates[0]), float(coordinates[1]))]
    pairs = []
    for item in coordinates:
        pairs.extend(_collect_lon_lat_pairs(item))
    return pairs


def _unwrapped_longitudes(longitudes: list[float]) -> list[float]:
    """
    The longitudes on the shortest arc that holds them all, without a jump at the antimeridian: points at 179.9 and
    -179.9 become 179.9 and 180.1 (an arc 0.2 degrees wide), not -179.9 and 179.9 (centred on 0 degrees). The arc
    starts after the largest gap between the sorted longitudes, counting the gap across the antimeridian.
    """
    ordered = sorted(longitudes)
    gaps = [(ordered[index + 1] - ordered[index], index + 1) for index in range(len(ordered) - 1)]
    gaps.append((ordered[0] + 360 - ordered[-1], 0))
    _, start_index = max(gaps)
    start = ordered[start_index]
    return [longitude + 360 if longitude < start else longitude for longitude in longitudes]


def editable_route_thumbnail_extent(editable_route: EditableRoute) -> Optional[tuple[float, float, float, float]]:
    """
    (lon_min, lon_max, lat_min, lat_max) framing every located feature of the route - the route path, but also the
    catalogue points, zones, take-off and landing gates of a route without a path (turnpoint hunt and the other
    catalogue task types) - with a margin, at least THUMBNAIL_MINIMUM_SPAN_METRES and at most
    THUMBNAIL_MAXIMUM_SPAN_DEGREES across. None when the route has nothing located to frame.
    """
    pairs = []
    for feature in (editable_route.route or {}).get("features", []) if isinstance(editable_route.route, dict) else []:
        geometry = feature.get("geometry") or {}
        for longitude, latitude in _collect_lon_lat_pairs(geometry.get("coordinates")):
            if -180 <= longitude <= 180 and -90 <= latitude <= 90:
                pairs.append((longitude, latitude))
    if not pairs:
        return None
    longitudes = _unwrapped_longitudes([pair[0] for pair in pairs])
    latitudes = [pair[1] for pair in pairs]
    centre_latitude = (min(latitudes) + max(latitudes)) / 2
    centre_longitude = (min(longitudes) + max(longitudes)) / 2
    minimum_latitude_span = THUMBNAIL_MINIMUM_SPAN_METRES / 111_320
    minimum_longitude_span = minimum_latitude_span / max(math.cos(math.radians(centre_latitude)), 0.1)
    latitude_span = min(
        max((max(latitudes) - min(latitudes)) * (1 + 2 * THUMBNAIL_MARGIN_FRACTION), minimum_latitude_span),
        THUMBNAIL_MAXIMUM_SPAN_DEGREES,
    )
    longitude_span = min(
        max((max(longitudes) - min(longitudes)) * (1 + 2 * THUMBNAIL_MARGIN_FRACTION), minimum_longitude_span),
        THUMBNAIL_MAXIMUM_SPAN_DEGREES,
    )
    lat_min = max(centre_latitude - latitude_span / 2, -_THUMBNAIL_MAXIMUM_LATITUDE)
    lat_max = min(centre_latitude + latitude_span / 2, _THUMBNAIL_MAXIMUM_LATITUDE)
    if centre_longitude > 180:
        centre_longitude -= 360
    # The map cannot cross the antimeridian: a route over it is framed on the side of its centre.
    lon_min = max(centre_longitude - longitude_span / 2, -180.0)
    lon_max = min(centre_longitude + longitude_span / 2, 180.0)
    if lat_min >= lat_max or lon_min >= lon_max:
        return None
    return lon_min, lon_max, lat_min, lat_max


def tile_count_for_extent(extent: tuple[float, float, float, float], zoom: int) -> int:
    lon_min, lon_max, lat_min, lat_max = extent
    left, top = deg2num(lat_max, lon_min, zoom)
    right, bottom = deg2num(lat_min, lon_max, zoom)
    return (abs(right - left) + 1) * (abs(bottom - top) + 1)


def thumbnail_zoom_level(extent: tuple[float, float, float, float]) -> int:
    """The highest zoom level, at most THUMBNAIL_ZOOM_LEVEL, at which the extent needs at most THUMBNAIL_MAX_TILES."""
    for zoom in range(THUMBNAIL_ZOOM_LEVEL, 0, -1):
        if tile_count_for_extent(extent, zoom) <= THUMBNAIL_MAX_TILES:
            return zoom
    return 0


def plot_editable_route(editable_route: EditableRoute) -> Optional[BytesIO]:
    """
    The route's thumbnail, framed on the route's own features (see editable_route_thumbnail_extent), or None when the
    route has nothing to frame - an axes without an extent would show the whole world and fetch its every tile.
    """
    extent = editable_route_thumbnail_extent(editable_route)
    if extent is None:
        logger.info(f"EditableRoute {editable_route.pk} has nothing located to frame, no thumbnail is made")
        return None
    zoom_level = thumbnail_zoom_level(extent)
    fig = plt.figure(figsize=(3, 3))
    try:
        imagery = AirsportsOSM(user_agent="airsports.no, support@airsports.no")
        imagery.target_pixel_size = (330, 330)
        ax = plt.axes(projection=imagery.crs)
        ax.set_extent(extent, crs=PSEUDO_MERCATOR_SPHERE)
        editable_track = editable_route.get_track()
        if editable_track is not None:
            tracks = [[]]
            coordinates = editable_route.get_feature_coordinates(editable_track)
            track_points = editable_route.get_ordered_track_waypoints()
            for index, (latitude, longitude) in enumerate(coordinates):
                tracks[-1].append((latitude, longitude))
                # coordinates is every vertex of the route_path LineString geometry; track_points
                # is only the named waypoint features - a curved/multi-point path routinely has
                # more vertices than waypoints, so these two lists are not the same length and
                # don't align index-for-index. Only label a vertex when there's actually a
                # corresponding waypoint at that position, instead of assuming there always is.
                if index >= len(track_points):
                    continue
                item = track_points[index]
                plt.text(
                    longitude,
                    latitude,
                    " " + item["properties"]["name"],
                    verticalalignment="center",
                    color="red",
                    horizontalalignment="left",
                    transform=PSEUDO_MERCATOR_SPHERE,
                    fontsize=8,
                    family="monospace",
                    clip_on=True,
                )
            for track in tracks:
                path = np.array(track)
                if path.size > 0:
                    ys, xs = path.T
                    plt.plot(xs, ys, transform=PSEUDO_MERCATOR_SPHERE, color="blue", linewidth=1)
        for gates, colour in ((editable_route.get_takeoff_gates(), "green"), (editable_route.get_landing_gates(), "red")):
            for gate in gates:
                path = np.array(editable_route.get_feature_coordinates(gate))
                if path.size > 0:
                    ys, xs = path.T
                    plt.plot(xs, ys, transform=PSEUDO_MERCATOR_SPHERE, color=colour, linewidth=1)
        # The points of a route without a path (catalogue points, known time gates, circle markers...); the route's
        # own waypoints are labelled along the path above.
        for feature in editable_route.route["features"]:
            properties = feature.get("properties", {})
            geometry = feature.get("geometry") or {}
            if geometry.get("type") != "Point" or properties.get("featureType") == "route_waypoint":
                continue
            point = _collect_lon_lat_pairs(geometry.get("coordinates"))
            if not point:
                continue
            longitude, latitude = point[0]
            plt.plot(longitude, latitude, "o", transform=PSEUDO_MERCATOR_SPHERE, color="red", markersize=3)
            if properties.get("name"):
                plt.text(
                    longitude,
                    latitude,
                    " " + str(properties["name"]),
                    verticalalignment="center",
                    color="red",
                    horizontalalignment="left",
                    transform=PSEUDO_MERCATOR_SPHERE,
                    fontsize=8,
                    family="monospace",
                    clip_on=True,
                )
        for feature in editable_route.route["features"]:
            f_type = feature.get("properties", {}).get("featureType")
            if f_type in ("zone", "waypoint_polygon"):
                fill_colour, line_colour, font_size = PROHIBITED_COLOURS.get(
                    feature["properties"].get("polygonType", "waypoint" if f_type == "waypoint_polygon" else ""),
                    ("blue", "darkblue", 4),
                )
                # plot_prohibited_polygon takes (lon, lat) pairs, as Prohibited.path stores them.
                plot_prohibited_polygon(
                    imagery.crs,
                    ax,
                    editable_route.get_feature_coordinates(feature, flip=False),
                    fill_colour,
                    line_colour,
                    font_size,
                    feature["properties"].get("name", ""),
                )
        ax.add_image(imagery, zoom_level)
        figdata = BytesIO()
        plt.savefig(figdata, format="png", dpi=100, transparent=True)
        figdata.seek(0)
        return figdata
    finally:
        plt.close(fig)


def map_heading_parts(route_name: str, contestant: Contestant, name_contestant: bool = True) -> list[list[str]]:
    """
    The heading of a contestant's map as lines of parts: the track, the contestant, and the air speed and wind the map is
    made for. The speed and wind are on a line of their own when the contestant is named, whose crew and aeroplane can
    make a long line. The parts are built from the fields, so a name containing " - " is never split into parts.
    """
    track = [f"Track: '{route_name}'"]
    if name_contestant:
        track.append(f"Contestant: {contestant}")
    conditions = [
        f"Speed: {contestant.air_speed:.0f} kt",
        f"Wind: {contestant.wind_direction:03.0f}/{contestant.wind_speed:02.0f} kt",
    ]
    if not name_contestant:
        return [track + conditions]
    return [track, conditions]


def map_heading(route_name: str, contestant: Contestant, name_contestant: bool = True) -> str:
    """The heading of a contestant's map as unwrapped text (see map_heading_parts)."""
    return "\n".join(" - ".join(line) for line in map_heading_parts(route_name, contestant, name_contestant))


# A generous average glyph width of the bold heading font (DejaVu Sans Bold) in ems, so the estimate of how many
# characters fit on a line errs towards wrapping a little early rather than running off the page.
HEADING_AVERAGE_CHARACTER_WIDTH_EM = 0.65


def wrap_heading_to_width(lines: list[list[str]], width_inches: float, fontsize: float) -> str:
    """
    Joins the lines of parts of a map heading (["Track: ...", "Contestant: ..."], ["Speed: ...", ...]) with " - " so
    that no line is wider than the printable width of the map: a line is broken between its parts where possible, and
    only within a part when that part alone is too long. The text inside a part, such as a name, is never parsed.
    """
    max_characters = max(10, int(width_inches * 72 * 0.92 / (fontsize * HEADING_AVERAGE_CHARACTER_WIDTH_EM)))
    wrapped_lines = []
    for parts in lines:
        current = ""
        for part in parts:
            candidate = f"{current} - {part}" if current else part
            if len(candidate) <= max_characters:
                current = candidate
                continue
            if current:
                wrapped_lines.append(current)
            pieces = textwrap.wrap(part, max_characters) or [""]
            wrapped_lines.extend(pieces[:-1])
            current = pieces[-1]
        wrapped_lines.append(current)
    return "\n".join(wrapped_lines)


def plot_route(
    task: NavigationTask,
    map_size: str,
    zoom_level: Optional[int] = None,
    landscape: bool = True,
    contestant: Optional[Contestant] = None,
    waypoints_only: bool = False,
    annotations: bool = True,
    scale: int = 200,
    # 300 DPI matches Zoom 12–13 tile resolution on 1:200,000 / 1:250,000 maps so thin roads and
    # timing gates stay crisp on paper.
    dpi: int = 300,
    map_source: str = "osm",
    user_map_source: UserUploadedMap = None,
    line_width: float = 0.5,
    minute_mark_line_width: float = 0.5,
    colour: str = "#0000ff",
    include_contestant_declarations: bool = True,
    include_meridians_and_parallels_lines: bool = True,
    include_openaip_overlay: bool = False,
    margins_mm: float = 0,
    # Total (both-sides) left+right / top+bottom margin, in mm, of the page the final
    # (post-rotation, see the landscape handling below) image will be printed on. Defaults to
    # margins_mm's old symmetric behaviour (same total on every side); pass these explicitly
    # when the caller embeds the result at a known, asymmetric physical page margin and needs
    # the figure's own physical size to exactly match what will actually be printed.
    horizontal_margin_mm: Optional[float] = None,
    vertical_margin_mm: Optional[float] = None,
    # Return the estimated peak memory (MB) instead of the image, without fetching any map tiles
    estimate_only: bool = False,
    # False for a map that is made for an air speed and wind and not for a real contestant: the heading then does not name
    # the contestant (a stand-in without a name)
    name_contestant_in_title: bool = True,
):
    route = task.route
    attribution = ""
    provider = "osm"
    if user_map_source:
        imagery = UserUploadedMBTiles(user_map_source)
        attribution = user_map_source.attribution
        provider = "user_uploaded_mbtiles"
    else:
        try:
            source = resolve_map_source_definition(map_source)
            provider = source["provider"]
            attribution = source["attribution"]
            if provider == "user_uploaded_mbtiles":
                if uploaded_map := resolve_uploaded_map_from_token(map_source):
                    imagery = UserUploadedMBTiles(uploaded_map)
                    attribution = uploaded_map.attribution
                else:
                    raise ValueError(f"Unknown uploaded map source token: {map_source}")
            elif provider == "osm":
                imagery = AirsportsOSM(user_agent="airsports.no, support@airsports.no")
            elif provider == "fc":
                imagery = FlightContest(desired_tile_form="RGBA")
            elif provider == "mto":
                imagery = MapTilerOutdoor(desired_tile_form="RGBA")
            elif provider == "cyclosm":
                imagery = CyclOSM(desired_tile_form="RGBA", user_agent="airsports.no, support@airsports.no")
            elif provider == "openaip":
                # OpenAIP is overlay-only (sparse aviation symbols on a mostly-transparent
                # background, min_zoom=4/max_zoom=14) - it's meant to be layered on top of a real
                # base map via include_openaip_overlay below, not used as the sole imagery. Using
                # it as the base silently produced a near-blank page with no exception raised.
                # Raising here routes through the existing "unavailable/invalid provider -> fall
                # back to OSM" handling below, same as any other unusable map_source.
                raise ValueError(f"OpenAIP is an overlay-only map source, not a valid map background: {map_source}")
            elif provider == "mbtiles":
                imagery = LocalMapServer(map_source, desired_tile_form="RGBA")
                attribution = source["attribution"] or MAP_ATTRIBUTIONS.get(map_source, "Missing")
            else:
                raise ValueError(f"Unsupported map source provider: {provider}")
        except (requests.RequestException, Exception):
            logger.warning(f"MBTiles server unavailable for {map_source}, falling back to OSM")
            imagery = AirsportsOSM(user_agent="airsports.no, support@airsports.no")
            attribution = BUILTIN_NON_MBTILES_SOURCES["osm"]["attribution"]
    if map_size == A3:
        if zoom_level is None:
            zoom_level = 12
        if landscape:
            figure_width = A3_HEIGHT
            figure_height = A3_WIDTH
        else:
            figure_width = A3_WIDTH
            figure_height = A3_HEIGHT
    else:
        if zoom_level is None:
            zoom_level = 11
        if landscape:
            figure_width = A4_HEIGHT
            figure_height = A4_WIDTH
        else:
            figure_width = A4_WIDTH
            figure_height = A4_HEIGHT
    if horizontal_margin_mm is None:
        horizontal_margin_mm = 2 * margins_mm
    if vertical_margin_mm is None:
        vertical_margin_mm = 2 * margins_mm
    # landscape=True rotates the finished image 90 degrees before it's saved (see the
    # `if landscape:` rotate() call below) - so it's figure_width here, pre-rotation, that
    # ends up as the final image's HEIGHT (and vice versa). A caller embedding the result at
    # an exact physical size (generate_flight_orders.py, where scale_bar_y's "exactly 10cm"
    # calibration - based on this figure's own cm dimensions - must match the size it's
    # actually printed at) needs to shrink whichever pre-rotation axis that is by the real
    # final vertical margin, not the horizontal one, or the print comes out uniformly a few
    # percent smaller than the figure was calibrated for.
    if landscape:
        figure_width -= vertical_margin_mm / 10
        figure_height -= horizontal_margin_mm / 10
    else:
        figure_width -= horizontal_margin_mm / 10
        figure_height -= vertical_margin_mm / 10

    tile_target_pixel_size = compute_tile_target_pixel_size(figure_width, figure_height, dpi)
    imagery.target_pixel_size = tile_target_pixel_size

    fig = plt.figure(figsize=(cm2inch(figure_width), cm2inch(figure_height)))
    ax = fig.add_axes([0, 0, 1, 1], projection=imagery.crs)
    ax.add_image(imagery, zoom_level)
    if include_openaip_overlay and provider != "openaip":
        openaip_overlay = OpenAIP(desired_tile_form="RGBA")
        openaip_overlay.target_pixel_size = tile_target_pixel_size
        ax.add_image(openaip_overlay, zoom_level)
    ax.set_aspect("auto")
    render_waypoints = get_effective_route_waypoints(
        task,
        contestant=contestant,
        include_contestant_declarations=include_contestant_declarations,
    )
    is_cima_task = get_task_type_group(task_subtype=task.task_subtype) == CIMA_TASK_TYPE_GROUP
    # 2.A3's GENERAL (no contestant selected) map shows only the three
    # backbone waypoints as circles, with no connecting lines and no freeway
    # (catalogue) points. Once a contestant is selected the full declared
    # route renders normally via the branches below.
    task_type = stored_task_type(task)
    is_contract_navigation_general_view = task_type.general_map_shows_backbone_only and contestant is None
    task_catalogue_targets = []
    if task_type.has_unknown_legs:
        task_catalogue_targets = get_task_catalogue_targets(task, contestant=contestant)
        if contestant is not None and not task_catalogue_targets:
            task_catalogue_targets = get_task_catalogue_targets(task)
    elif contestant is None and not is_contract_navigation_general_view:
        task_catalogue_targets = get_task_catalogue_targets(task)
    elif contestant is not None and not task_type.has_backbone:
        # A task without a route (2.A6, 2.B2, 2.A7): the targets the pilot's declared sequence does not visit (all of
        # them where nothing is declared) are still on the pilot's map.
        # The circle's markers (2.A7) are its geometry - the rings, the entry line and the legs, drawn by
        # plot_catalogue_targets - and plot_precision_track does not draw the compiled SP, X, CM and WP: they stay
        # whatever the pilot's route holds. A hunt's targets on the pilot's route are drawn with the route, not twice.
        rendered_names = {waypoint.name for waypoint in render_waypoints}
        task_catalogue_targets = [
            target
            for target in get_task_catalogue_targets(task)
            if target.get("name") not in rendered_names or str(target.get("kind") or "").startswith("circle_")
        ]
    if task_type.has_unknown_legs and task_catalogue_targets:
        render_waypoints = []
    if PRECISION in task.scorecard.task_type or POKER in task.scorecard.task_type:
        paths = plot_precision_track(
            route,
            contestant,
            waypoints_only or is_contract_navigation_general_view,
            annotations,
            line_width,
            minute_mark_line_width,
            colour,
            task.scorecard.task_type,
            render_waypoints=render_waypoints,
            task_catalogue_targets=task_catalogue_targets,
            use_circle_markers=is_cima_task,
        )
        if task_type.has_unknown_legs and task_catalogue_targets:
            paths.extend(
                plot_unknown_legs_segments(
                    route, contestant, task_catalogue_targets, waypoints_only, annotations, line_width, colour
                )
            )
    elif ANR_CORRIDOR in task.scorecard.task_type:
        paths = plot_anr_corridor_track(
            route,
            contestant,
            annotations,
            line_width,
            minute_mark_line_width,
            colour,
            False,
        )
    elif AIRSPORTS in task.scorecard.task_type or AIRSPORT_CHALLENGE in task.scorecard.task_type:
        paths = plot_anr_corridor_track(
            route,
            contestant,
            annotations,
            line_width,
            minute_mark_line_width,
            colour,
            not waypoints_only,
        )
    else:
        paths = []
    if contestant is None or not task_type.has_backbone:
        plot_catalogue_targets(without_hidden_gate_markers(task_catalogue_targets), colour, task.scorecard)
    if not task_type.has_backbone:
        plot_runway_gates(route, colour, line_width)
    plot_prohibited_zones(route, imagery.crs, ax)
    buffer = [patheffects.withStroke(linewidth=3, foreground="w")]
    if contestant is not None:
        heading = wrap_heading_to_width(
            map_heading_parts(route.name, contestant, name_contestant_in_title), fig.get_figwidth(), fontsize=11
        )
        plt.title(
            heading,
            y=1,
            # The heading hangs inside the top of the map, each further line a line lower so none is cut off
            pad=-20 - 16 * heading.count("\n"),
            color="black",
            fontsize=11,
            fontweight="bold",
            path_effects=buffer,
        )
    else:
        track_heading = wrap_heading_to_width(
            [["Track: {}".format(route.navigationtask.name)]], fig.get_figwidth(), fontsize=12
        )
        plt.title(
            track_heading,
            y=1,
            pad=-20 - 16 * track_heading.count("\n"),
            path_effects=buffer,
        )

    # print(f"Figure size (cm): ({figure_width}, {figure_height})")
    minimum_latitude, maximum_latitude, minimum_longitude, maximum_longitude = get_plot_extent(
        route,
        render_waypoints=render_waypoints,
        task_catalogue_targets=task_catalogue_targets,
    )
    # print(f"minimum: {minimum_latitude}, {minimum_longitude}")
    # print(f"maximum: {maximum_latitude}, {maximum_longitude}")
    proj_pc = PSEUDO_MERCATOR_SPHERE
    x0_lon, x1_lon, y0_lat, y1_lat = ax.get_extent(proj_pc)

    # Projection in metres
    utm = utm_from_lat_lon((y0_lat + y1_lat) / 2, (x0_lon + x1_lon) / 2)
    if scale == 0:
        # Zoom to fit
        map_margin = 6000  # metres

        bottom_left = utm.transform_point(minimum_longitude, minimum_latitude, proj_pc)
        # top_left = utm.transform_point(minimum_longitude, maximum_latitude, proj)
        # bottom_right = utm.transform_point(maximum_longitude, minimum_latitude, proj)
        top_right = utm.transform_point(maximum_longitude, maximum_latitude, proj_pc)
        # Widen the image a bit
        scaled_top = top_right[1] + map_margin
        scaled_bottom = bottom_left[1] - map_margin
        logger.info(f"scaled_the_top: {scaled_top}, scaled_bottom: {scaled_bottom}")
        scaled_left = bottom_left[0] - map_margin
        scaled_right = top_right[0] + map_margin
        desired_vertical_scale = (scaled_top - scaled_bottom) / figure_height
        desired_horizontal_scale = (scaled_right - scaled_left) / figure_width
        if desired_horizontal_scale > desired_vertical_scale:
            logger.info("Scale is controlled by horizontal")
            horizontal_metres = scaled_right - scaled_left
            horizontal_scale = horizontal_metres / figure_width  # m per cm
            y_centre = (bottom_left[1] + top_right[1]) / 2
            # Change vertical scale to match
            vertical_metres = horizontal_scale * figure_height
            y0 = y_centre - vertical_metres / 2
            y1 = y_centre + vertical_metres / 2
            scale = horizontal_metres / (10 * figure_width)
            x0, y0 = scaled_left, y0
            x1, y1 = scaled_right, y1
        else:
            logger.info("Scale is controlled by vertical")
            vertical_metres = scaled_top - scaled_bottom
            vertical_scale = vertical_metres / figure_height  # m per cm
            x_centre = (bottom_left[0] + top_right[0]) / 2
            # Change horizontal scale to match
            horizontal_metres = vertical_scale * figure_width
            x0 = x_centre - horizontal_metres / 2
            x1 = x_centre + horizontal_metres / 2
            scale = vertical_metres / (10 * figure_height)
            x0, y0 = x0, scaled_bottom
            x1, y1 = x1, scaled_top
        extent = [x0, x1, y0, y1]
    else:
        centre_longitude = minimum_longitude + (maximum_longitude - minimum_longitude) / 2
        centre_latitude = minimum_latitude + (maximum_latitude - minimum_latitude) / 2
        centre_x, centre_y = utm.transform_point(centre_longitude, centre_latitude, proj_pc)
        width_metres = (scale * 10) * figure_width
        height_metres = (scale * 10) * figure_height
        lower_left = (
            centre_x - width_metres / 2,
            centre_y - height_metres / 2,
        )
        upper_right = (
            centre_x + width_metres / 2,
            centre_y + height_metres / 2,
        )
        extent = [lower_left[0], upper_right[0], lower_left[1], upper_right[1]]

    # Estimate memory usage and raise an exception if it exceeds a threshold
    # 1. Final image memory
    final_image_mb = estimate_memory_usage(figure_width, figure_height, dpi)

    # 2. Map tiles memory
    proj_pc = PSEUDO_MERCATOR_SPHERE
    x0, x1, y0, y1 = extent
    lon_min, lat_min = proj_pc.transform_point(x0, y0, utm)
    lon_max, lat_max = proj_pc.transform_point(x1, y1, utm)

    zoom = min(zoom_level, 14)  # Using the capped zoom level

    top_left_xtile, top_left_ytile = deg2num(lat_max, lon_min, zoom)
    bottom_right_xtile, bottom_right_ytile = deg2num(lat_min, lon_max, zoom)

    num_tiles_x = abs(bottom_right_xtile - top_left_xtile) + 1
    num_tiles_y = abs(bottom_right_ytile - top_left_ytile) + 1
    total_tiles = total_tile_count(num_tiles_x * num_tiles_y, include_openaip_overlay, provider)

    tiles_mb = estimate_tile_memory_mb(total_tiles)

    estimated_mb = final_image_mb + tiles_mb
    logger.info(
        f"Estimated memory usage: {estimated_mb:.0f}MB ({final_image_mb:.0f}MB for map + {tiles_mb:.0f}MB for tiles)"
    )

    if estimate_only:
        plt.close(fig)
        return estimated_mb
    if estimated_mb > MEMORY_THRESHOLD_MB:
        # Nothing has been fetched yet, but the figure would otherwise stay open in the worker
        plt.close(fig)
        raise MemoryEstimationExceededError(
            memory_estimation_exceeded_message(estimated_mb, final_image_mb, tiles_mb, MEMORY_THRESHOLD_MB, zoom_level)
        )

    set_extent_matching_ground_distance(ax, extent, utm, proj_pc)
    scale_bar_y(ax, PSEUDO_MERCATOR_SPHERE, units="NM", m_per_unit=1852)
    fig.patch.set_visible(False)
    extent = ax.get_extent(proj_pc)
    if include_meridians_and_parallels_lines:
        gl = ax.gridlines(
            draw_labels=True,
            xpadding=-10,
            ypadding=-10,
            x_inline=False,
            y_inline=False,
            dms=True,
            crs=PSEUDO_MERCATOR_SPHERE,
            color="grey",
            linewidth=1,
            clip_on=True,
        )
        # 1/6 degree (10 arcminutes) matches the aeronautical-chart grid convention pilots
        # expect, independent of the map's own zoom/scale.
        gl.xlocator = mticker.FixedLocator(np.arange(np.floor(extent[0]), np.ceil(extent[1]), 1 / 6))
        gl.ylocator = mticker.FixedLocator(np.arange(np.floor(extent[2]), np.ceil(extent[3]), 1 / 6))
    plt.text(0, 0, " " + attribution, ha="left", va="bottom", transform=ax.transAxes)
    fig.tight_layout(pad=0)

    figdata = BytesIO()
    try:
        plt.savefig(
            figdata,
            format="png",
            dpi=dpi,
            transparent=True,
        )
    finally:
        plt.clf()
        plt.close(fig)
        gc.collect()
    check_tile_fetch_health(imagery)
    figdata.seek(0)
    if landscape:
        with Image.open(figdata) as image:
            rotated = image.rotate(90, expand=1)
        rotated_data = BytesIO()
        rotated.save(rotated_data, format="PNG")
        del rotated
        rotated_data.seek(0)
        figdata = rotated_data
    return figdata


def get_basic_track(positions: List[Tuple[float, float]]):
    """

    :param positions: List of (latitude, longitude) pairs
    :return:
    """
    imagery = AirsportsOSM(user_agent="airsports.no, support@airsports.no")
    ax = plt.axes(projection=imagery.crs)
    ax.add_image(imagery, 7)
    ax.set_aspect("auto")
    ys, xs = np.array(positions).T
    plt.plot(xs, ys, transform=PSEUDO_MERCATOR_SPHERE, color="blue", linewidth=LINEWIDTH * 2)
    index = 1
    for latitude, longitude in positions[1:-1]:
        plt.text(
            longitude,
            latitude,
            f"TP {index}",
            verticalalignment="center",
            color="blue",
            horizontalalignment="center",
            transform=PSEUDO_MERCATOR_SPHERE,
            fontsize=6,
        )
        index += 1
    plt.text(
        positions[0][1],
        positions[0][0],
        "SP",
        verticalalignment="center",
        color="blue",
        horizontalalignment="center",
        transform=PSEUDO_MERCATOR_SPHERE,
        fontsize=6,
    )
    plt.text(
        positions[-1][1],
        positions[-1][0],
        "FP",
        verticalalignment="center",
        color="blue",
        horizontalalignment="center",
        transform=PSEUDO_MERCATOR_SPHERE,
        fontsize=6,
    )
    figdata = BytesIO()
    plt.savefig(figdata, format="png", dpi=100, bbox_inches="tight", pad_inches=0)
    plt.close()
    figdata.seek(0)
    return figdata
