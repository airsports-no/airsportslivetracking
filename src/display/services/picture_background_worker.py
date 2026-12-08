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


def model_files(model_name: str, model_dir: str) -> list:
    folder = os.path.join(os.path.expanduser(model_dir), "models", model_name)
    if not os.path.isdir(folder):
        return []
    return [name for name in os.listdir(folder) if name.endswith(".onnx")]


def _run_model(image, model_name: str, threads: int):
    """The RGBA picture (the background transparent) from an RGB picture. The only place that runs the model."""
    import onnxruntime
    from rembg import new_session, remove

    model_dir = os.environ.get("REMBG_HOME", "")
    # rembg downloads a model that it does not find. The model is part of the image, so a missing file is an error.
    if model_dir and not model_files(model_name, model_dir):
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
