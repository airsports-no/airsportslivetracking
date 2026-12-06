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
from django.db import transaction
from django.utils import timezone

from display.utilities.traccar_factory import get_traccar_instance

logger = logging.getLogger(__name__)

# One run of the periodic task looks at no more than this many people, and gives up for this run after this many failures
# in a row (Traccar is then most likely still down, and every attempt can cost a full request timeout).
PENDING_PEOPLE_PER_RUN = 200
CONSECUTIVE_FAILURES_BEFORE_GIVING_UP = 3
TRACKER_DEVICE_KNOWN_SECONDS = 3600
# A synchronous caller (a request) that failed to register a pending person does not try that person again for this long,
# so a Traccar outage does not make every profile or current-flight request of a pending pilot wait for a timeout.
SYNCHRONOUS_RETRY_PAUSE_SECONDS = 60
PEOPLE_CURSOR_KEY = "traccar-person-devices-cursor"
TRACKER_CURSOR_KEY = "traccar-tracker-devices-cursor"
CURSOR_SECONDS = 24 * 3600
MAX_TRACKER_CANDIDATES = 5000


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
    """Idempotently make the person's app and simulator devices exist in Traccar, with the name of the ``person`` given.
    Raises on any failure. This writes whatever it is given: callers that may hold a stale person must go through
    ensure_person_devices, which re-reads the person under a lock."""
    traccar = (traccar_factory or get_traccar_instance)()
    _ensure_device(traccar, str(person), person.app_tracking_id)
    _ensure_device(traccar, str(person) + " simulator", person.simulator_tracking_id)


def is_anonymised(person) -> bool:
    """The markers display.services.account_deletion._anonymize_person leaves."""
    email = person.email or ""
    return email.startswith("internal_") and email.endswith("@airsports.no")


OK, REFUSED, UNREACHABLE, PAUSED = "ok", "refused", "unreachable", "paused"


def _attempt(person, traccar_factory=None, synchronous: bool = False) -> str:
    """
    Register the devices of the person with this pk, using ONLY the person's current state in the database.

    The person row is read with ``select_for_update`` inside a transaction that stays open across the Traccar calls.
    Account deletion changes or deletes the same row (``person.delete()`` or the anonymising ``person.save()``), and both
    need the row lock, so the two cannot interleave:
      * deletion first (uncommitted): our locking read waits, then sees the committed state, a deleted row (skipped) or an
        anonymised one (its devices are renamed to the anonymised name, which is what the healthy deletion does; the real
        name is never sent, and the mark stays False until that has succeeded);
      * us first: deletion waits for our commit (at most the Traccar timeout), then renames the devices itself in the
        Person pre_save signal;
      * the person was loaded long ago by the caller and the account was deleted in between: the stale instance is never
        used for names, only its pk.
    A rename of the person by someone else is handled the same way: we write the name that is current in the database.
    A deleted row cannot leave devices behind: the pre_delete signal removes them and fails the deletion (rolled back as a
    whole) when Traccar cannot be reached.
    ``synchronous`` callers (requests) honour and set the short failure pause, both while holding the row lock, so that
    overlapping requests do not each wait out the Traccar timeout; the periodic job passes False and is never gated.
    """
    if synchronous and cache.get(f"traccar-person-devices-failed:{person.pk}"):
        return PAUSED  # the cheap early check: no wait for a lock that the periodic retry may hold
    with transaction.atomic():
        fresh = type(person).objects.select_for_update().filter(pk=person.pk).first()
        if fresh is None:
            return OK  # deleted meanwhile: nothing to register
        if fresh.is_test_flight_person or not fresh.app_tracking_id:
            if not fresh.traccar_devices_registered:
                type(person).objects.filter(pk=fresh.pk).update(traccar_devices_registered=True)
            return OK
        failed_key = f"traccar-person-devices-failed:{fresh.pk}"
        if synchronous and cache.get(failed_key):
            return PAUSED
        try:
            register_person_devices(fresh, traccar_factory)
        except TraccarDeviceNotRegistered:
            logger.warning(f"Traccar refused the devices of {fresh}", exc_info=True)
            if synchronous:
                cache.set(failed_key, True, SYNCHRONOUS_RETRY_PAUSE_SECONDS)
            return REFUSED
        except Exception:
            logger.warning(f"Could not register the Traccar devices of {fresh}", exc_info=True)
            if synchronous:
                cache.set(failed_key, True, SYNCHRONOUS_RETRY_PAUSE_SECONDS)
            return UNREACHABLE
        if not fresh.traccar_devices_registered:
            # A queryset update: no Person signals, and nothing else of the row is touched.
            type(person).objects.filter(pk=fresh.pk).update(traccar_devices_registered=True)
    person.traccar_devices_registered = True
    return OK


