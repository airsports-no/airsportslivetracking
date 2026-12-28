import datetime
import logging
import os
from typing import Optional

import redis_lock
from django.core.cache import cache, caches
from django.core.files.base import ContentFile
from django.db import connections
from django.core.exceptions import ObjectDoesNotExist
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import ValidationError as DRFValidationError
from redis.client import Redis

from display.calculators.contestant_processor import ContestantProcessor
from display.flight_order_and_maps.user_uploaded_mbtiles_publish import request_mbtiles_reload
from django.core.files.storage import default_storage
from django.utils.text import slugify
from django.utils import timezone

from display.models.contestant import Contestant
from display.models.email_map_link import EmailMapLink
from display.models.flymaster_data import FlymasterData
from display.utilities.calculator_running_utilities import is_calculator_running
from display.utilities.calculator_termination_utilities import is_termination_requested
from display.utilities.mbtiles_stitch import EmptyMBTilesError
from live_tracking_map.celery import app
from live_tracking_map.settings import REDIS_HOST, REDIS_PORT, REDIS_PASSWORD

# generate_flight_orders/map_plotter (matplotlib+cartopy), playback_tools, and
# position_processor_process are all imported lazily inside the tasks that
# actually use them, not at module scope. Every task in this module (including
# run_live_contestant_calculator below) is defined by importing this module,
# so a module-scope import here was pure cold-start tax for tasks that never
# touch plotting - it also runs in the live_calculator pool, which never
# plots anything and pays this cost on every forked worker process.

logger = logging.getLogger(__name__)


