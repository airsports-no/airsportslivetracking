"""
Removes the background from a profile picture, on our own server (the picture does not leave our systems).

It runs in the Celery worker (display.tasks.remove_person_picture_background_task). The picture is checked and
scaled down here, and the model runs in a short-lived child process (display.services.picture_background_worker, which
uses the open source rembg library with an ONNX model file that is part of the Docker image): the memory of the model is
returned to the system when the child exits, and if the system kills the child for memory the worker survives.
"""

import io
import logging
import os
import subprocess
import sys
import tempfile

from django.conf import settings
from PIL import Image, ImageOps, UnidentifiedImageError

from display.services import picture_background_worker as worker

logger = logging.getLogger(__name__)

# A picture with more pixels than this is refused before it is decoded (a decompression bomb). A phone camera makes
# about 50 megapixels at most.
MAX_INPUT_PIXELS = 100_000_000
# The child is stopped after this many seconds. It must be less than the soft time limit of the task.
CHILD_TIMEOUT_SECONDS = 100
WORKER_SCRIPT = worker.__file__


class PictureBackgroundError(Exception):
    """The background could not be removed. The message is written for the user."""


def _load_image(data: bytes) -> Image.Image:
    if not data:
        raise PictureBackgroundError("The picture is empty.")
    try:
        with Image.open(io.BytesIO(data)) as opened:
            width, height = opened.size
            if width * height > MAX_INPUT_PIXELS:
                raise PictureBackgroundError(
                    f"The picture is too large ({width} x {height} pixels). Upload a smaller version."
                )
            opened.load()
            image = ImageOps.exif_transpose(opened)
            image.load()
    except PictureBackgroundError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as error:
        raise PictureBackgroundError("The file is not a picture that can be read.") from error
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        flattened = Image.new("RGB", rgba.size, (255, 255, 255))
        flattened.paste(rgba, mask=rgba.getchannel("A"))
        return flattened
    return image.convert("RGB")


def _child_environment() -> dict:
    environment = dict(os.environ)
    environment["PICTURE_BACKGROUND_MODEL"] = settings.PICTURE_BACKGROUND_MODEL
    environment["PICTURE_BACKGROUND_THREADS"] = str(settings.PICTURE_BACKGROUND_THREADS)
    if settings.PICTURE_BACKGROUND_MODEL_DIR:
        environment["REMBG_HOME"] = settings.PICTURE_BACKGROUND_MODEL_DIR
    return environment


def _run_in_child(input_path: str, output_path: str) -> None:
    """Runs the model on the file in a child process; the result is the PNG file at output_path."""
    try:
        # -I: no script directory or user site on the path, and no Django: the child only needs Pillow and rembg
        completed = subprocess.run(
            [sys.executable, "-I", WORKER_SCRIPT, input_path, output_path],
            env=_child_environment(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=CHILD_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise PictureBackgroundError("It took too long. Try a smaller picture.") from error
    except OSError as error:
        logger.exception("The background removal process could not be started")
        raise PictureBackgroundError("The model could not be started.") from error
    code = completed.returncode
    if code == worker.EXIT_OK:
        return
    if code == worker.EXIT_NO_SUBJECT:
        raise PictureBackgroundError("No person or other subject could be found in the picture.")
    if code == worker.EXIT_MODEL_MISSING:
        raise PictureBackgroundError(
            f"The background removal model '{settings.PICTURE_BACKGROUND_MODEL}' is not installed on the server."
        )
    if code < 0 or code == 137:  # killed by a signal, most likely the kernel for lack of memory
        logger.error("The background removal process was killed (exit code %s)", code)
        raise PictureBackgroundError("There is not enough memory on the server right now. Try again later.")
    logger.error(
        "The background removal process failed (exit code %s): %s",
        code,
        completed.stderr.decode("utf-8", "replace")[-2000:],
    )
    raise PictureBackgroundError("The model could not process the picture.")


def remove_picture_background(data: bytes, max_side: int = 0) -> bytes:
    """
    PNG bytes of the picture with a transparent background, cropped to the subject with a small margin.

    The picture is scaled down to ``max_side`` (default settings.PICTURE_BACKGROUND_MAX_SIDE) pixels on its longest side
    first, so the memory that is used is bounded. Raises PictureBackgroundError, with a message for the user, if the data
    is not a readable picture, has no subject or could not be processed.
    """
    max_side = max_side or settings.PICTURE_BACKGROUND_MAX_SIDE
    image = _load_image(data)
    if max(image.size) > max_side:
        image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    with tempfile.TemporaryDirectory(prefix="picture_background_") as directory:
        input_path = os.path.join(directory, "input.png")
        output_path = os.path.join(directory, "output.png")
        image.save(input_path, format="PNG")
        del image
        _run_in_child(input_path, output_path)
        if not os.path.exists(output_path):
            raise PictureBackgroundError("The model did not give a picture.")
        with open(output_path, "rb") as result:
            return result.read()
