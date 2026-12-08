"""
The removal of the background of profile pictures: the service (display.services.picture_background) and the Celery
task that uses it. The model is replaced by a function that draws a mask in every test, so nothing here downloads or runs
a model; the one test of the real model is skipped unless the model file is part of the installation.
"""

import io
import os
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from PIL import Image

from display.models import Person
from display.services import picture_background
from display.services.picture_background import PictureBackgroundError, remove_picture_background
from display.tasks import person_picture_background_cache_key, remove_person_picture_background_task


def _encode(image: Image.Image, image_format: str = "PNG", **kwargs) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=image_format, **kwargs)
    return buffer.getvalue()


def _subject_in(box):
    """A stand-in for the model: opaque inside ``box`` (left, top, right, bottom), transparent everywhere else."""

    def model(image: Image.Image) -> Image.Image:
        model.received = image
        rgba = image.convert("RGBA")
        alpha = Image.new("L", image.size, 0)
        alpha.paste(255, box)
        rgba.putalpha(alpha)
        return rgba

    model.received = None
    return model


class TestRemovePictureBackground(SimpleTestCase):
    def test_result_is_a_png_cropped_to_the_subject_with_a_small_margin(self):
        model = _subject_in((100, 200, 300, 400))  # 200 x 200, so a margin of 6 pixels (3 %)
        source = _encode(Image.new("RGB", (500, 600), (10, 20, 30)), "JPEG")

        with patch.object(picture_background, "_run_model", model):
            result = remove_picture_background(source)

        image = Image.open(io.BytesIO(result))
        self.assertEqual(image.format, "PNG")
        self.assertEqual(image.mode, "RGBA")
        self.assertEqual(image.size, (212, 212))
        self.assertEqual(image.getpixel((0, 0))[3], 0, "the margin is transparent")
        self.assertEqual(image.getpixel((106, 106))[3], 255, "the subject is opaque")

    def test_margin_does_not_go_outside_the_picture(self):
        model = _subject_in((0, 0, 50, 50))

        with patch.object(picture_background, "_run_model", model):
            result = remove_picture_background(_encode(Image.new("RGB", (80, 80))))

        self.assertEqual(Image.open(io.BytesIO(result)).size, (52, 52))

    def test_large_picture_is_scaled_down_before_the_model_sees_it(self):
        model = _subject_in((0, 0, 10, 10))

        with patch.object(picture_background, "_run_model", model):
            remove_picture_background(_encode(Image.new("RGB", (400, 200))), max_side=100)

        self.assertEqual(model.received.size, (100, 50))

    def test_picture_within_the_bound_is_not_scaled(self):
        model = _subject_in((0, 0, 10, 10))

        with patch.object(picture_background, "_run_model", model):
            remove_picture_background(_encode(Image.new("RGB", (90, 60))), max_side=100)

        self.assertEqual(model.received.size, (90, 60))

    @override_settings(PICTURE_BACKGROUND_MAX_SIDE=64)
    def test_bound_comes_from_the_setting(self):
        model = _subject_in((0, 0, 10, 10))

        with patch.object(picture_background, "_run_model", model):
            remove_picture_background(_encode(Image.new("RGB", (128, 128))))

        self.assertEqual(model.received.size, (64, 64))

    def test_picture_with_too_many_pixels_is_refused_before_it_is_decoded(self):
        with patch.object(picture_background, "MAX_INPUT_PIXELS", 100):
            with patch.object(picture_background, "_run_model") as model:
                with self.assertRaisesMessage(PictureBackgroundError, "too large"):
                    remove_picture_background(_encode(Image.new("RGB", (11, 11))))

        model.assert_not_called()

    def test_data_that_is_not_a_picture_is_refused_with_a_clear_message(self):
        with patch.object(picture_background, "_run_model") as model:
            with self.assertRaisesMessage(PictureBackgroundError, "not a picture"):
                remove_picture_background(b"%PDF-1.4 this is a document")
            with self.assertRaisesMessage(PictureBackgroundError, "empty"):
                remove_picture_background(b"")

        model.assert_not_called()

    def test_truncated_picture_is_refused(self):
        source = _encode(Image.effect_noise((200, 200), 80).convert("RGB"), "JPEG")

        with patch.object(picture_background, "_run_model") as model:
            with self.assertRaises(PictureBackgroundError):
                remove_picture_background(source[: len(source) // 2])

        model.assert_not_called()

    def test_exif_orientation_is_applied_before_the_model_sees_the_picture(self):
        exif = Image.Exif()
        exif[0x0112] = 6  # to be turned 90 degrees clockwise to be upright
        source = _encode(Image.new("RGB", (40, 20), (255, 0, 0)), "JPEG", exif=exif)
        model = _subject_in((0, 0, 10, 10))

        with patch.object(picture_background, "_run_model", model):
            remove_picture_background(source)

        self.assertEqual(model.received.size, (20, 40))

    def test_transparent_input_is_put_on_white_for_the_model(self):
        model = _subject_in((0, 0, 4, 4))
        source = _encode(Image.new("RGBA", (10, 10), (255, 0, 0, 0)))

        with patch.object(picture_background, "_run_model", model):
            remove_picture_background(source)

        self.assertEqual(model.received.mode, "RGB")
        self.assertEqual(model.received.getpixel((5, 5)), (255, 255, 255))

    def test_picture_without_a_subject_is_refused(self):
        model = _subject_in((0, 0, 0, 0))

        with patch.object(picture_background, "_run_model", model):
            with self.assertRaisesMessage(PictureBackgroundError, "No person"):
                remove_picture_background(_encode(Image.new("RGB", (30, 30))))

    def test_a_failing_model_becomes_an_error_for_the_user(self):
        with patch.object(picture_background, "_run_model", side_effect=RuntimeError("onnx exploded")):
            with self.assertRaisesMessage(PictureBackgroundError, "could not process"):
                remove_picture_background(_encode(Image.new("RGB", (30, 30))))


class TestModelSession(SimpleTestCase):
    def test_importing_the_service_does_not_load_a_session(self):
        self.assertIsNone(picture_background._session)

    def test_missing_model_file_is_an_error_and_not_a_download(self):
        with patch.object(picture_background, "_session", None):
            with patch.dict(os.environ, {}, clear=False):
                with override_settings(
                    PICTURE_BACKGROUND_MODEL="u2net_human_seg", PICTURE_BACKGROUND_MODEL_DIR="/nonexistent/rembg"
                ):
                    with self.assertRaisesMessage(PictureBackgroundError, "not installed"):
                        picture_background._get_session()


_MODEL_DIR = settings.PICTURE_BACKGROUND_MODEL_DIR
_MODEL_PRESENT = bool(_MODEL_DIR) and bool(
    picture_background._model_files(settings.PICTURE_BACKGROUND_MODEL, _MODEL_DIR)
)


class TestRealModel(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        if not _MODEL_PRESENT:
            from unittest import SkipTest

            raise SkipTest("The background removal model file is not installed.")
        super().setUpClass()

    def test_real_model_makes_the_background_transparent(self):
        # A skin-coloured block on a dark background: not a real person, so only that the pipeline runs end to end is checked
        image = Image.new("RGB", (320, 320), (20, 20, 20))
        image.paste((240, 200, 170), (80, 60, 240, 300))

        result = Image.open(io.BytesIO(remove_picture_background(_encode(image))))

        self.assertEqual(result.mode, "RGBA")
        self.assertLessEqual(max(result.size), 320)


class TestRemovePersonPictureBackgroundTask(TestCase):
    def setUp(self):
        self.original_bytes = _encode(Image.new("RGB", (8, 8)))
        self.person = Person.objects.create(
            first_name="Has",
            last_name="Picture",
            email="bg-task@example.com",
            picture=SimpleUploadedFile("original.png", self.original_bytes, content_type="image/png"),
        )
        self.job = "job-for-task-tests"
        self.key = person_picture_background_cache_key(self.person.pk, self.job)
        cache.delete(self.key)
        self.addCleanup(cache.delete, self.key)

    def test_success_replaces_the_picture_and_records_the_outcome(self):
        with patch(
            "display.services.picture_background.remove_picture_background", return_value=b"png-bytes"
        ) as service:
            result = remove_person_picture_background_task(self.person.pk, self.job)

        service.assert_called_once()
        self.assertEqual(service.call_args.args[0], self.original_bytes, "the picture is read through the storage")
        self.person.refresh_from_db()
        self.assertTrue(os.path.basename(self.person.picture.name).startswith("nobg_"))
        self.assertTrue(self.person.picture.name.endswith(".png"))
        self.assertEqual(self.person.picture.read(), b"png-bytes")
        self.assertEqual(result, {"status": "complete", "picture": self.person.picture.url})
        self.assertEqual(cache.get(self.key), result)

    def test_success_changes_nothing_but_the_picture(self):
        Person.objects.filter(pk=self.person.pk).update(last_name="Changed meanwhile")

        with patch("display.services.picture_background.remove_picture_background", return_value=b"png-bytes"):
            remove_person_picture_background_task(self.person.pk, self.job)

        self.person.refresh_from_db()
        self.assertEqual(self.person.last_name, "Changed meanwhile")

    def test_person_that_is_gone_is_reported(self):
        pk = self.person.pk
        self.person.delete()

        with patch("display.services.picture_background.remove_picture_background") as service:
            result = remove_person_picture_background_task(pk, self.job)

        service.assert_not_called()
        self.assertEqual(result["status"], "error")
        self.assertIn("does not exist", result["message"])
        self.assertEqual(cache.get(person_picture_background_cache_key(pk, self.job)), result)

    def test_person_without_a_picture_is_reported(self):
        Person.objects.filter(pk=self.person.pk).update(picture=None)

        with patch("display.services.picture_background.remove_picture_background") as service:
            result = remove_person_picture_background_task(self.person.pk, self.job)

        service.assert_not_called()
        self.assertEqual(result["status"], "error")
        self.assertIn("no profile picture", result["message"])

    def test_picture_file_that_is_missing_from_the_storage_is_reported_and_nothing_changes(self):
        self.person.picture.storage.delete(self.person.picture.name)
        name_before = self.person.picture.name

        with patch("display.services.picture_background.remove_picture_background") as service:
            result = remove_person_picture_background_task(self.person.pk, self.job)

        service.assert_not_called()
        self.assertEqual(result["status"], "error")
        self.person.refresh_from_db()
        self.assertEqual(self.person.picture.name, name_before)

    def test_service_error_is_reported_and_the_old_picture_stays(self):
        name_before = self.person.picture.name

        with patch(
            "display.services.picture_background.remove_picture_background",
            side_effect=PictureBackgroundError("No person or other subject could be found in the picture."),
        ):
            result = remove_person_picture_background_task(self.person.pk, self.job)

        self.assertEqual(
            result, {"status": "error", "message": "No person or other subject could be found in the picture."}
        )
        self.assertEqual(cache.get(self.key), result)
        self.person.refresh_from_db()
        self.assertEqual(self.person.picture.name, name_before)

    def test_soft_time_limit_is_reported_and_the_old_picture_stays(self):
        from celery.exceptions import SoftTimeLimitExceeded

        name_before = self.person.picture.name

        with patch(
            "display.services.picture_background.remove_picture_background", side_effect=SoftTimeLimitExceeded()
        ):
            result = remove_person_picture_background_task(self.person.pk, self.job)

        self.assertEqual(result["status"], "error")
        self.assertIn("too long", result["message"])
        self.person.refresh_from_db()
        self.assertEqual(self.person.picture.name, name_before)

    def test_task_has_time_limits_and_runs_on_the_default_queue(self):
        self.assertEqual(remove_person_picture_background_task.soft_time_limit, 120)
        self.assertGreater(remove_person_picture_background_task.time_limit, 120)
        self.assertNotIn(remove_person_picture_background_task.name, settings.CELERY_TASK_ROUTES)

    def test_no_result_is_stored_without_a_job(self):
        with patch("display.services.picture_background.remove_picture_background", return_value=b"png-bytes"):
            result = remove_person_picture_background_task(self.person.pk)

        self.assertEqual(result["status"], "complete")
        self.assertIsNone(cache.get(self.key))