@app.task
def generate_map_async(task_id: int, contestant_id: Optional[int], map_params: dict, user_id: int):
    try:
        from display.models import NavigationTask, Contestant
        from django.contrib.auth import get_user_model
        from display.flight_order_and_maps.generate_flight_orders import embed_map_in_pdf
        from display.flight_order_and_maps.map_plotter import plot_route_within_memory_limit, MapTileRenderingDegradedError

        task = NavigationTask.objects.get(pk=task_id)
        contestant = Contestant.objects.get(pk=contestant_id) if contestant_id else None
        user = get_user_model().objects.get(pk=user_id)

        logger.info(f"Async map generation started for task {task_id}, contestant {contestant_id}")

        map_source = map_params["map_source"]
        requested_zoom_level = int(map_params["zoom_level"])
        plot_route_kwargs = dict(
            landscape=map_params["landscape"],
            contestant=contestant,
            annotations=map_params["annotations"],
            waypoints_only=map_params["waypoints_only"],
            dpi=map_params["dpi"],
            scale=int(map_params["scale"]),
            line_width=float(map_params["line_width"]),
            minute_mark_line_width=float(map_params.get("minute_mark_line_width", 0.5)),
            colour=map_params["colour"],
            include_meridians_and_parallels_lines=map_params["include_meridians_and_parallels_lines"],
            include_openaip_overlay=map_params.get("include_openaip_overlay", False),
            margins_mm=map_params.get("margin", 10),
        )

        fallback_warning = None
        try:
            map_image, zoom_level = plot_route_within_memory_limit(
                task, map_params["size"], requested_zoom_level, map_source=map_source, **plot_route_kwargs
            )
        except MapTileRenderingDegradedError:
            # "osm" is itself the fallback provider - if it's the one that's degraded, there's
            # nothing left to fall back to, so let this propagate to the outer except below.
            if map_source == "osm":
                raise
            logger.warning(
                f"Map source {map_source!r} degraded (tile fetch failures/rate limiting) for "
                f"task {task_id}, contestant {contestant_id} - retrying with the 'osm' fallback "
                f"provider."
            )
            map_image, zoom_level = plot_route_within_memory_limit(
                task, map_params["size"], requested_zoom_level, map_source="osm", **plot_route_kwargs
            )
            fallback_warning = (
                "The selected map style was temporarily unavailable due to a map tile provider "
                "issue, so a fallback map style (OpenStreetMap) was used instead."
            )
        if zoom_level < requested_zoom_level:
            zoom_warning = (
                f"Zoom level {requested_zoom_level} needs too much memory for this map, so it was made with zoom "
                f"level {zoom_level}. Choose a smaller scale or page size to keep the higher zoom level."
            )
            fallback_warning = f"{fallback_warning} {zoom_warning}" if fallback_warning else zoom_warning

        # Convert to PDF using existing logic
        from display.flight_order_and_maps.map_constants import A4
        from display.flight_order_and_maps.map_plotter import A4_WIDTH, A3_WIDTH, A4_HEIGHT, A3_HEIGHT

        margin = map_params.get("margin", 10)
        pdf = embed_map_in_pdf(
            "a4paper" if map_params["size"] == A4 else "a3paper",
            map_image.read(),
            10 * A4_WIDTH - 2 * margin if map_params["size"] == A4 else 10 * A3_WIDTH - 2 * margin,
            10 * A4_HEIGHT - 2 * margin if map_params["size"] == A4 else 10 * A3_HEIGHT - 2 * margin,
            map_params["landscape"],
        )

        # Save to storage
        filename = f"generated_maps/{task_id}/"
        if contestant:
            filename += f"contestant_{contestant_id}_{slugify(contestant.team)}.pdf"
        else:
            filename += f"task_{task_id}_{slugify(task.name)}.pdf"

        # Use timestamp to avoid cache issues
        filename = f"{filename.replace('.pdf', '')}_{int(datetime.datetime.now().timestamp())}.pdf"

        file_path = default_storage.save(filename, ContentFile(pdf))
        file_url = default_storage.url(file_path)

        # Store in cache for the status page
        cache_key = f"map_gen_result_{task_id}_{contestant_id}_{user_id}"
        result = {"status": "complete", "url": file_url}
        if fallback_warning:
            result["warning"] = fallback_warning
        cache.set(cache_key, result, timeout=3600)
        logger.info(f"Async map generation complete. URL: {file_url}")

    except ObjectDoesNotExist as e:
        # Expected race, not a bug: the task/contestant/user can be deleted between this task
        # being queued and running. Logged at warning (not exception) so it doesn't raise a
        # Sentry error for every occurrence - the caller still sees the "error" cache status.
        logger.warning(f"Async map generation skipped - object not found: {e}")
        cache_key = f"map_gen_result_{task_id}_{contestant_id}_{user_id}"
        cache.set(cache_key, {"status": "error", "message": str(e)}, timeout=3600)
    except Exception as e:
        from display.flight_order_and_maps.map_plotter import MemoryEstimationExceededError

        # Too heavy even at the lowest zoom: the organizer's settings, not a bug - the message tells them what to change
        if isinstance(e, MemoryEstimationExceededError):
            logger.warning(f"Async map generation for task {task_id} needs too much memory: {e}")
        else:
            logger.exception("Failed async map generation")
        cache_key = f"map_gen_result_{task_id}_{contestant_id}_{user_id}"
        cache.set(cache_key, {"status": "error", "message": str(e)}, timeout=3600)


def _store_generated_pdf(task_id: int, user_id: int, kind: str, name: str, pdf: bytes, warning: Optional[str] = None):
    """Saves a generated document and says where it is for whoever polls the status of ``kind`` of the task."""
    filename = f"generated_maps/{task_id}/{name}_{int(datetime.datetime.now().timestamp())}.pdf"
    file_url = default_storage.url(default_storage.save(filename, ContentFile(pdf)))
    result = {"status": "complete", "url": file_url}
    if warning:
        result["warning"] = warning
    cache.set(prepared_pdf_cache_key(task_id, user_id, kind), result, timeout=3600)
    logger.info(f"Generated {kind} document for task {task_id}: {file_url}")


def prepared_pdf_cache_key(task_id: int, user_id: int, kind: str) -> str:
    return f"prepared_pdf_{kind}_{task_id}_{user_id}"


