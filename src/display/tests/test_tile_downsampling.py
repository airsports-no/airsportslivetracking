"""Regression test for plot_route() fetching far more tile resolution than an output page can
even display, wasting most of its peak memory in matplotlib's own resample/composite step.

Empirically measured (real production task, A3/300dpi/zoom14/scale=0 "zoom to fit", that was
OOM-crashing tracker-celery pods): the fetched tile mosaic (8416x6121px) was ~1.7x finer per axis
than the ~4960x3507px final page, and matplotlib's savefig() resampling that oversized mosaic down
to the page accounted for ~1.8GB of a ~3.3GB peak - entirely wasted, since none of that extra
resolution is visible on the final page.

Fixed by TileDownsamplingMixin.image_for_domain(), which downsamples the merged mosaic to the
output page's own pixel size (plus headroom) before matplotlib ever sees it.
"""

from io import BytesIO
import tempfile
from unittest.mock import MagicMock, patch

import numpy as np
from django.test import SimpleTestCase
from PIL import Image
from pymbtiles import MBtiles

from display.flight_order_and_maps.map_plotter import (
    TileDownsamplingMixin,
    UserUploadedMBTiles,
    compute_tile_target_pixel_size,
)


class _StubBase:
    """Stands in for cartopy's GoogleWTS.image_for_domain() with a controllable mosaic size."""

    def __init__(self, mosaic):
        self._mosaic = mosaic

    def find_images(self, target_domain, target_z):
        yield (0, 0, target_z)

    def image_for_domain(self, target_domain, target_z):
        return self._mosaic, [0, 1, 0, 1], "lower"


class _DownsamplingImagery(TileDownsamplingMixin, _StubBase):
    pass


class TestComputeTileTargetPixelSize(SimpleTestCase):
    def test_matches_output_page_pixel_size_with_headroom(self):
        # A3 landscape at 300dpi: page is 4960x3507px; 10% linear headroom on top of that.
        self.assertEqual(compute_tile_target_pixel_size(42, 29.7, 300), (5456, 3858))

    def test_smaller_page_gives_smaller_target(self):
        small = compute_tile_target_pixel_size(29.7, 21, 150)
        large = compute_tile_target_pixel_size(42, 29.7, 300)
        self.assertLess(small[0], large[0])
        self.assertLess(small[1], large[1])


