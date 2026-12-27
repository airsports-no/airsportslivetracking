"""Tests for plot_editable_route, the EditableRoute preview thumbnail.

Regression test for Sentry PYTHON-DJANGO-14: plot_editable_route crashed with IndexError whenever a route's path geometry
had more vertices than named waypoints - the normal case for any curved/multi-point path, not an edge case. See the
matching comment in map_plotter.py for the full explanation.

Regression tests for a route without a route path (turnpoint hunt 2.A6 and the other catalogue task types): nothing was
plotted, so the axes kept the whole world as extent and the thumbnail fetched every zoom 11 tile in the world. The
Celery worker grew to 10 GB, ignored SIGTERM, and blocked every task behind it, flight orders included.
"""

import itertools
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.test import SimpleTestCase, TestCase
from shapely.geometry import box

from display.flight_order_and_maps.map_plotter import (
    MAX_TILES_PER_IMAGE,
    THUMBNAIL_MAX_TILES,
    THUMBNAIL_MAXIMUM_SPAN_DEGREES,
    THUMBNAIL_MINIMUM_SPAN_METRES,
    AirsportsOSM,
    TileCountLimitExceededError,
    _blank_tile,
    editable_route_thumbnail_extent,
    plot_editable_route,
    thumbnail_zoom_level,
    tile_count_for_extent,
)
from display.models import EditableRoute


def _point(feature_type: str, name: str, longitude: float, latitude: float) -> dict:
    return {
        "type": "Feature",
        "properties": {"featureType": feature_type, "name": name},
        "geometry": {"type": "Point", "coordinates": [longitude, latitude]},
    }


EMPTY_ROUTE_PATH = {
    "type": "Feature",
    "properties": {"featureType": "route_path"},
    "geometry": {"type": "LineString", "coordinates": []},
}


def _hunt_route(*features: dict) -> EditableRoute:
    """An unsaved route as the route editor saves a turnpoint hunt: an empty route path and catalogue points."""
    return EditableRoute(name="Hunt", route={"type": "FeatureCollection", "features": [EMPTY_ROUTE_PATH, *features]})


def _blank_tile_image(imagery, tile):
    return _blank_tile().convert(imagery.desired_tile_form), imagery.tileextent(tile), "lower"


class TestPlotEditableRouteThumbnail(TestCase):
    def test_does_not_crash_when_path_has_more_vertices_than_waypoints(self):
        editable_route = EditableRoute.objects.create(
            name="Curved route with extra path vertices",
            route={
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"featureType": "route_path"},
                        "geometry": {
                            "type": "LineString",
                            # 4 vertices along the path, but only 2 named waypoints below - a
                            # normal shape for a route with intermediate/curve points.
                            "coordinates": [[11.0, 60.0], [11.05, 60.05], [11.1, 60.1], [11.2, 60.2]],
                        },
                    },
                    {
                        "type": "Feature",
                        "properties": {
                            "id": "sp-1",
                            "name": "SP",
                            "pointType": "sp",
                            "featureType": "route_waypoint",
                            "sequence": 0,
                        },
                        "geometry": {"type": "Point", "coordinates": [11.0, 60.0]},
                    },
                    {
                        "type": "Feature",
                        "properties": {
                            "id": "fp-1",
                            "name": "FP",
                            "pointType": "fp",
                            "featureType": "route_waypoint",
                            "sequence": 1,
                        },
                        "geometry": {"type": "Point", "coordinates": [11.2, 60.2]},
                    },
                ],
            },
        )

        with patch.object(AirsportsOSM, "get_image", autospec=True, side_effect=_blank_tile_image):
            # Must not raise IndexError.
            image_stream = plot_editable_route(editable_route)

        self.assertGreater(len(image_stream.getvalue()), 0)

    def test_route_without_a_path_is_framed_on_its_catalogue_points(self):
        editable_route = _hunt_route(
            _point("catalogue_turnpoint", "CP1", 10.70, 59.90),
            _point("catalogue_turnpoint", "CP2", 10.90, 60.05),
            _point("catalogue_turnpoint", "CP3", 11.05, 59.95),
        )

        with patch.object(AirsportsOSM, "get_image", autospec=True, side_effect=_blank_tile_image) as get_image:
            image_stream = plot_editable_route(editable_route)

        self.assertGreater(len(image_stream.getvalue()), 0)
        self.assertGreater(get_image.call_count, 0)
        # One tile of margin on each side at most: cartopy fetches every tile touching the domain.
        self.assertLessEqual(get_image.call_count, THUMBNAIL_MAX_TILES * 2)

    def test_route_with_nothing_located_makes_no_thumbnail_and_fetches_no_tile(self):
        editable_route = _hunt_route()

        with patch.object(AirsportsOSM, "get_image", autospec=True, side_effect=_blank_tile_image) as get_image:
            self.assertIsNone(plot_editable_route(editable_route))
            self.assertIsNone(editable_route.create_thumbnail())

        get_image.assert_not_called()

    def test_update_thumbnail_leaves_a_route_with_nothing_located_without_a_thumbnail(self):
        editable_route = EditableRoute.objects.create(
            name="Empty", route={"type": "FeatureCollection", "features": [EMPTY_ROUTE_PATH]}
        )

        editable_route.update_thumbnail()

        editable_route.refresh_from_db()
        self.assertFalse(editable_route.thumbnail)

    def test_update_thumbnail_removes_the_old_thumbnail_when_nothing_is_left_to_frame(self):
        editable_route = EditableRoute.objects.create(
            name="Emptied", route={"type": "FeatureCollection", "features": [EMPTY_ROUTE_PATH]}
        )
        editable_route.thumbnail.save("Emptied_thumbnail.png", ContentFile(b"old picture"), save=True)
        self.assertTrue(editable_route.thumbnail)

        editable_route.update_thumbnail()

        editable_route.refresh_from_db()
        self.assertFalse(editable_route.thumbnail)