@app.task
def generate_speed_maps_async(task_id: int, speeds: list, wind_speed: float, wind_direction: float, user_id: int):
    """One PDF with the flight order's map for each air speed in the wind (see generate_speed_maps_pdf)."""
    kind = "speed_maps"
    try:
        from display.flight_order_and_maps.generate_flight_orders import generate_speed_maps_pdf
        from display.models import NavigationTask

        task = NavigationTask.objects.get(pk=task_id)
        pdf, warning = generate_speed_maps_pdf(task, speeds, wind_speed, wind_direction)
        _store_generated_pdf(task_id, user_id, kind, f"speed_maps_{slugify(task.name)}", pdf, warning)
    except ObjectDoesNotExist as e:
        logger.warning(f"Speed maps skipped - object not found: {e}")
        cache.set(prepared_pdf_cache_key(task_id, user_id, kind), {"status": "error", "message": str(e)}, timeout=3600)
    except Exception as e:
        from display.flight_order_and_maps.map_plotter import MemoryEstimationExceededError

        # Too heavy even at the lowest zoom: the organizer's settings, not a bug - the message tells them what to change
        if isinstance(e, MemoryEstimationExceededError):
            logger.warning(f"Speed maps for task {task_id} need too much memory: {e}")
        else:
            logger.exception("Failed generating the speed maps")
        cache.set(prepared_pdf_cache_key(task_id, user_id, kind), {"status": "error", "message": str(e)}, timeout=3600)


@app.task
def generate_task_images_async(task_id: int, user_id: int):
    """One PDF with the turning point, unknown leg and observation photo images (see generate_task_images_pdf)."""
    kind = "task_images"
    try:
        from display.flight_order_and_maps.generate_flight_orders import generate_task_images_pdf
        from display.models import NavigationTask

        task = NavigationTask.objects.get(pk=task_id)
        pdf = generate_task_images_pdf(task)
        _store_generated_pdf(task_id, user_id, kind, f"images_{slugify(task.name)}", pdf)
    except ObjectDoesNotExist as e:
        logger.warning(f"Task images skipped - object not found: {e}")
        cache.set(prepared_pdf_cache_key(task_id, user_id, kind), {"status": "error", "message": str(e)}, timeout=3600)
    except ValueError as e:
        # Nothing to put in it: said to the organiser as it is
        cache.set(prepared_pdf_cache_key(task_id, user_id, kind), {"status": "error", "message": str(e)}, timeout=3600)
    except Exception as e:
        logger.exception("Failed generating the task images")
        cache.set(prepared_pdf_cache_key(task_id, user_id, kind), {"status": "error", "message": str(e)}, timeout=3600)


# The schedule of the periodic tasks is CELERY_BEAT_SCHEDULE in settings.py, run by the tracker-celery-beat deployment


@app.task
def check_smtp_credits_task():
    from display.services.smtp_credit_monitor import check_smtp_credits

    try:
        check_smtp_credits()
    except Exception:
        logger.exception("Failed checking the turboSMTP plan")


@app.task
def register_pending_person_devices():
    """Register in Traccar the devices of the people (and the hardware trackers) whose registration failed because
    Traccar was unreachable or refused us at the time. Bounded per run, and cheap when nothing is pending."""
    from display.services.person_devices import ensure_upcoming_tracker_devices, register_pending_people

    register_pending_people()
    ensure_upcoming_tracker_devices()


@app.task
def send_pilot_push_notifications():
    from display.services.push_notifications import (
        notify_not_tracking,
        notify_flight_scored,
        notify_scoring_started,
        notify_still_tracking,
        notify_upcoming_tracking_windows,
    )

    notify_upcoming_tracking_windows()
    notify_not_tracking()
    notify_scoring_started()
    notify_still_tracking()
    notify_flight_scored()


@app.task
def sweep_stale_position_queues():
    """Deletes the live position queues left behind by contestants long finished or deleted. See
    display/services/position_queue_cleanup.py."""
    from display.services.position_queue_cleanup import sweep_stale_position_queues as sweep

    sweep(
        Redis(REDIS_HOST, REDIS_PORT, 0, password=REDIS_PASSWORD),
        Redis(REDIS_HOST, REDIS_PORT, 2, password=REDIS_PASSWORD),
    )


@app.task
def debug():
    print(debug)


@app.task
def recalculate_live_data_for_contestant(contestant_pk: int):
    """
    The name the web pods sent "Recalculate live track" under before it kept the stored positions (they reset the
    flight themselves before sending it). Kept, doing the same as recalculate_contestant_keeping_stored_positions, for
    the messages sent under it while a deploy rolls out.
    """
    _recalculate_live_data(contestant_pk)


