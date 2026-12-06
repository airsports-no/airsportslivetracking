"""
Registering the people's (and the hardware trackers') devices in Traccar without ever depending on Traccar being up.

Traccar drops positions from a device it does not know, so a person's app and simulator devices must exist before the app
sends anything. They are registered when the person is created (display.signals.register_personal_tracker). If Traccar is
unreachable or refuses us at that moment the person is still created, with ``Person.traccar_devices_registered`` False, and
``ensure_person_devices`` makes it right later. It is called from three places: the periodic task
(display.tasks.register_pending_person_devices), when a flight is given to the person (a Contestant is saved), and when the
app asks for its profile or current flight. Nothing in this module raises because Traccar is down: a failure is logged as a
warning and reported to the caller, and the mark stays False until a registration succeeds.
"""

import logging
from typing import Iterable

from django.core.cache import cache
from django.utils import timezone

from display.utilities.traccar_factory import get_traccar_instance

logger = logging.getLogger(__name__)

# One run of the periodic task looks at no more than this many people, and gives up for this run after this many failures
# in a row (Traccar is then most likely still down, and every attempt can cost a full request timeout).
PENDING_PEOPLE_PER_RUN = 200
CONSECUTIVE_FAILURES_BEFORE_GIVING_UP = 3
TRACKER_DEVICE_KNOWN_SECONDS = 3600


class TraccarDeviceNotRegistered(Exception):
    """Traccar did not give us the device: it answered with an error status that the facade reports as no device."""


def _ensure_device(traccar, name: str, identifier: str):
    device, created = traccar.get_or_create_device(name, identifier)
    if device is None:
        raise TraccarDeviceNotRegistered(f"Traccar did not return a device for {identifier}")
    if not created and name and device.get("name") != name:
        if not traccar.update_device_name(name, identifier):
            raise TraccarDeviceNotRegistered(f"Traccar did not rename the device {identifier}")


def register_person_devices(person, traccar_factory=None) -> None:
    """Idempotently make the person's app and simulator devices exist in Traccar, with the person's current name. Raises
    on any failure; use ensure_person_devices where a failure must not propagate. ``traccar_factory`` (default
    get_traccar_instance) lets the caller supply its own way of getting the client."""
    traccar = (traccar_factory or get_traccar_instance)()
    _ensure_device(traccar, str(person), person.app_tracking_id)
    _ensure_device(traccar, str(person) + " simulator", person.simulator_tracking_id)


def ensure_person_devices(person, traccar_factory=None) -> bool:
    """
    Register the person's devices and mark the person as done. Returns whether the devices are registered; on any
    failure (connection error, timeout, 401/403, 5xx) logs a warning, leaves the mark as it was and returns False. Never
    raises. A person that never gets devices (a test-flight person) is left alone.
    """
    if person.is_test_flight_person or not person.app_tracking_id:
        return True
    try:
        register_person_devices(person, traccar_factory)
    except Exception:
        logger.warning(f"Could not register the Traccar devices of {person}", exc_info=True)
        return False
    if not person.traccar_devices_registered:
        # A queryset update: no Person signals, and nothing else of the row is touched.
        type(person).objects.filter(pk=person.pk).update(traccar_devices_registered=True)
        person.traccar_devices_registered = True
    return True


def ensure_pending_person_devices(people: Iterable, traccar_factory=None) -> None:
    """For each person whose mark is False (one attribute read for everybody else), try to make it right."""
    for person in people:
        if person is not None and not person.traccar_devices_registered:
            ensure_person_devices(person, traccar_factory)


def register_pending_people(limit: int = PENDING_PEOPLE_PER_RUN) -> tuple[int, int]:
    """Register the devices of the people marked False, at most ``limit``, oldest first. Returns (registered, failed).
    Cheap when there are none (one indexed query). Logs one warning summarising the failures."""
    from display.models import Person

    registered = failed = consecutive_failures = 0
    for person in Person.objects.filter(traccar_devices_registered=False).order_by("pk")[:limit]:
        if ensure_person_devices(person):
            registered += 1
            consecutive_failures = 0
        else:
            failed += 1
            consecutive_failures += 1
            if consecutive_failures >= CONSECUTIVE_FAILURES_BEFORE_GIVING_UP:
                break
    if failed:
        logger.warning(
            f"Traccar devices: registered {registered} people, {failed} could not be registered and stay pending "
            f"(stopped after {consecutive_failures} failures in a row)"
            if consecutive_failures >= CONSECUTIVE_FAILURES_BEFORE_GIVING_UP
            else f"Traccar devices: registered {registered} people, {failed} could not be registered and stay pending"
        )
    return registered, failed


def ensure_tracker_device(device_id: str, traccar_factory=None, remember: bool = False) -> bool:
    """
    Make a hardware tracker's device exist in Traccar (idempotent). Never raises: a failure is logged as a warning and
    returns False, and the periodic task (ensure_upcoming_tracker_devices) tries again. With ``remember`` (the periodic
    task) a success is remembered for an hour so that Traccar is not asked about the same device again and again.
    """
    known_key = f"traccar-tracker-device-known:{device_id}"
    if remember and cache.get(known_key):
        return True
    try:
        device, _ = (traccar_factory or get_traccar_instance)().get_or_create_device(device_id, device_id)
        if device is None:
            raise TraccarDeviceNotRegistered(f"Traccar did not return a device for {device_id}")
    except Exception:
        logger.warning(f"Could not register the Traccar tracker device {device_id}", exc_info=True)
        return False
    if remember:
        cache.set(known_key, True, TRACKER_DEVICE_KNOWN_SECONDS)
    return True


def ensure_upcoming_tracker_devices(limit: int = PENDING_PEOPLE_PER_RUN) -> tuple[int, int]:
    """Retry the hardware-tracker devices of the flights that are running or start within a day: the ones whose
    registration failed when the contestant was saved have no mark of their own, and this is idempotent and cheap for the
    ones that are fine (a remembered success). Returns (ok, failed)."""
    import datetime

    from display.models import Contestant
    from display.models import TRACKING_DEVICE
    from display.utilities.tracking_definitions import TrackingService

    now = timezone.now()
    device_ids = list(
        Contestant.objects.filter(
            tracking_service=TrackingService.TRACCAR,
            tracking_device=TRACKING_DEVICE,
            is_test_flight=False,
            tracker_start_time__lte=now + datetime.timedelta(days=1),
            finished_by_time__gte=now,
        )
        .exclude(tracker_device_id="")
        .values_list("tracker_device_id", flat=True)
        .distinct()[:limit]
    )
    ok = failed = consecutive_failures = 0
    for device_id in device_ids:
        if ensure_tracker_device(device_id, remember=True):
            ok += 1
            consecutive_failures = 0
        else:
            failed += 1
            consecutive_failures += 1
            if consecutive_failures >= CONSECUTIVE_FAILURES_BEFORE_GIVING_UP:
                break
    if failed:
        logger.warning(
            f"Traccar tracker devices: {ok} registered, {failed} could not be registered and will be retried"
        )
    return ok, failed
