"""
The removal of the background of profile pictures: the service (display.services.picture_background), the child
process that runs the model (display.services.picture_background_worker) and the Celery task that uses them. The model
is replaced by a function that draws a mask in every test, so nothing here downloads or runs a model; the one test of the
real model is skipped unless the model file is part of the installation.
"""

import io
import os
import subprocess
import sys
from unittest import skipUnless
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.core.cache import cache, caches
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from PIL import Image

from display.models import Person
from display.services import picture_background, picture_background_worker
from display.services.picture_background import PictureBackgroundError, remove_picture_background
from display.tasks import (
    PICTURE_BACKGROUND_SOFT_TIME_LIMIT_SECONDS,
    person_picture_background_cache_key,
    remove_person_picture_background_task,
)


def _encode(image: Image.Image, image_format: str = "PNG", **kwargs) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=image_format, **kwargs)
    return buffer.getvalue()


def _subject_in(box):
    """A stand-in for the model: opaque inside ``box`` (left, top, right, bottom), transparent everywhere else."""

    def model(image: Image.Image, *args) -> Image.Image:
        model.received = image
        rgba = image.convert("RGBA")
        alpha = Image.new("L", image.size, 0)
        alpha.paste(255, box)
        rgba.putalpha(alpha)
        return rgba

    model.received = None
    return model


def _fake_child(box=(0, 0, 10, 10), returncode=0, stderr=b"", write_output=True):
    """A stand-in for subprocess.run that does what the child does, with the model replaced by ``_subject_in``."""
    model = _subject_in(box)

    def run(command, **kwargs):
        run.command, run.kwargs = command, kwargs
        input_path, output_path = command[-2:]
        code = returncode
        if returncode == 0 and write_output:
            with patch.object(picture_background_worker, "_run_model", model):
                code = picture_background_worker.main([input_path, output_path])
        return subprocess.CompletedProcess(command, code, b"", stderr)

    run.model = model
    return run