@app.task
def recalculate_contestant_keeping_stored_positions(contestant_pk: int):
    """
    "Recalculate live track" (playback_tools.playback.recalculate_live_contestant): replays the uploaded track or the
    tracker's positions, and changes nothing when there are none.

    A name of its own so that a worker still running the old code while a deploy rolls out (which deleted the stored
    positions and the uploaded track before loading from Traccar) cannot run it: it does not know the name and drops
    the message, so at worst a recalculation queued in that window does not happen (the views say "queued", not
    "done") and is asked for again; nothing is deleted.
    """
    _recalculate_live_data(contestant_pk)


def _recalculate_live_data(contestant_pk: int):
    try:
        contestant = Contestant.objects.get(pk=contestant_pk)
    except ObjectDoesNotExist:
        logger.exception("Could not find contestant for contestant key {}".format(contestant_pk))
        return
    logger.info(f"{contestant}: About to recalculate the track")
    try:
        from playback_tools.playback import recalculate_live_contestant

        recalculate_live_contestant(contestant)
    except:
        logger.exception("Exception in recalculate_live_contestant")


@app.task
def recalculate_existing_positions(contestant_pk: int):
    """
    "Recalculate with new start time": replays the replacement flight's uploaded track or, without one, its stored
    positions (playback_tools.playback.recalculate_from_existing_positions_sync). The old code under this name
    replayed the stored positions as well, so a worker still running it during a deploy deletes nothing either.
    """
    try:
        contestant = Contestant.objects.get(pk=contestant_pk)
    except ObjectDoesNotExist:
        logger.exception("Could not find contestant for contestant key {}".format(contestant_pk))
        return
    logger.info(f"{contestant}: About to recalculate from existing positions")
    try:
        from playback_tools.playback import recalculate_from_existing_positions_sync

        recalculate_from_existing_positions_sync(contestant)
    except:
        logger.exception("Exception in recalculate_existing_positions")


@app.task(queue="live_calculator")
def run_live_contestant_calculator(contestant_pk: int):
    """
    Runs a contestant's live-tracking calculator to completion. Dispatched
    from add_positions_to_calculator (position_processor_process.py) onto a
    dedicated queue/worker pool, replacing the previous one-Kubernetes-Job-
    per-contestant model. CELERY_TASK_ACKS_LATE/CELERY_TASK_REJECT_ON_WORKER_LOST
    (settings.py) mean a worker dying mid-task (Spot preemption, a worker-pool
    deploy) gets this task requeued onto another worker automatically;
    ContestantProcessor's idempotent-restart handling (see
    contestant_processor.py and the ScoreLogEntry idempotency constraint)
    makes that resume safe.

    That requeue-on-worker-loss path is also why this needs an explicit
    running check: the broker's visibility timeout can redeliver a message
    for a task that is, in fact, still running (see
    CELERY_BROKER_TRANSPORT_OPTIONS in settings.py), and a worker restart used
    to call restore_all_unacknowledged_messages() unconditionally on boot,
    requeueing every in-flight task cluster-wide. Without the check below,
    either of those turns into a second ContestantProcessor racing the first
    one on the same contestant.
    """
    try:
        contestant = Contestant.objects.get(pk=contestant_pk)
    except ObjectDoesNotExist:
        logger.warning(f"Attempting to start calculator for non-existent contestant {contestant_pk}")
        return
    if contestant.contestanttrack.calculator_finished or is_termination_requested(contestant_pk):
        logger.warning(f"Attempting to start calculator for terminated contestant {contestant}")
        return
    if is_calculator_running(contestant_pk):
        logger.info(f"Calculator already running for {contestant}, ignoring redelivered/duplicate dispatch")
        return
    try:
        contestant_processor = ContestantProcessor(contestant, live_processing=True)
    except (DjangoValidationError, DRFValidationError) as exc:
        logger.warning(f"Refusing to start calculator for contestant {contestant_pk}: {exc}")
        return
    contestant_processor.run()