class TestTileDownsamplingMixin(SimpleTestCase):
    def test_downsamples_a_mosaic_larger_than_the_target(self):
        mosaic = np.random.randint(0, 255, size=(6121, 8416, 3), dtype=np.uint8)
        imagery = _DownsamplingImagery(mosaic)
        imagery.target_pixel_size = (5952, 4209)

        img, extent, origin = imagery.image_for_domain(target_domain=None, target_z=14)

        self.assertEqual(img.shape, (4209, 5952, 3))
        self.assertEqual(extent, [0, 1, 0, 1])
        self.assertEqual(origin, "lower")

    def test_does_not_upsample_a_mosaic_smaller_than_the_target(self):
        mosaic = np.random.randint(0, 255, size=(200, 300, 3), dtype=np.uint8)
        imagery = _DownsamplingImagery(mosaic)
        imagery.target_pixel_size = (5952, 4209)

        img, _, _ = imagery.image_for_domain(target_domain=None, target_z=5)

        self.assertEqual(img.shape, (200, 300, 3))

    def test_downsamples_a_mosaic_oversized_in_only_one_axis(self):
        # A narrow-but-tall (or wide-but-short) mosaic - e.g. a long, thin ANR corridor route -
        # is just as wasteful in whichever single axis exceeds the target. Requiring BOTH axes
        # to be oversized before downsampling would miss this case entirely.
        mosaic = np.random.randint(0, 255, size=(9000, 2000, 3), dtype=np.uint8)
        imagery = _DownsamplingImagery(mosaic)
        imagery.target_pixel_size = (5952, 4209)

        img, _, _ = imagery.image_for_domain(target_domain=None, target_z=14)

        # Height (oversized axis) is clamped to the target; width (already under target) is
        # left untouched rather than upsampled.
        self.assertEqual(img.shape, (4209, 2000, 3))

    def test_is_a_no_op_when_target_pixel_size_is_not_set(self):
        # e.g. plot_editable_route()'s add_image() call sites, which don't wire up
        # target_pixel_size - existing behaviour there must be unaffected.
        mosaic = np.random.randint(0, 255, size=(6121, 8416, 3), dtype=np.uint8)
        imagery = _DownsamplingImagery(mosaic)

        img, _, _ = imagery.image_for_domain(target_domain=None, target_z=14)

        self.assertEqual(img.shape, (6121, 8416, 3))

    def test_merge_tiles_streams_uint8_mosaic_and_pops_tiles_in_place(self):
        # Verifies that _merge_tiles assembles a contiguous uint8 mosaic in "lower" origin,
        # flipping any "upper"-origin tiles and emptying the input list as it goes so decoded
        # tile buffers are freed immediately rather than held alongside the merged array.
        imagery = _DownsamplingImagery(mosaic=None)
        t00 = np.full((2, 2, 3), 10, dtype=np.uint8)
        t10 = np.full((2, 2, 3), 20, dtype=np.uint8)
        t01 = np.array([[[30, 30, 30], [30, 30, 30]], [[40, 40, 40], [40, 40, 40]]], dtype=np.uint8)
        t11 = np.full((2, 2, 3), 50, dtype=np.uint8)
        tiles = [
            (t00, (0.0, 10.0, 0.0, 10.0), "lower"),
            (t10, (10.0, 20.0, 0.0, 10.0), "lower"),
            (t01, (0.0, 10.0, 10.0, 20.0), "upper"),
            (t11, (10.0, 20.0, 10.0, 20.0), "lower"),
        ]

        mosaic, extent, origin = imagery._merge_tiles(tiles)

        self.assertEqual(tiles, [])
        self.assertEqual(mosaic.dtype, np.uint8)
        self.assertEqual(mosaic.shape, (4, 4, 3))
        self.assertEqual(extent, [0.0, 20.0, 0.0, 20.0])
        self.assertEqual(origin, "lower")
        # Bottom-left (t00) and bottom-right (t10)
        self.assertTrue(np.all(mosaic[0:2, 0:2] == 10))
        self.assertTrue(np.all(mosaic[0:2, 2:4] == 20))
        # Top-left (t01 had origin="upper", so row 0 of t01 becomes the top row of the slice)
        self.assertTrue(np.all(mosaic[2, 0:2] == 40))
        self.assertTrue(np.all(mosaic[3, 0:2] == 30))
        # Top-right (t11)
        self.assertTrue(np.all(mosaic[2:4, 2:4] == 50))

    def test_user_uploaded_mbtiles_image_for_domain_reads_tiles_across_worker_threads(self):
        # Regression test for PYTHON-DJANGO-2K / PYTHON-DJANGO-2M: UserUploadedMBTiles.image_for_domain()
        # opens the SQLite MBTiles connection on the calling thread while Cartopy's
        # GoogleWTS.image_for_domain() dispatches get_image() across a ThreadPoolExecutor.
        with tempfile.NamedTemporaryFile(suffix=".mbtiles") as tmp:
            buf = BytesIO()
            Image.new("RGB", (256, 256), color=(12, 34, 56)).save(buf, format="PNG")
            tile_bytes = buf.getvalue()
            with MBtiles(tmp.name, mode="w") as out:
                out.write_tile(z=2, x=1, y=2, data=tile_bytes)

            uploaded_map = MagicMock()
            uploaded_map.get_local_file_path.return_value = tmp.name
            imagery = UserUploadedMBTiles(uploaded_map)
            with patch.object(imagery, "find_images", return_value=[(1, 1, 2), (2, 1, 2)]):
                mosaic, _, origin = imagery.image_for_domain(target_domain=None, target_z=2)

            self.assertEqual(origin, "lower")
            self.assertEqual(mosaic.shape[0], 256)
            self.assertGreaterEqual(mosaic.shape[1], 511)
            self.assertIsNone(imagery._mbtiles_src)
