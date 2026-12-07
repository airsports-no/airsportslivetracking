"""
Tells a pilot when the take-off time they may have been given has changed (a contest manager moved the flight on the timeline,
or a scheduling run re-timed it). By e-mail, and by push notification to the phones the pilot has registered in the Airsports
app (display.services.push_notifications, which does nothing unless PUSH_NOTIFICATIONS_ENABLED).

Who is told: the pilot (first member of the crew), when they could know the old time: they booked the flight themselves, a flight
order has been generated for it (it shows the time, and is e-mailed), or the task and contest are public (the time is
shown in the app and on the public pages). Not for generated test flights, not for tasks that accept only simulator flights
(their times are bookkeeping), not for changes of less than a minute, and not when the flight is over.

One message per flight and change, however many times the flight is saved on the way: the message is queued when the
transaction commits (display.signals), a Celery task builds and sends it, and the task is skipped when another one has already
sent the message for the same new time.
"""

import contextlib
import datetime
import logging
import time
import uuid
from typing import Optional

from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.template import Context, Template

from display.models import Contestant
from display.utilities.email_templates import EMAIL_SIGNATURE, PLAIN_SIGNATURE, TAKEOFF_TIME_CHANGED_EMAIL
from display.utilities.simulator_policy import SIMULATOR_ONLY
from display.utilities.welcome_emails import FOOTER, HEADER

logger = logging.getLogger(__name__)

# A change of less than this is not worth a message
MINIMUM_CHANGE = datetime.timedelta(minutes=1)
# How long "this new time has been told" is remembered
SENT_MEMORY_SECONDS = 3600
# Making a flight order is owned by one worker at a time per flight: the owner's claim expires after this (so a worker that
# dies cannot leave it held), and another worker waits at most WAIT for it.
FLIGHT_ORDER_CLAIM_SECONDS = 180
FLIGHT_ORDER_CLAIM_WAIT_SECONDS = 120
FLIGHT_ORDER_CLAIM_POLL_SECONDS = 0.5

FIELDS_ON_THE_FLIGHT_ORDER = (
    "takeoff_time",
    "tracker_start_time",
    "finished_by_time",
    "minutes_to_starting_point",
    "adaptive_start",
    "air_speed",
    "wind_speed",
    "wind_direction",
)


def _same(a, b) -> bool:
    if isinstance(a, datetime.datetime) and isinstance(b, datetime.datetime):
        return a.replace(microsecond=0) == b.replace(microsecond=0)
    return a == b


def flight_order_fields_changed(previous: Contestant, current: Contestant) -> bool:
    """
    What a flight order shows has changed, so one made before is out of date. Once the calculator has started the finished-by
    time is moved by the calculator itself when the flight ends: that does not make the flight order out of date.
    """
    track = getattr(previous, "contestanttrack", None)
    started = track is not None and track.calculator_started
    return any(
        not _same(getattr(previous, name), getattr(current, name))
        for name in FIELDS_ON_THE_FLIGHT_ORDER
        if not (started and name == "finished_by_time")
    )


def sent_key(
    contestant_pk: int,
    old_takeoff: datetime.datetime,
    new_takeoff: datetime.datetime,
    change_id: Optional[str] = None,
) -> str:
    """
    The change itself. Every change of the take-off time gets its own id when it is made (display.signals) and keeps it for
    the retries of its task, so a retry is one message and a later change is another, also one that repeats an earlier pair of
    times (A to B, B to A, A to B). Without an id (a task queued before this existed) the pair of times is the key.
    """

    def utc(moment: datetime.datetime) -> str:
        return moment.astimezone(datetime.timezone.utc).isoformat()

    if change_id:
        return f"takeoff_time_message:{contestant_pk}:{change_id}"
    return f"takeoff_time_message:{contestant_pk}:{utc(old_takeoff)}:{utc(new_takeoff)}"


def queue_change_message(
    instance: Contestant, previous_takeoff: datetime.datetime, pilot_could_know: bool, change_id: Optional[str] = None
) -> None:
    """After the flight was saved with another take-off time: queue the message for when the transaction commits."""
    pk = instance.pk
    if not _pilot_could_know(instance, pilot_could_know):
        return

    def send_later():
        from display.tasks import notify_takeoff_time_changed

        notify_takeoff_time_changed.apply_async((pk, previous_takeoff.isoformat(), pilot_could_know, change_id))

    transaction.on_commit(send_later)


def _now() -> datetime.datetime:
    """The clock the notice reads (a test pins it)."""
    return datetime.datetime.now(datetime.timezone.utc)


def _pilot_could_know(contestant: Contestant, had_flight_order: bool) -> bool:
    return bool(contestant.self_registered or had_flight_order or contestant.navigation_task.everything_public)


def wanted(contestant: Contestant, old_takeoff: datetime.datetime, had_flight_order: bool, now: datetime.datetime) -> bool:
    """Whether the pilot is to be told that the take-off time moved from [old_takeoff] to the flight's time now."""
    if abs(contestant.takeoff_time - old_takeoff) < MINIMUM_CHANGE:
        return False
    if contestant.is_test_flight or contestant.navigation_task.simulator_policy == SIMULATOR_ONLY:
        return False
    if contestant.finished_by_time <= now:
        return False
    return _pilot_could_know(contestant, had_flight_order)


def _local(contestant: Contestant, moment: datetime.datetime) -> str:
    return moment.astimezone(contestant.navigation_task.contest.time_zone).strftime("%Y-%m-%d %H:%M %Z")