@app.task
def import_gpx_track(contestant_pk: int, gpx_file: str):
    try:
        contestant = Contestant.objects.get(pk=contestant_pk)
    except ObjectDoesNotExist:
        logger.exception("Could not find contestant for contestant key {}".format(contestant_pk))
        return
    logger.info(f"{contestant}: About to insert GPX file")
    from display.services.gpx_import_status import clear_gpx_import_failure, record_gpx_import_failure

    clear_gpx_import_failure(contestant_pk)
    try:
        from playback_tools.playback import insert_gpx_file

        insert_gpx_file(contestant, gpx_file.encode("utf-8"))
    except Exception as error:
        logger.exception("Exception in import_gpx_track")
        record_gpx_import_failure(contestant_pk, f"{type(error).__name__}: {error}"[:300])


def append_cache_dict(cache_key, dict_key, value):
    conn = Redis(REDIS_HOST, REDIS_PORT, 2, password=REDIS_PASSWORD)
    base = cache_key
    with redis_lock.Lock(conn, f"{base}_lock"):
        dictionary = cache.get(cache_key) or {}
        dictionary[dict_key] = value
        cache.set(cache_key, dictionary)


@app.task
def generate_and_maybe_notify_flight_order(
    contestant_pk: int, email: str, first_name: str, transmit_immediately: bool = False
):
    from display.services.flight_order_status import (
        MARKER_DONE,
        MARKER_FAILED,
        MARKER_QUEUED,
        MARKER_RUNNING,
        REASON_GENERIC,
        REASON_MAIL_NOT_SENT,
        REASON_TOO_LARGE,
        read_flight_order_state,
        record_flight_order_state,
    )

    try:
        try:
            contestant = Contestant.objects.get(pk=contestant_pk)
        except ObjectDoesNotExist:
            # Expected race, not a bug: the contestant can be deleted/renumbered between this
            # task being queued and running. Already handled by returning below - logged at
            # warning (not exception) so it doesn't raise a Sentry error for every occurrence.
            logger.warning("Could not find contestant for contestant key {}".format(contestant_pk))
            return
        logger.info(f"Generating flight order for {contestant}")
        started = datetime.datetime.now(datetime.timezone.utc)
        record_flight_order_state(contestant.pk, MARKER_RUNNING)
        append_cache_dict(f"completed_flight_orders_map_{contestant.navigation_task.pk}", contestant.pk, False)
        mail_not_sent = False
        try:
            from display.flight_order_and_maps.generate_flight_orders import generate_flight_orders

            orders = generate_flight_orders(contestant)
            for c in connections.all():
                c.close_if_unusable_or_obsolete()
            contestant.emailmaplink_set.all().delete()
            mail_link = EmailMapLink.objects.create(contestant=contestant, orders=bytes(orders))
            queued_since = read_flight_order_state(contestant.pk)
            if (
                queued_since
                and queued_since["state"] == MARKER_QUEUED
                and datetime.datetime.fromisoformat(queued_since["at"]) > started
            ):
                # The declaration changed while this was made and a newer flight order is queued: this one shows the old
                # declaration, so it is not offered (or sent) and the newer run makes the real one.
                mail_link.delete()
                return
            if transmit_immediately:
                try:
                    mail_link.send_email(email, first_name)
                except Exception as mail_error:
                    # The flight order exists and can be downloaded: only the e-mail failed, so it is not a failed
                    # flight order. Logged as an exception, so it is reported as before.
                    logger.exception(f"Exception sending the flight order e-mail of contestant {contestant_pk}")
                    append_cache_dict(
                        f"transmit_failed_flight_orders_map_{contestant.navigation_task.pk}",
                        contestant.pk,
                        str(mail_error),
                    )
                    mail_not_sent = True
        except Exception as e:
            append_cache_dict(
                f"generate_failed_flight_orders_map_{contestant.navigation_task.pk}", contestant.pk, str(e)
            )
            raise
        for c in connections.all():
            c.close_if_unusable_or_obsolete()
        append_cache_dict(f"completed_flight_orders_map_{contestant.navigation_task.pk}", contestant.pk, True)
        record_flight_order_state(contestant.pk, MARKER_DONE, REASON_MAIL_NOT_SENT if mail_not_sent else None)
    except Exception as e:
        from display.flight_order_and_maps.map_plotter import MemoryEstimationExceededError

        # Too heavy even at the lowest zoom: the flight order configuration, not a bug (recorded as failed above)
        if isinstance(e, MemoryEstimationExceededError):
            logger.warning(f"Flight order for contestant {contestant_pk} needs too much memory: {e}")
            record_flight_order_state(contestant_pk, MARKER_FAILED, REASON_TOO_LARGE)
        else:
            logger.exception("Exception in generate_flight_order")
            record_flight_order_state(contestant_pk, MARKER_FAILED, REASON_GENERIC)