class TestEditableRouteThumbnailExtent(SimpleTestCase):
    def test_extent_contains_every_feature_with_a_margin(self):
        editable_route = _hunt_route(
            _point("catalogue_turnpoint", "CP1", 10.70, 59.90),
            _point("catalogue_turnpoint", "CP2", 10.90, 60.05),
            {
                "type": "Feature",
                "properties": {"featureType": "takeoff_gate", "name": "Takeoff"},
                "geometry": {"type": "LineString", "coordinates": [[10.60, 59.85], [10.61, 59.86]]},
            },
            {
                "type": "Feature",
                "properties": {"featureType": "zone", "polygonType": "prohibited", "name": "P1"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[11.0, 60.1], [11.1, 60.1], [11.1, 60.2], [11.0, 60.1]]],
                },
            },
        )

        lon_min, lon_max, lat_min, lat_max = editable_route_thumbnail_extent(editable_route)

        self.assertLess(lon_min, 10.60)
        self.assertGreater(lon_max, 11.1)
        self.assertLess(lat_min, 59.85)
        self.assertGreater(lat_max, 60.2)
        # Nowhere near world extent.
        self.assertLess(lon_max - lon_min, 1)
        self.assertLess(lat_max - lat_min, 1)

    def test_a_single_point_gets_the_minimum_span(self):
        editable_route = _hunt_route(_point("catalogue_turnpoint", "CP1", 10.7, 59.9))

        lon_min, lon_max, lat_min, lat_max = editable_route_thumbnail_extent(editable_route)

        self.assertAlmostEqual((lat_max - lat_min) * 111_320, THUMBNAIL_MINIMUM_SPAN_METRES, delta=1)
        self.assertGreater(lon_max - lon_min, lat_max - lat_min)
        self.assertLess(lon_min, 10.7)
        self.assertGreater(lon_max, 10.7)

    def test_a_route_spread_over_a_continent_is_capped_at_the_maximum_span(self):
        editable_route = _hunt_route(
            _point("catalogue_turnpoint", "CP1", -120.0, 10.0),
            _point("catalogue_turnpoint", "CP2", 120.0, 70.0),
        )

        lon_min, lon_max, lat_min, lat_max = editable_route_thumbnail_extent(editable_route)

        self.assertLessEqual(lon_max - lon_min, THUMBNAIL_MAXIMUM_SPAN_DEGREES)
        self.assertLessEqual(lat_max - lat_min, THUMBNAIL_MAXIMUM_SPAN_DEGREES)

    def test_a_route_over_the_antimeridian_is_framed_where_it_is(self):
        editable_route = _hunt_route(
            _point("catalogue_turnpoint", "CP1", 179.9, -17.0),
            _point("catalogue_turnpoint", "CP2", -179.9, -17.1),
        )

        lon_min, lon_max, lat_min, lat_max = editable_route_thumbnail_extent(editable_route)

        # Near the points (one side of the antimeridian), not centred on 0 degrees nor the maximum span wide
        self.assertGreater(lon_min, 170)
        self.assertLessEqual(lon_max, 180)
        self.assertLess(lon_max - lon_min, 1)
        self.assertLess(lat_min, -17.1)
        self.assertGreater(lat_max, -17.0)

    def test_no_located_feature_gives_no_extent(self):
        self.assertIsNone(editable_route_thumbnail_extent(_hunt_route()))
        self.assertIsNone(editable_route_thumbnail_extent(EditableRoute(name="Empty", route={})))

    def test_zoom_level_keeps_the_tile_count_bounded(self):
        for extent in ((10.7, 10.8, 59.9, 59.95), (5.0, 15.0, 55.0, 65.0), (-5.0, 5.0, -5.0, 5.0)):
            zoom = thumbnail_zoom_level(extent)
            self.assertLessEqual(tile_count_for_extent(extent, zoom), THUMBNAIL_MAX_TILES, extent)
        self.assertEqual(thumbnail_zoom_level((10.7, 10.75, 59.9, 59.92)), 11)


class TestTileCountLimit(SimpleTestCase):
    def test_a_world_sized_domain_is_refused_before_any_tile_is_fetched(self):
        imagery = AirsportsOSM(user_agent="test")
        x0, x1, y0, y1 = imagery.crs.x_limits + imagery.crs.y_limits
        world = box(x0, y0, x1, y1)

        with patch.object(AirsportsOSM, "get_image", autospec=True, side_effect=_blank_tile_image) as get_image:
            with self.assertRaises(TileCountLimitExceededError):
                imagery.image_for_domain(world, 11)

        get_image.assert_not_called()

    def test_tile_count_is_checked_without_enumerating_every_tile(self):
        imagery = AirsportsOSM(user_agent="test")
        endless = itertools.count()

        def find_images(target_domain, target_z):
            for index in endless:
                yield (index, 0, target_z)

        with patch.object(imagery, "find_images", side_effect=find_images):
            with self.assertRaises(TileCountLimitExceededError):
                imagery.image_for_domain(None, 11)

        self.assertEqual(next(endless), MAX_TILES_PER_IMAGE + 1)
