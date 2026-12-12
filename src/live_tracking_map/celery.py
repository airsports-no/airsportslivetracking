import gc
from logging.config import dictConfig
import os

import logging
import sys
from pathlib import Path

from celery import Celery

# set the default Django settings module for the 'celery' program.
from celery.signals import after_setup_logger, worker_before_create_process, worker_ready, worker_shutdown

from live_tracking_map.celery_bootstrap import LivenessProbe
import log_configuration

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "live_tracking_map.settings")

# The scheduler (tracker-celery-beat) only sends task names from CELERY_BEAT_SCHEDULE and never runs a task. Without
# celery's Django integration it reads the settings but does not set Django up, so none of the application code
# (models, admin, matplotlib through the task modules) is loaded: about 120MB instead of 410MB. Skipping
# autodiscover_tasks alone is not enough, django.setup() imports display.tasks all the same.
BEAT_ONLY = bool(os.environ.get("CELERY_BEAT_ONLY"))

app = Celery("live_tracking_map", fixups=[]) if BEAT_ONLY else Celery("live_tracking_map")
if BEAT_ONLY:
    # The Django integration is also what keeps the source directory on the import path, which the logging
    # configuration needs (utilities.logging_filters)
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Using a string here means the worker doesn't have to serialize
# the configuration object to child processes.
# - namespace='CELERY' means all celery-related configuration keys
#   should have a `CELERY_` prefix.
app.config_from_object("django.conf:settings", namespace="CELERY")

# Load task modules from all registered Django app configs.
if not BEAT_ONLY:
    app.autodiscover_tasks()

# Add liveness probe for k8s
app.steps["worker"].add(LivenessProbe)


@after_setup_logger.connect()
def logger_setup_handler(logger, **kwargs):
    dictConfig(log_configuration.LOG_CONFIGURATION)
    logging.info("My log handler connected -> Global Logging")


# Set CELERY_GC_FREEZE=0 to switch the freeze below off.
GC_FREEZE = os.environ.get("CELERY_GC_FREEZE", "1") not in ("0", "false", "False", "")


def freeze_gc_before_fork(**_):
    """Move everything the parent has allocated into the garbage collector's permanent generation.

    Measured in production on a live-calculator pod (prefork, 12 children): the parent holds 285MB Shared_Dirty after
    importing Django and the application, and a child that never ran a task still had 165MB Private_Dirty (167MB
    Shared_Dirty), a child running a calculator about 196MB. Most of that is copy-on-write breakage, not task data:
    the child's cyclic garbage collector writes to the gc header of every inherited object when it traverses it, and
    each write copies the whole 4kB page. Frozen objects are not traversed, so those pages stay shared.

    Hooked on worker_before_create_process, which the prefork pool sends in the parent before every fork (celery
    concurrency/asynpool.py _create_worker_process), also for children that replace a crashed or recycled one. We
    freeze each time rather than once: it is cheap, and it also covers modules imported lazily since the previous
    fork. We collect first so that parent garbage is not frozen for good (celery itself does a gc.collect() right
    after this signal, which would then find nothing in the frozen objects). gc.disable() in the parent is not worth
    it: the parent allocates little once running and children would have to re-enable it.

    Objects in the permanent generation are never collected, which is fine for startup objects that live as long as
    the process; the only cost is that cyclic garbage that becomes unreachable later is leaked in the parent.
    """
    gc.collect()
    gc.freeze()


# Only the prefork pool sends this signal, so beat and the other pools are unaffected.
if GC_FREEZE and not BEAT_ONLY:
    worker_before_create_process.connect(freeze_gc_before_fork, weak=False)


@app.task(bind=True)
def debug_task(self):
    print(f"Request: {self.request!r}")


# File for validating worker readiness
READINESS_FILE = Path("/tmp/celery_ready")


@worker_ready.connect
def worker_ready(**_):
    READINESS_FILE.touch()


@worker_shutdown.connect
def worker_shutdown(**_):
    READINESS_FILE.unlink(missing_ok=True)