@app.task
def notify_flight_order(contestant_pk: int, email: str, first_name: str):
    try:
        try:
            contestant = Contestant.objects.get(pk=contestant_pk)
        except ObjectDoesNotExist:
            logger.exception("Could not find contestant for contestant key {}".format(contestant_pk))
            return
        try:
            mail_link = EmailMapLink.objects.filter(contestant=contestant).first()
            if mail_link is None:
                # notify_flight_order is dispatched independently of generate_flight_order
                # (see broadcast_navigation_task_orders in views_api.py, which resends orders
                # to already-selected contestants) - if the flight order was never generated
                # for this contestant, or its EmailMapLink was deleted by a later regeneration
                # racing with this call, there is nothing to send. Fail with a clear message
                # instead of the opaque AttributeError previously raised by calling
                # send_email on None.
                raise ValueError(
                    f"No flight order has been generated yet for contestant {contestant_pk}"
                )
            mail_link.send_email(email, first_name)
            from display.services.flight_order_status import clear_mail_not_sent

            clear_mail_not_sent(contestant_pk)
        except Exception as e:
            append_cache_dict(
                f"transmit_failed_flight_orders_map_{contestant.navigation_task.pk}", contestant.pk, str(e)
            )
            raise
        for c in connections.all():
            c.close_if_unusable_or_obsolete()
        append_cache_dict(f"transmitted_flight_orders_map_{contestant.navigation_task.pk}", contestant.pk, True)
    except:
        logger.exception("Exception in notify_flight_order")


@app.task
def send_squadron_invitation_email_task(invitation_pk: int):
    from display.models import SquadronInvitation
    from display.services.squadron_emails import send_squadron_invitation_email

    invitation = SquadronInvitation.objects.select_related("squadron", "invited_by").filter(pk=invitation_pk).first()
    if invitation is None:
        return
    try:
        send_squadron_invitation_email(invitation)
    except Exception:
        # The invitation exists and is shown in the app whatever happens to the mail
        logger.exception(f"Failed sending the squadron invitation e-mail for invitation {invitation_pk}")


@app.task(bind=True, max_retries=3)
def send_signup_notice_email_task(self, email: str, kind: str, login_url: str, reset_url: str):
    """
    The mail for somebody who signed up with an address that already has an account (see signup_notices). A failure
    before anything was sent (the link could not be made) is retried; a failure of the mail itself is not, because the
    server may have accepted it. Only exception types are logged: their messages can contain the address.
    """
    from display.services.signup_notices import FINISH_SETUP, send_signup_notice

    if kind == FINISH_SETUP:
        try:
            from firebase_admin import auth
            from display.auth_backends import FirebaseMigrationBackend

            FirebaseMigrationBackend()._initialize_firebase()
            reset_url = auth.generate_password_reset_link(email)
        except Exception as exc:
            logger.error("Could not make the link for a signup notice: %s", type(exc).__name__)
            if self.request.retries >= self.max_retries:
                return
            # No exc passed: Celery logs and re-raises that, and its text can contain the address
            raise self.retry(countdown=60 * 2**self.request.retries)
    try:
        send_signup_notice(email, kind, login_url, reset_url)
    except Exception as exc:
        logger.error("Failed sending a signup notice e-mail: %s", type(exc).__name__)


