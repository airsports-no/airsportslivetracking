"""
The child process that runs the background removal model: ``python -I picture_background_worker.py <in> <out>``.

display.services.picture_background starts it for every picture, so the memory of the model (more than a gigabyte at
its peak) is returned to the system when it exits, and nothing stays loaded in the Celery worker. It must not import
Django or touch the database: it only needs Pillow, rembg and the model directory. It is configured by environment
variables (PICTURE_BACKGROUND_MODEL, REMBG_HOME, PICTURE_BACKGROUND_THREADS) and reports by its exit code.
"""

import os
import sys

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_NO_SUBJECT = 3
EXIT_MODEL_MISSING = 4

# Pixels that are at most this transparent (0-255) do not count as part of the subject when cropping.
ALPHA_THRESHOLD = 8
# The margin around the subject when cropping, as a fraction of the larger side of the subject.
CROP_MARGIN_FRACTION = 0.03


class NoSubjectError(Exception):
    pass


class ModelMissingError(Exception):
    pass


def model_path(model_name: str) -> str:
    """
    The file rembg 2.0.89 reads the model from: ``<home>/models/<name>/<name>.onnx``, where the home is U2NET_HOME if it
    is set, else REMBG_HOME, else $XDG_DATA_HOME/rembg, else ~/.rembg (BaseSession.rembg_home and model_dir).
    """
    if os.environ.get("U2NET_HOME"):
        home = os.path.expanduser(os.environ["U2NET_HOME"])
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        default = os.path.join(xdg, "rembg") if xdg else os.path.join("~", ".rembg")
        home = os.path.expanduser(os.environ.get("REMBG_HOME", default))
    return os.path.join(home, "models", model_name, f"{model_name}.onnx")


def _run_model(image, model_name: str, threads: int):
    """The RGBA picture (the background transparent) from an RGB picture. The only place that runs the model."""
    import onnxruntime
    from rembg import new_session, remove

    # rembg downloads a model that it does not find. The model is part of the image, so a missing file is an error,
    # whatever the directory setting is.
    if not os.path.isfile(model_path(model_name)):
        raise ModelMissingError(model_name)
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    return remove(image, session=new_session(model_name, sess_opts=options))


def crop_to_subject(image):
    alpha = image.getchannel("A").point(lambda value: 255 if value > ALPHA_THRESHOLD else 0)
    box = alpha.getbbox()
    if box is None:
        raise NoSubjectError()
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


def process_file(input_path: str, output_path: str, model_name: str, threads: int = 2) -> None:
    from PIL import Image

    with Image.open(input_path) as opened:
        image = opened.convert("RGB")
    cutout = _run_model(image, model_name, threads)
    crop_to_subject(cutout.convert("RGBA")).save(output_path, format="PNG")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print("usage: picture_background_worker.py <input> <output>", file=sys.stderr)
        return EXIT_ERROR
    model_name = os.environ.get("PICTURE_BACKGROUND_MODEL", "u2net_human_seg")
    threads = max(1, int(os.environ.get("PICTURE_BACKGROUND_THREADS", "2")))
    try:
        process_file(argv[0], argv[1], model_name, threads)
    except NoSubjectError:
        return EXIT_NO_SUBJECT
    except ModelMissingError:
        return EXIT_MODEL_MISSING
    except Exception as error:  # the parent logs what is printed here
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_ERROR
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
