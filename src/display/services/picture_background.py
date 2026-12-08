"""
Removes the background from a profile picture, on our own server (the picture does not leave our systems).

It runs in the Celery worker (display.tasks.remove_person_picture_background_task) and uses the open source rembg
library with an ONNX model file that is part of the Docker image. The model is loaded lazily, once per process, the
first time a picture is processed: importing this module costs nothing, and the web process never loads it.
"""

import io
import logging
import os
import threading
from typing import Optional

from django.conf import settings
from PIL import Image, ImageOps, UnidentifiedImageError

logger = logging.getLogger(__name__)

# A picture with more pixels than this is refused before it is decoded (a decompression bomb). A phone camera makes
# about 50 megapixels at most.
MAX_INPUT_PIXELS = 100_000_000
# Pixels that are at most this transparent (0-255) do not count as part of the subject when cropping.
ALPHA_THRESHOLD = 8
# The margin around the subject when cropping, as a fraction of the larger side of the subject.
CROP_MARGIN_FRACTION = 0.03


class PictureBackgroundError(Exception):
    """The background could not be removed. The message is written for the user."""


_session = None
_session_lock = threading.Lock()


def _model_files(model_name: str, model_dir: str) -> list:
    folder = os.path.join(os.path.expanduser(model_dir), "models", model_name)
    if not os.path.isdir(folder):
        return []
    return [name for name in os.listdir(folder) if name.endswith(".onnx")]


def _get_session():
    """The model session of this process: made on first use, never at import time."""
    global _session
    if _session is not None:
        return _session
    with _session_lock:
        if _session is None:
            model_name = settings.PICTURE_BACKGROUND_MODEL
            model_dir = settings.PICTURE_BACKGROUND_MODEL_DIR
            if model_dir:
                # rembg reads where its models are from the environment, and downloads a model that it does not find.
                # The model is part of the image, so a missing file is an error and not a download in the middle of a request.
                os.environ["REMBG_HOME"] = model_dir
                if not _model_files(model_name, model_dir):
                    raise PictureBackgroundError(
                        f"The background removal model '{model_name}' is not installed on the server."
                    )
            from rembg import new_session

            logger.info("Loading the background removal model %s", model_name)
            _session = new_session(model_name)
    return _session


def _run_model(image: Image.Image) -> Image.Image:
    """The RGBA picture (the background transparent) from an RGB picture. The only place that runs the model."""
    from rembg import remove

    return remove(image, session=_get_session())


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


def _crop_to_subject(image: Image.Image) -> Image.Image:
    alpha = image.getchannel("A").point(lambda value: 255 if value > ALPHA_THRESHOLD else 0)
    box = alpha.getbbox()
    if box is None:
        raise PictureBackgroundError("No person or other subject could be found in the picture.")
    left, top, right, bottom = box
    margin = round(max(right - left, bottom - top) * CROP_MARGIN_FRACTION)
    return image.crop(
        (
            max(0, left - margin),
            max(0, top - margin),
            min(image.width, right + margin),
            min(image.height, bottom + margin),
        )
    )


def remove_picture_background(data: bytes, max_side: Optional[int] = None) -> bytes:
    """
    PNG bytes of the picture with a transparent background, cropped to the subject with a small margin.

    The picture is scaled down to ``max_side`` (default settings.PICTURE_BACKGROUND_MAX_SIDE) pixels on its longest side
    first, so the memory that is used is bounded. Raises PictureBackgroundError, with a message for the user, if the data
    is not a readable picture or has no subject.
    """
    max_side = max_side or settings.PICTURE_BACKGROUND_MAX_SIDE
    image = _load_image(data)
    if max(image.size) > max_side:
        image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    try:
        cutout = _run_model(image)
    except PictureBackgroundError:
        raise
    except Exception as error:
        logger.exception("The background removal model failed")
        raise PictureBackgroundError("The model could not process the picture.") from error
    result = io.BytesIO()
    _crop_to_subject(cutout.convert("RGBA")).save(result, format="PNG")
    return result.getvalue()