@app.task
def send_manager_notification_task(contestant_pk: int, kind: str):
    from display.services.manager_notifications import send_manager_notification

    contestant = (
        Contestant.objects.select_related(
            "navigation_task__contest", "team__crew__member1", "team__crew__member2", "team__aeroplane", "contestanttrack"
        )
        .filter(pk=contestant_pk)
        .first()
    )
    if contestant is None:
        return
    try:
        send_manager_notification(contestant, kind)
    except Exception:
        logger.exception(f"Failed sending the {kind} notification to the managers for contestant {contestant_pk}")


@app.task
def delete_old_flight_orders():
    EmailMapLink.objects.filter(
        contestant__finished_by_time__lt=datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=5)
    ).delete()


@app.task
def generate_editable_route_thumbnail(editable_route_id: int):
    from display.models import EditableRoute

    try:
        editable_route = EditableRoute.objects.get(pk=editable_route_id)
    except EditableRoute.DoesNotExist:
        logger.warning(f"EditableRoute {editable_route_id} no longer exists, skipping thumbnail generation")
        return

    editable_route.update_thumbnail()


@app.task
def process_user_uploaded_map(map_id: int):
    """
    Generate the thumbnail and detect the zoom range for a newly uploaded or updated UserUploadedMap.

    Heavy mbtiles processing (streaming the file locally, stitching tiles into a thumbnail image) is run
    out-of-band to avoid blocking the gunicorn request worker and exceeding its memory/timeout limits.
    """
    from display.models import UserUploadedMap

    try:
        instance = UserUploadedMap.objects.get(pk=map_id)
    except UserUploadedMap.DoesNotExist:
        logger.warning(f"UserUploadedMap {map_id} no longer exists, skipping processing")
        return

    try:
        instance.clear_local_file_path()
        content, minimum_zoom, maximum_zoom = instance.create_thumbnail()
        filename = os.path.split(instance.map_file.name)[1] + "_thumbnail.png"
        try:
            instance.thumbnail.save(filename, ContentFile(content.getvalue()), save=False)
        except Exception:
            logger.exception(f"Failed saving thumbnail for UserUploadedMap {map_id}")
        instance.minimum_zoom_level = minimum_zoom
        instance.maximum_zoom_level = maximum_zoom
        try:
            minimum_longitude, minimum_latitude, maximum_longitude, maximum_latitude = instance.get_bounds()
            instance.minimum_longitude = minimum_longitude
            instance.minimum_latitude = minimum_latitude
            instance.maximum_longitude = maximum_longitude
            instance.maximum_latitude = maximum_latitude
        except Exception:
            logger.exception(f"Failed reading bounds for UserUploadedMap {map_id}")
        if not minimum_zoom <= instance.default_zoom_level <= maximum_zoom:
            clamped = max(minimum_zoom, min(instance.default_zoom_level, maximum_zoom))
            logger.warning(
                f"Clamping default_zoom_level for UserUploadedMap {map_id} from "
                f"{instance.default_zoom_level} to {clamped} (map supports [{minimum_zoom}, {maximum_zoom}])"
            )
            instance.default_zoom_level = clamped
        if instance.published_relative_path and instance.published_service_key:
            service_key = instance.published_service_key
            relative_path = instance.published_relative_path
        else:
            service_key = instance.default_service_key
            relative_path = instance.default_published_relative_path
        instance.published_service_key = service_key
        instance.published_relative_path = relative_path
        instance.published_at = timezone.now()
        request_mbtiles_reload()
        instance.processing_status = UserUploadedMap.PROCESSING_READY
        instance.processing_error = ""
        instance.save()
    except EmptyMBTilesError as ex:
        # A bad upload, not a fault in the system: tell the user, do not raise an error report
        logger.warning(f"UserUploadedMap {map_id} has no tiles")
        UserUploadedMap.objects.filter(pk=map_id).update(
            processing_status=UserUploadedMap.PROCESSING_FAILED,
            processing_error=f"{ex}. Check that the file is a valid mbtiles file with tiles in it.",
        )
    except Exception as ex:
        logger.exception(f"Failed processing UserUploadedMap {map_id}")
        UserUploadedMap.objects.filter(pk=map_id).update(
            processing_status=UserUploadedMap.PROCESSING_FAILED,
            processing_error=f"Failed reading mbtiles file: {ex}",
        )