def ensure_person_devices(person, traccar_factory=None, synchronous: bool = False) -> bool:
    """
    Register the person's devices and mark the person as done. Returns whether the devices are registered; on any
    failure (connection error, timeout, 401/403, 5xx) logs a warning, leaves the mark as it was and returns False. Never
    raises. A person that never gets devices (a test-flight person) is left alone. Always acts on the person's current
    state in the database, see _attempt.
    """
    if person.is_test_flight_person or not person.app_tracking_id:
        return True
    return _attempt(person, traccar_factory, synchronous) == OK


def ensure_pending_person_devices(people: Iterable, traccar_factory=None) -> None:
    """
    For the synchronous callers (the contestant save, the app's profile and current-flight requests): for each person
    whose mark is False (one attribute read for everybody else) make one attempt, which waits for Traccar for at most the
    facade's timeout. A failed attempt is remembered for SYNCHRONOUS_RETRY_PAUSE_SECONDS per person (checked and written
    under the person's row lock), so while Traccar is
    down a pending person's requests do not each wait for a timeout; the periodic job (register_pending_people) is not
    held back by this.
    """
    for person in people:
        if person is None or person.traccar_devices_registered:
            continue
        ensure_person_devices(person, traccar_factory, synchronous=True)


def _rotated(items: list, cursor):
    """The items after the cursor first, then those up to and including it (wrapping around)."""
    if cursor is None:
        return items
    return [item for item in items if item > cursor] + [item for item in items if item <= cursor]


def register_pending_people(limit: int = PENDING_PEOPLE_PER_RUN) -> tuple[int, int]:
    """
    Register the devices of the people marked False, at most ``limit`` attempts per run. Returns (registered, failed).
    Cheap when there are none (one indexed query). The run starts after the person the previous run ended on and wraps
    around, so people that keep failing cannot starve those behind them. A refusal for one person (Traccar answered, but
    not for this device) goes on to the next person; CONSECUTIVE_FAILURES_BEFORE_GIVING_UP failures of the "unreachable"
    kind in a row end the run (Traccar is most likely down, and every attempt can cost a full timeout).
    """
    from display.models import Person

    pending = list(Person.objects.filter(traccar_devices_registered=False).order_by("pk").values_list("pk", flat=True))
    if not pending:
        return 0, 0
    registered = failed = consecutive_failures = attempts = 0
    last = None
    for pk in _rotated(pending, cache.get(PEOPLE_CURSOR_KEY)):
        if attempts >= limit:
            break
        person = Person.objects.filter(pk=pk).first()
        if person is None:
            continue
        attempts += 1
        last = pk
        result = _attempt(person)
        if result == OK:
            registered += 1
            consecutive_failures = 0
            continue
        failed += 1
        consecutive_failures = consecutive_failures + 1 if result == UNREACHABLE else 0
        if consecutive_failures >= CONSECUTIVE_FAILURES_BEFORE_GIVING_UP:
            break
    if last is not None:
        cache.set(PEOPLE_CURSOR_KEY, last, CURSOR_SECONDS)
    if failed:
        logger.warning(
            f"Traccar devices: registered {registered} people, {failed} could not be registered and stay pending"
            + (f" (stopped after {consecutive_failures} unreachable in a row)" if consecutive_failures else "")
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
    """
    Ensure the hardware-tracker devices of the flights that are running or start within a day. Devices whose success is
    remembered (an hour) are skipped without counting against ``limit``, which bounds the attempts per run, and the run
    starts after the device the previous run ended on, so every eligible device gets an attempt within a bounded number
    of runs however many are already registered. Returns (ok, failed).
    """
    import datetime

    from display.models import TRACKING_DEVICE, Contestant
    from display.utilities.tracking_definitions import TrackingService

    now = timezone.now()
    device_ids = sorted(
        Contestant.objects.filter(
            tracking_service=TrackingService.TRACCAR,
            tracking_device=TRACKING_DEVICE,
            is_test_flight=False,
            tracker_start_time__lte=now + datetime.timedelta(days=1),
            finished_by_time__gte=now,
        )
        .exclude(tracker_device_id="")
        .order_by()  # the model's default ordering would make DISTINCT yield a row per device and take-off time
        .values_list("tracker_device_id", flat=True)
        .distinct()[:MAX_TRACKER_CANDIDATES]
    )
    ok = failed = consecutive_failures = attempts = 0
    last = None
    for device_id in _rotated(device_ids, cache.get(TRACKER_CURSOR_KEY)):
        if cache.get(f"traccar-tracker-device-known:{device_id}"):
            continue
        if attempts >= limit:
            break
        attempts += 1
        last = device_id
        if ensure_tracker_device(device_id, remember=True):
            ok += 1
            consecutive_failures = 0
        else:
            failed += 1
            consecutive_failures += 1
            if consecutive_failures >= CONSECUTIVE_FAILURES_BEFORE_GIVING_UP:
                break
    if last is not None:
        cache.set(TRACKER_CURSOR_KEY, last, CURSOR_SECONDS)
    if failed:
        logger.warning(
            f"Traccar tracker devices: {ok} registered, {failed} could not be registered and will be retried"
        )
    return ok, failed