class TestRemovePictureBackground(SimpleTestCase):
    def test_result_is_a_png_cropped_to_the_subject_with_a_small_margin(self):
        child = _fake_child((100, 200, 300, 400))  # 200 x 200, so a margin of 6 pixels (3 %)
        source = _encode(Image.new("RGB", (500, 600), (10, 20, 30)), "JPEG")

        with patch.object(picture_background.subprocess, "run", child):
            result = remove_picture_background(source)

        image = Image.open(io.BytesIO(result))
        self.assertEqual(image.format, "PNG")
        self.assertEqual(image.mode, "RGBA")
        self.assertEqual(image.size, (212, 212))
        self.assertEqual(image.getpixel((0, 0))[3], 0, "the margin is transparent")
        self.assertEqual(image.getpixel((106, 106))[3], 255, "the subject is opaque")

    def test_margin_does_not_go_outside_the_picture(self):
        with patch.object(picture_background.subprocess, "run", _fake_child((0, 0, 50, 50))):
            result = remove_picture_background(_encode(Image.new("RGB", (80, 80))))

        self.assertEqual(Image.open(io.BytesIO(result)).size, (52, 52))

    def test_large_picture_is_scaled_down_before_the_model_sees_it(self):
        child = _fake_child()

        with patch.object(picture_background.subprocess, "run", child):
            remove_picture_background(_encode(Image.new("RGB", (400, 200))), max_side=100)

        self.assertEqual(child.model.received.size, (100, 50))

    def test_picture_within_the_bound_is_not_scaled(self):
        child = _fake_child()

        with patch.object(picture_background.subprocess, "run", child):
            remove_picture_background(_encode(Image.new("RGB", (90, 60))), max_side=100)

        self.assertEqual(child.model.received.size, (90, 60))

    @override_settings(PICTURE_BACKGROUND_MAX_SIDE=64)
    def test_bound_comes_from_the_setting(self):
        child = _fake_child()

        with patch.object(picture_background.subprocess, "run", child):
            remove_picture_background(_encode(Image.new("RGB", (128, 128))))

        self.assertEqual(child.model.received.size, (64, 64))

    def test_picture_with_too_many_pixels_is_refused_before_it_is_decoded(self):
        with patch.object(picture_background, "MAX_INPUT_PIXELS", 100):
            with patch.object(picture_background.subprocess, "run") as run:
                with self.assertRaisesMessage(PictureBackgroundError, "too large"):
                    remove_picture_background(_encode(Image.new("RGB", (11, 11))))

        run.assert_not_called()

    def test_data_that_is_not_a_picture_is_refused_with_a_clear_message(self):
        with patch.object(picture_background.subprocess, "run") as run:
            with self.assertRaisesMessage(PictureBackgroundError, "not a picture"):
                remove_picture_background(b"%PDF-1.4 this is a document")
            with self.assertRaisesMessage(PictureBackgroundError, "empty"):
                remove_picture_background(b"")

        run.assert_not_called()

    def test_truncated_picture_is_refused(self):
        source = _encode(Image.effect_noise((200, 200), 80).convert("RGB"), "JPEG")

        with patch.object(picture_background.subprocess, "run") as run:
            with self.assertRaises(PictureBackgroundError):
                remove_picture_background(source[: len(source) // 2])

        run.assert_not_called()

    def test_exif_orientation_is_applied_before_the_model_sees_the_picture(self):
        exif = Image.Exif()
        exif[0x0112] = 6  # to be turned 90 degrees clockwise to be upright
        source = _encode(Image.new("RGB", (40, 20), (255, 0, 0)), "JPEG", exif=exif)
        child = _fake_child()

        with patch.object(picture_background.subprocess, "run", child):
            remove_picture_background(source)

        self.assertEqual(child.model.received.size, (20, 40))

    def test_transparent_input_is_put_on_white_for_the_model(self):
        child = _fake_child((0, 0, 4, 4))
        source = _encode(Image.new("RGBA", (10, 10), (255, 0, 0, 0)))

        with patch.object(picture_background.subprocess, "run", child):
            remove_picture_background(source)

        self.assertEqual(child.model.received.mode, "RGB")
        self.assertEqual(child.model.received.getpixel((5, 5)), (255, 255, 255))

    def test_child_is_started_without_a_shell_with_a_timeout_the_model_in_the_environment_and_no_django(self):
        child = _fake_child()

        with override_settings(
            PICTURE_BACKGROUND_MODEL="some_model", PICTURE_BACKGROUND_MODEL_DIR="/opt/x", PICTURE_BACKGROUND_THREADS=2
        ):
            with patch.object(picture_background.subprocess, "run", child):
                remove_picture_background(_encode(Image.new("RGB", (30, 30))))

        self.assertEqual(child.command[:2], [sys.executable, "-I"])
        self.assertTrue(child.command[2].endswith("picture_background_worker.py"))
        self.assertFalse(child.kwargs.get("shell", False))
        self.assertEqual(child.kwargs["timeout"], picture_background.CHILD_TIMEOUT_SECONDS)
        self.assertEqual(child.kwargs["env"]["PICTURE_BACKGROUND_MODEL"], "some_model")
        self.assertEqual(child.kwargs["env"]["REMBG_HOME"], "/opt/x")
        self.assertEqual(child.kwargs["env"]["PICTURE_BACKGROUND_THREADS"], "2")

    def test_child_timeout_is_shorter_than_the_soft_time_limit_of_the_task(self):
        self.assertLess(picture_background.CHILD_TIMEOUT_SECONDS, PICTURE_BACKGROUND_SOFT_TIME_LIMIT_SECONDS)

    def test_temporary_files_are_removed_also_after_a_failure(self):
        seen = []

        def run(command, **kwargs):
            seen.append(os.path.dirname(command[-1]))
            return subprocess.CompletedProcess(command, 1, b"", b"boom")

        with patch.object(picture_background.subprocess, "run", run):
            with self.assertRaises(PictureBackgroundError):
                remove_picture_background(_encode(Image.new("RGB", (30, 30))))

        self.assertFalse(os.path.exists(seen[0]))

    def test_no_subject_is_reported(self):
        child = _fake_child((0, 0, 0, 0))

        with patch.object(picture_background.subprocess, "run", child):
            with self.assertRaisesMessage(PictureBackgroundError, "No person"):
                remove_picture_background(_encode(Image.new("RGB", (30, 30))))

    def test_child_killed_for_lack_of_memory_is_a_readable_error(self):
        for code in (-9, 137):
            with patch.object(picture_background.subprocess, "run", _fake_child(returncode=code)):
                with self.assertRaisesMessage(PictureBackgroundError, "not enough memory"):
                    remove_picture_background(_encode(Image.new("RGB", (30, 30))))

    def test_failing_child_is_an_error_for_the_user(self):
        with patch.object(picture_background.subprocess, "run", _fake_child(returncode=1, stderr=b"boom")):
            with self.assertRaisesMessage(PictureBackgroundError, "could not process"):
                remove_picture_background(_encode(Image.new("RGB", (30, 30))))

    def test_missing_model_is_reported_by_the_child_exit_code(self):
        child = _fake_child(returncode=picture_background_worker.EXIT_MODEL_MISSING)

        with patch.object(picture_background.subprocess, "run", child):
            with self.assertRaisesMessage(PictureBackgroundError, "not installed"):
                remove_picture_background(_encode(Image.new("RGB", (30, 30))))

    def test_timeout_is_a_readable_error(self):
        run = MagicMock(side_effect=subprocess.TimeoutExpired("cmd", 100))

        with patch.object(picture_background.subprocess, "run", run):
            with self.assertRaisesMessage(PictureBackgroundError, "too long"):
                remove_picture_background(_encode(Image.new("RGB", (30, 30))))

    def test_missing_output_is_an_error(self):
        with patch.object(picture_background.subprocess, "run", _fake_child(write_output=False)):
            with self.assertRaisesMessage(PictureBackgroundError, "did not give a picture"):
                remove_picture_background(_encode(Image.new("RGB", (30, 30))))


class TestPictureBackgroundWorker(SimpleTestCase):
    """The entry point of the child process, with the model replaced."""

    def _files(self):
        import tempfile

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        input_path = os.path.join(directory.name, "in.png")
        Image.new("RGB", (60, 40)).save(input_path)
        return input_path, os.path.join(directory.name, "out.png")

    def test_main_writes_the_cropped_png_and_exits_ok(self):
        input_path, output_path = self._files()

        with patch.object(picture_background_worker, "_run_model", _subject_in((10, 10, 30, 30))):
            code = picture_background_worker.main([input_path, output_path])

        self.assertEqual(code, picture_background_worker.EXIT_OK)
        self.assertEqual(Image.open(output_path).size, (22, 22))

    def test_main_reports_no_subject_by_exit_code(self):
        input_path, output_path = self._files()

        with patch.object(picture_background_worker, "_run_model", _subject_in((0, 0, 0, 0))):
            code = picture_background_worker.main([input_path, output_path])

        self.assertEqual(code, picture_background_worker.EXIT_NO_SUBJECT)
        self.assertFalse(os.path.exists(output_path))

    def test_main_reports_a_missing_model_and_other_failures_by_exit_code(self):
        input_path, output_path = self._files()

        with patch.object(
            picture_background_worker, "_run_model", side_effect=picture_background_worker.ModelMissingError("m")
        ):
            self.assertEqual(
                picture_background_worker.main([input_path, output_path]), picture_background_worker.EXIT_MODEL_MISSING
            )
        with patch.object(picture_background_worker, "_run_model", side_effect=RuntimeError("onnx exploded")):
            self.assertEqual(
                picture_background_worker.main([input_path, output_path]), picture_background_worker.EXIT_ERROR
            )
        self.assertEqual(picture_background_worker.main([]), picture_background_worker.EXIT_ERROR)

    def _run_real_model_with_environment(self, **environment):
        base = {
            key: value for key, value in os.environ.items() if key not in ("REMBG_HOME", "U2NET_HOME", "XDG_DATA_HOME")
        }
        with patch.dict(os.environ, {**base, **environment}, clear=True):
            return picture_background_worker._run_model(Image.new("RGB", (4, 4)), "u2net_human_seg", 1)

    def test_a_model_directory_without_the_model_file_is_an_error_and_not_a_download(self):
        with self.assertRaises(picture_background_worker.ModelMissingError):
            self._run_real_model_with_environment(REMBG_HOME="/nonexistent/rembg")

    def test_without_a_directory_setting_a_missing_file_in_the_default_place_is_still_an_error(self):
        import tempfile

        with tempfile.TemporaryDirectory() as home:
            with self.assertRaises(picture_background_worker.ModelMissingError):
                self._run_real_model_with_environment(HOME=home)

    def test_another_onnx_file_in_the_model_directory_is_not_the_model(self):
        import tempfile

        with tempfile.TemporaryDirectory() as home:
            folder = os.path.join(home, "models", "u2net_human_seg")
            os.makedirs(folder)
            open(os.path.join(folder, "something_else.onnx"), "wb").close()
            with self.assertRaises(picture_background_worker.ModelMissingError):
                self._run_real_model_with_environment(REMBG_HOME=home)

    def test_the_model_path_follows_the_rules_of_rembg(self):
        with patch.dict(os.environ, {"REMBG_HOME": "/r"}, clear=True):
            self.assertEqual(picture_background_worker.model_path("m"), "/r/models/m/m.onnx")
        with patch.dict(os.environ, {"REMBG_HOME": "/r", "U2NET_HOME": "/u"}, clear=True):
            self.assertEqual(picture_background_worker.model_path("m"), "/u/models/m/m.onnx")
        with patch.dict(os.environ, {"XDG_DATA_HOME": "/x"}, clear=True):
            self.assertEqual(picture_background_worker.model_path("m"), "/x/rembg/models/m/m.onnx")

    def test_the_child_does_not_import_django(self):
        output = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                f"import runpy, sys; runpy.run_path({picture_background_worker.__file__!r}, "
                "run_name='not_main'); print('django' in sys.modules)",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(output.stdout.strip(), "False")


@skipUnless(
    settings.PICTURE_BACKGROUND_MODEL_DIR,
    "PICTURE_BACKGROUND_MODEL_DIR is not set: this is not the Docker image, which carries the model.",
)
class TestImageCarriesTheModel(SimpleTestCase):
    """Where the directory of the model is set (the Docker image sets it) the model file has to be there."""

    def _environment(self):
        base = {k: v for k, v in os.environ.items() if k not in ("REMBG_HOME", "U2NET_HOME", "XDG_DATA_HOME")}
        return patch.dict(os.environ, {**base, "REMBG_HOME": settings.PICTURE_BACKGROUND_MODEL_DIR}, clear=True)

    def test_the_model_file_is_in_the_model_directory(self):
        with self._environment():
            path = picture_background_worker.model_path(settings.PICTURE_BACKGROUND_MODEL)
        self.assertTrue(os.path.isfile(path) and os.path.getsize(path) > 0, f"The model file {path} is missing.")

    def test_one_real_removal_runs_through_the_child(self):
        # A skin-coloured block on a dark background is not a real person, so only that the whole chain runs is checked
        image = Image.new("RGB", (160, 160), (20, 20, 20))
        image.paste((240, 200, 170), (40, 30, 120, 150))

        try:
            result = Image.open(io.BytesIO(remove_picture_background(_encode(image))))
        except PictureBackgroundError as error:
            self.assertIn("No person", str(error))  # the model may find nothing in a block
            return

        self.assertEqual(result.mode, "RGBA")
        self.assertLessEqual(max(result.size), 160)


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
        caches["durable"].delete(self.key)
        self.addCleanup(caches["durable"].delete, self.key)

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
        self.assertEqual(caches["durable"].get(self.key), result)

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
        self.assertEqual(caches["durable"].get(person_picture_background_cache_key(pk, self.job)), result)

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
        self.assertEqual(caches["durable"].get(self.key), result)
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

    def test_the_outcome_is_in_the_durable_cache_and_not_in_the_default_one(self):
        with patch("display.services.picture_background.remove_picture_background", return_value=b"png-bytes"):
            result = remove_person_picture_background_task(self.person.pk, self.job)

        self.assertEqual(caches["durable"].get(self.key), result)
        self.assertIsNone(cache.get(self.key), "the default cache is cleared whenever the position processor starts")

    def test_no_result_is_stored_without_a_job(self):
        with patch("display.services.picture_background.remove_picture_background", return_value=b"png-bytes"):
            result = remove_person_picture_background_task(self.person.pk)

        self.assertEqual(result["status"], "complete")
        self.assertIsNone(caches["durable"].get(self.key))