@app.task
def process_flymaster_file(file_data: str):
    from display.flymaster_position_builder import build_positions_from_flymaster
    from position_processor_process import add_positions_to_calculator

    contestant, identifier, positions = build_positions_from_flymaster(file_data)
    if contestant is not None:
        add_positions_to_calculator(contestant, positions)
    if len(positions) > 0:
        FlymasterData.objects.create(identifier=identifier, timestamp=positions[0]["device_time"], data=file_data)
        if not contestant:
            logger.info(
                f"Could not find contestant for fly master identifier {identifier} at timestamp {positions[0]["device_time"]}"
            )


@app.task
def generate_flight_summary(summary_pk: int):
    from display.models import FlightSummary
    from display.services.flight_summaries import generate

    summary = (
        FlightSummary.objects.select_related("contestant__navigation_task__contest", "contestant__contestanttrack")
        .filter(pk=summary_pk, status=FlightSummary.STATUS_PENDING)
        .first()
    )
    if summary is None:
        return
    try:
        generate(summary)
    except Exception:
        logger.exception(f"Failed generating flight summary {summary_pk}")
        FlightSummary.objects.filter(pk=summary_pk).update(
            status=FlightSummary.STATUS_FAILED, error="The summary could not be written."
        )


def person_picture_background_cache_key(person_id: int, job_id: str) -> str:
    return f"person_picture_background_{person_id}_{job_id}"


# A hung inference must not block the only worker process for ever (the soft limit ends the task with an error that the
# user can read, the hard limit kills it if it does not stop by itself).
PICTURE_BACKGROUND_SOFT_TIME_LIMIT_SECONDS = 120
PICTURE_BACKGROUND_TIME_LIMIT_SECONDS = 150


@app.task(
    soft_time_limit=PICTURE_BACKGROUND_SOFT_TIME_LIMIT_SECONDS, time_limit=PICTURE_BACKGROUND_TIME_LIMIT_SECONDS
)
def remove_person_picture_background_task(person_id: int, job_id: str = "") -> dict:
    """
    Removes the background from the profile picture of the person and replaces the picture with the result (the old
    file stays where it is). The outcome, ``{"status": "complete", "picture": url}`` or ``{"status": "error", "message":
    ...}``, is also stored for the status endpoint (ContestViewSet.remove_person_picture_background_status) to give to
    the page that is waiting for it.
    """
    from celery.exceptions import SoftTimeLimitExceeded

    from display.models import Person
    from display.services.picture_background import PictureBackgroundError, remove_picture_background

    def finish(result: dict) -> dict:
        if job_id:
            # The durable cache: the default one is cleared whenever the position processor starts
            caches["durable"].set(person_picture_background_cache_key(person_id, job_id), result, timeout=3600)
        return result

    person = Person.objects.filter(pk=person_id).first()
    if person is None:
        return finish({"status": "error", "message": "The person does not exist any more."})
    if not person.picture:
        return finish({"status": "error", "message": "The person has no profile picture."})
    try:
        with person.picture.open("rb") as picture_file:
            data = picture_file.read()
        png = remove_picture_background(data)
    except PictureBackgroundError as error:
        logger.warning("Background removal for person %s failed: %s", person_id, error)
        return finish({"status": "error", "message": str(error)})
    except SoftTimeLimitExceeded:
        logger.error("Background removal for person %s took too long", person_id)
        return finish({"status": "error", "message": "It took too long. Try a smaller picture."})
    except (OSError, ValueError):
        logger.exception("Could not read the picture of person %s", person_id)
        return finish({"status": "error", "message": "The picture file could not be read."})
    try:
        stem = os.path.splitext(os.path.basename(person.picture.name))[0]
        person.picture.save(f"nobg_{stem}.png", ContentFile(png), save=False)
        person.save(update_fields=["picture"])
    except SoftTimeLimitExceeded:
        return finish({"status": "error", "message": "It took too long. Try a smaller picture."})
    except Exception:
        logger.exception("Could not save the picture of person %s", person_id)
        return finish({"status": "error", "message": "The new picture could not be saved."})
    return finish({"status": "complete", "picture": person.picture.url})