@contextlib.contextmanager
def _flight_order_owner(contestant_pk: int):
    """
    Per-flight ownership of making the flight order. generate_and_maybe_notify_flight_order replaces the flight's links, so two
    workers that both found none must not both make one: the second would delete the link the first has just e-mailed. The
    claim is a cache entry that expires by itself; it is released only by the worker that holds it. Yields whether this worker
    owns it (False after the wait: the caller then does not make a flight order and uses the one there is, if any).
    """
    key = f"takeoff_time_flight_order_owner:{contestant_pk}"
    token = uuid.uuid4().hex
    deadline = time.monotonic() + FLIGHT_ORDER_CLAIM_WAIT_SECONDS
    owned = cache.add(key, token, FLIGHT_ORDER_CLAIM_SECONDS)
    while not owned and time.monotonic() < deadline:
        time.sleep(FLIGHT_ORDER_CLAIM_POLL_SECONDS)
        owned = cache.add(key, token, FLIGHT_ORDER_CLAIM_SECONDS)
    try:
        yield owned
    finally:
        if owned and cache.get(key) == token:
            cache.delete(key)


def send_change_message(
    contestant: Contestant,
    old_takeoff: datetime.datetime,
    had_flight_order: bool,
    now: Optional[datetime.datetime] = None,
    change_id: Optional[str] = None,
) -> bool:
    """
    Tell the pilot. Returns whether anything was sent. The new flight order is made first (when the pilot had one, or booked the
    flight), so the message can link to it; without one the link is the task's page.
    """
    now = now or _now()
    if not wanted(contestant, old_takeoff, had_flight_order, now):
        return False
    pilot = contestant.team.crew.member1
    if pilot is None:
        return False
    task = contestant.navigation_task
    contest = task.contest
    link = task.tracking_link
    has_new_order = False
    if (had_flight_order or contestant.self_registered) and not contestant.awaits_required_declaration and pilot.email:
        from display.models import EmailMapLink
        from display.tasks import generate_and_maybe_notify_flight_order

        # Whether the flight order is made does not depend on whether the message was sent before: when the one there was has
        # been deleted (the time changed again) a new one is made, and when it exists (a retry) it is used as it is.
        # Generated here (the task is called as a function) without e-mailing it: this message carries the link.
        if not EmailMapLink.objects.filter(contestant=contestant).exists():
            with _flight_order_owner(contestant.pk) as owner:
                # Looked at again as the owner: the worker that owned it before us has made one, and it may be e-mailed
                # already, so it is not replaced
                if owner and not EmailMapLink.objects.filter(contestant=contestant).exists():
                    generate_and_maybe_notify_flight_order(contestant.pk, pilot.email, pilot.first_name, False)
        flight_order = EmailMapLink.objects.filter(contestant=contestant).order_by("-created_at").first()
        if flight_order is not None:
            link = flight_order.get_absolute_url()
            has_new_order = True
    # cache.add is atomic: two tasks for the same change of the same flight send one message
    if not cache.add(sent_key(contestant.pk, old_takeoff, contestant.takeoff_time, change_id), True, SENT_MEMORY_SECONDS):
        return False

    old_text, new_text = _local(contestant, old_takeoff), _local(contestant, contestant.takeoff_time)
    sent = False
    if pilot.email:
        # The product's flight order e-mail: the same header, signature, footer and send_mail path as EmailMapLink.send_email
        html = Template(HEADER + TAKEOFF_TIME_CHANGED_EMAIL).render(
            Context(
                {
                    "first_name": pilot.first_name,
                    "task": task.name,
                    "contest": contest.name,
                    "old_time": old_text,
                    "new_time": new_text,
                    "tracking_start": _local(contestant, contestant.tracker_start_time),
                    "url": link,
                    "link_text": "Open your new flight order" if has_new_order else "See the task",
                }
            )
        )
        try:
            send_mail(
                f"Your take-off time has changed: {task.name} ({contest.name})",
                f"Hi {pilot.first_name},\n\n"
                f"The take-off time of your flight in {task.name} ({contest.name}) has changed.\n\n"
                f"Was: {old_text}\nNow: {new_text}\n"
                f"Tracking window opens: {_local(contestant, contestant.tracker_start_time)}\n\n"
                f"{'Your new flight order' if has_new_order else 'The task'}: {link}\n\n"
                "The flight order you received earlier shows the old time and no longer works. "
                "If you cannot fly at the new time, contact the organisers.\n"
                f"{PLAIN_SIGNATURE}",
                None,  # defaults to the system from address, as for flight orders
                recipient_list=[pilot.email],
                html_message=html + EMAIL_SIGNATURE + FOOTER,
            )
            sent = True
        except Exception:
            logger.exception("Could not e-mail the changed take-off time of contestant %s", contestant.pk)

    from display.services.push_notifications import send_to_person

    try:
        reached = send_to_person(
            pilot,
            "Your take-off time has changed",
            f"{task.name}: take-off moved from {old_text} to {new_text}. Open Airsports for your new flight order.",
            {
                "type": "takeoff_time_changed",
                "contestant_id": str(contestant.pk),
                "navigation_task_id": str(contestant.navigation_task_id),
            },
        )
        sent = sent or reached > 0
    except Exception:
        logger.exception("Could not push the changed take-off time of contestant %s", contestant.pk)
    return sent
