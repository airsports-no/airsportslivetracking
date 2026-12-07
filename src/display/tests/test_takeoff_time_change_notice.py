"""
A changed take-off time removes the flight order made for the old one and tells the pilot who could know it: one e-mail and one
app notification per flight and change, queued when the transaction commits. Real e-mail is not sent: Django's test outbox is used,
and the Celery task and the push are patched.
"""

import datetime
from unittest.mock import patch

from django.core import mail
from django.core.cache import cache

from display.models import EmailMapLink
from display.services import takeoff_time_notifications as notices
from display.tests import test_schedule_contestants_safety as base
from display.utilities.simulator_policy import SIMULATOR_ONLY

FIRST = base.FIRST
minutes = base.minutes
QUEUE = "display.tasks.notify_takeoff_time_changed.apply_async"


class NoticeBase(base.SchedulingSafetyBase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("display.models.contestant.get_traccar_instance", return_value=base.TraccarMock))
        self.enterContext(patch("display.signals.get_traccar_instance", return_value=base.TraccarMock))
        self.keys = []
        # Times are shown in the contest's time zone; nothing has been told yet
        self.addCleanup(lambda: [cache.delete(key) for key in self.keys])

    def make_known_flight(self, number=1, **fields):
        """A flight whose pilot has been given the time: a flight order has been made for it."""
        flight = self.make_flight(self.teams[0], FIRST + minutes(300), number, **fields)
        EmailMapLink.objects.create(contestant=flight, orders=b"x")
        return flight

    def move(self, flight, delta):
        flight.takeoff_time += delta
        flight.tracker_start_time += delta
        flight.finished_by_time += delta
        with self.captureOnCommitCallbacks(execute=True):
            flight.save()


class TestFlightOrderIsRemoved(NoticeBase):
    def test_a_moved_flight_loses_its_flight_order(self, *_args):
        flight = self.make_known_flight()
        with patch(QUEUE):
            self.move(flight, minutes(25))
        self.assertEqual(0, EmailMapLink.objects.filter(contestant=flight).count())

    def test_a_flight_that_is_saved_unchanged_keeps_its_flight_order(self, *_args):
        flight = self.make_known_flight()
        with patch(QUEUE) as queue:
            with self.captureOnCommitCallbacks(execute=True):
                flight.save()
        self.assertEqual(1, EmailMapLink.objects.filter(contestant=flight).count())
        queue.assert_not_called()

    def test_the_calculator_ending_a_flight_does_not_remove_its_flight_order(self, *_args):
        flight = self.make_known_flight()
        track = flight.contestanttrack
        track.calculator_started = True
        track.save()
        flight = type(flight).objects.get(pk=flight.pk)
        flight.finished_by_time = flight.finished_by_time - minutes(30)
        flight.save(update_fields=["finished_by_time"])
        self.assertEqual(1, EmailMapLink.objects.filter(contestant=flight).count())

    def test_a_change_of_speed_removes_it_too(self, *_args):
        flight = self.make_known_flight()
        flight.air_speed = 80
        flight.save()
        self.assertEqual(0, EmailMapLink.objects.filter(contestant=flight).count())


class TestWhoIsTold(NoticeBase):
    def setUp(self):
        super().setUp()
        # Neither the task nor the contest is public unless a test says so
        self.navigation_task.is_public = False
        self.navigation_task.save(update_fields=["is_public"])

    def test_a_pilot_with_a_flight_order_is_told_once(self, *_args):
        flight = self.make_known_flight()
        with patch(QUEUE) as queue:
            self.move(flight, minutes(25))
        queue.assert_called_once()
        args = queue.call_args[0][0]
        self.assertEqual((flight.pk, (FIRST + minutes(300)).isoformat(), True), args[:3])
        self.assertTrue(args[3], 'every change has an id of its own')

    def test_two_saves_in_one_transaction_queue_one_message(self, *_args):
        flight = self.make_known_flight()
        with patch(QUEUE) as queue:
            flight.takeoff_time += minutes(10)
            flight.tracker_start_time += minutes(10)
            flight.finished_by_time += minutes(10)
            with self.captureOnCommitCallbacks(execute=True):
                flight.save()
                flight.takeoff_time += minutes(10)
                flight.tracker_start_time += minutes(10)
                flight.finished_by_time += minutes(10)
                flight.save()
        # The first save removed the flight order, so the second finds nobody who knew the time it replaces; a booked
        # flight would queue two, but the task sends once (TestTheMessage.test_the_same_new_time_is_told_once)
        queue.assert_called_once()
        self.assertEqual((FIRST + minutes(300)).isoformat(), queue.call_args[0][0][1])

    def test_a_pilot_who_booked_the_flight_is_told_without_a_flight_order(self, *_args):
        flight = self.make_flight(self.teams[0], FIRST + minutes(300), 1)
        type(flight).objects.filter(pk=flight.pk).update(self_registered=True)
        flight.refresh_from_db()
        with patch(QUEUE) as queue:
            self.move(flight, minutes(25))
        queue.assert_called_once()

    def test_a_flight_nobody_knew_about_is_not_announced(self, *_args):
        flight = self.make_flight(self.teams[0], FIRST + minutes(300), 1)
        with patch(QUEUE) as queue:
            self.move(flight, minutes(25))
        queue.assert_not_called()

    def test_everything_public_counts_as_published(self, *_args):
        self.navigation_task.is_public = True
        self.navigation_task.save(update_fields=["is_public"])
        flight = self.make_flight(self.teams[0], FIRST + minutes(300), 1)
        flight.refresh_from_db()
        with patch(QUEUE) as queue:
            self.move(flight, minutes(25))
        queue.assert_called_once()

    def test_a_change_of_under_a_minute_is_not_announced(self, *_args):
        flight = self.make_known_flight()
        with patch(QUEUE) as queue:
            self.move(flight, datetime.timedelta(seconds=40))
        # Queued (the second changed), but the task drops it: see the message tests
        flight.refresh_from_db()
        old = FIRST + minutes(300)
        self.assertFalse(notices.wanted(flight, old, True, FIRST))
        del queue

    def test_a_scheduling_run_queues_one_message_per_moved_flight(self, *_args):
        flights = [self.make_flight(team, FIRST + minutes(300 + 40 * i), i + 1) for i, team in enumerate(self.teams)]
        for flight in flights:
            type(flight).objects.filter(pk=flight.pk).update(self_registered=True)
        response = self.post(include_self_booked=True)
        plan = self.client.post(self.url, self.payload(include_self_booked=True, dry_run=True), format="json").data["plan"]
        self.assertEqual(200, response.status_code, response.content)
        self.assertEqual(0, len(plan["deletions"]))

        # Run again from later: every flight moves
        with patch(QUEUE) as queue:
            with self.captureOnCommitCallbacks(execute=True):
                again = self.post(
                    include_self_booked=True,
                    first_takeoff_time=(FIRST + minutes(30)).isoformat(),
                    next_takeoff_time=(FIRST + minutes(30)).isoformat(),
                )
        self.assertEqual(200, again.status_code, again.content)
        self.assertEqual(3, queue.call_count)
        self.assertEqual(3, len({call[0][0][0] for call in queue.call_args_list}))


class TestTheMessage(NoticeBase):
    def setUp(self):
        super().setUp()
        self.flight = self.make_known_flight()
        self.old = self.flight.takeoff_time
        with patch(QUEUE):
            self.move(self.flight, minutes(25))
        self.flight.refresh_from_db()
        self.keys.append(notices.sent_key(self.flight.pk, self.old, self.flight.takeoff_time))
        cache.delete(self.keys[-1])
        # a flight order was made for the new time
        self.link = EmailMapLink.objects.create(contestant=self.flight, orders=b"y")
        mail.outbox.clear()

    def send(self, **kwargs):
        with patch("display.tasks.generate_and_maybe_notify_flight_order") as generate, patch(
            "display.services.push_notifications.send_to_person", return_value=1
        ) as push:
            sent = notices.send_change_message(self.flight, self.old, True, now=FIRST, **kwargs)
        return sent, generate, push

    def test_the_email_has_old_and_new_time_contest_task_and_the_link(self, *_args):
        sent, generate, _push = self.send()

        self.assertTrue(sent)
        self.assertEqual(1, len(mail.outbox))
        message = mail.outbox[0]
        self.assertEqual(["pilot1@example.com"], message.to)
        local = self.old.astimezone(self.contest.time_zone)
        self.assertIn(local.strftime("%Y-%m-%d %H:%M"), message.body)
        self.assertIn((self.old + minutes(25)).astimezone(self.contest.time_zone).strftime("%H:%M"), message.body)
        self.assertIn("CET", message.body)  # the contest's time zone, in December
        self.assertIn(self.contest.name, message.body)
        self.assertIn(self.navigation_task.name, message.body)
        self.assertIn(self.link.get_absolute_url(), message.body)
        generate.assert_not_called()  # the flight order of the new time exists, and is the one linked
        # The product's branded template, as the flight order e-mail: header, signature and footer, and an HTML part
        html, mimetype = message.alternatives[0]
        self.assertEqual("text/html", mimetype)
        self.assertIn("Team Air Sports Live Tracking", html)
        self.assertIn(self.link.get_absolute_url(), html)
        self.assertIn("Your take-off time for", html)

    def test_the_pilot_also_gets_an_app_notification(self, *_args):
        _sent, _generate, push = self.send()

        push.assert_called_once()
        person, title, body, data = push.call_args[0]
        self.assertEqual(self.teams[0].team.crew.member1, person)
        self.assertEqual("takeoff_time_changed", data["type"])
        self.assertEqual(str(self.flight.pk), data["contestant_id"])
        self.assertIn("take-off moved", body)

    def test_the_same_new_time_is_told_once(self, *_args):
        self.assertTrue(self.send()[0])
        self.assertFalse(self.send()[0])
        self.assertEqual(1, len(mail.outbox))

    def test_nothing_is_sent_for_a_test_flight_or_a_simulator_only_task(self, *_args):
        type(self.flight).objects.filter(pk=self.flight.pk).update(is_test_flight=True)
        self.flight.refresh_from_db()
        self.assertFalse(self.send()[0])
        type(self.flight).objects.filter(pk=self.flight.pk).update(is_test_flight=False)
        self.navigation_task.simulator_policy = SIMULATOR_ONLY
        self.navigation_task.save(update_fields=["simulator_policy"])
        self.flight.refresh_from_db()
        self.assertFalse(self.send()[0])
        self.assertEqual([], mail.outbox)

    def test_nothing_is_sent_for_a_flight_that_is_over(self, *_args):
        with patch("display.services.takeoff_time_notifications.send_mail") as send_mail_mock:
            sent = notices.send_change_message(self.flight, self.old, True, now=self.flight.finished_by_time + minutes(1))
        self.assertFalse(sent)
        send_mail_mock.assert_not_called()


class TestALaterChangeBackToAnEarlierTime(NoticeBase):
    def test_a_to_b_to_c_to_b_tells_the_pilot_each_time_and_makes_the_flight_order_again(self, *_args):
        flight = self.make_known_flight()
        a = flight.takeoff_time
        b, c = a + minutes(25), a + minutes(55)
        sent = []
        for old, new in ((a, b), (b, c), (c, b)):
            type(flight).objects.filter(pk=flight.pk).update(takeoff_time=new)
            flight.refresh_from_db()
            self.keys.append(notices.sent_key(flight.pk, old, new))
            cache.delete(self.keys[-1])
            # The flight order of the earlier time is gone: the change deleted it
            EmailMapLink.objects.filter(contestant=flight).delete()
            with patch("display.tasks.generate_and_maybe_notify_flight_order") as generate, patch(
                "display.services.push_notifications.send_to_person", return_value=1
            ):
                sent.append(notices.send_change_message(flight, old, True, now=FIRST))
            generate.assert_called_once()
        self.assertEqual([True, True, True], sent)
        self.assertEqual(3, len(mail.outbox))

    def test_a_retry_of_the_same_change_is_one_message_and_makes_no_second_flight_order(self, *_args):
        flight = self.make_known_flight()
        old = flight.takeoff_time
        type(flight).objects.filter(pk=flight.pk).update(takeoff_time=old + minutes(25))
        flight.refresh_from_db()
        self.keys.append(notices.sent_key(flight.pk, old, flight.takeoff_time))
        cache.delete(self.keys[-1])
        EmailMapLink.objects.filter(contestant=flight).delete()
        with patch("display.tasks.generate_and_maybe_notify_flight_order") as generate, patch(
            "display.services.push_notifications.send_to_person", return_value=1
        ):
            first = notices.send_change_message(flight, old, True, now=FIRST)
            EmailMapLink.objects.create(contestant=flight, orders=b"z")  # what the first call made
            second = notices.send_change_message(flight, old, True, now=FIRST)
        self.assertEqual((True, False), (first, second))
        generate.assert_called_once()


class TestEveryChangeInAnHourIsTold(NoticeBase):
    """The signal, the queue, the task and the once-only cache, with nothing stubbed but the sending of the flight order."""

    def run_changes(self, times):
        flight = self.make_known_flight()
        flight_pk = flight.pk
        made = []

        def make_flight_order(contestant_pk, email, first_name, transmit_immediately=False):
            made.append(contestant_pk)
            EmailMapLink.objects.create(contestant_id=contestant_pk, orders=b"order")

        def run_task_now(args, **kwargs):
            from display import tasks

            tasks.notify_takeoff_time_changed(*args)

        sent_keys = []
        # The task reads the clock to see that the flight is not over: pinned to the fixture's time, so that the test does
        # not depend on the day it runs on. The real wanted() check and the task dispatch are not stubbed.
        with patch.object(notices, "_now", return_value=FIRST), patch(
            "display.tasks.generate_and_maybe_notify_flight_order", side_effect=make_flight_order
        ), patch(
            "display.services.push_notifications.send_to_person", return_value=1
        ), patch(QUEUE, side_effect=run_task_now) as queue:
            original = type(flight).objects.get(pk=flight_pk).takeoff_time
            for target in times:
                current = type(flight).objects.get(pk=flight_pk)
                delta = (original + minutes(target)) - current.takeoff_time
                current.takeoff_time += delta
                current.tracker_start_time += delta
                current.finished_by_time += delta
                with self.captureOnCommitCallbacks(execute=True):
                    current.save()
                # the once-only keys, for the clean-up
                sent_keys.append(queue.call_args[0][0][3] if queue.called else None)
        for change_id in filter(None, sent_keys):
            cache.delete(notices.sent_key(flight_pk, original, original, change_id))
        return flight_pk, made

    def test_a_to_b_to_c_to_b_gives_three_messages_and_a_flight_order_for_b(self, *_args):
        flight_pk, made = self.run_changes([25, 55, 25])  # A is the time it has, B is +25, C is +55

        self.assertEqual(3, len(mail.outbox))
        self.assertEqual(3, len(made))
        orders = EmailMapLink.objects.filter(contestant_id=flight_pk)
        self.assertEqual(1, orders.count())
        self.assertIn(orders.first().get_absolute_url(), mail.outbox[-1].body)

    def test_a_to_b_to_a_to_b_gives_three_messages(self, *_args):
        flight_pk, made = self.run_changes([25, 0, 25])

        self.assertEqual(3, len(mail.outbox))
        self.assertEqual(3, len(made))
        self.assertEqual(1, EmailMapLink.objects.filter(contestant_id=flight_pk).count())

    def test_a_retried_task_of_one_change_is_one_message(self, *_args):
        flight = self.make_known_flight()
        old = flight.takeoff_time
        type(flight).objects.filter(pk=flight.pk).update(takeoff_time=old + minutes(25))
        flight.refresh_from_db()
        self.keys.append(notices.sent_key(flight.pk, old, flight.takeoff_time, "change-1"))
        cache.delete(self.keys[-1])
        with patch("display.tasks.generate_and_maybe_notify_flight_order"), patch(
            "display.services.push_notifications.send_to_person", return_value=1
        ):
            first = notices.send_change_message(flight, old, True, now=FIRST, change_id="change-1")
            again = notices.send_change_message(flight, old, True, now=FIRST, change_id="change-1")
        self.assertEqual((True, False), (first, again))


class TestOneWorkerMakesTheFlightOrder(NoticeBase):
    """Two workers for two changes of one flight: the flight order one of them e-mailed is not deleted by the other."""

    def setUp(self):
        super().setUp()
        self.flight = self.make_known_flight()
        self.old = self.flight.takeoff_time
        type(self.flight).objects.filter(pk=self.flight.pk).update(takeoff_time=self.old + minutes(25))
        self.flight.refresh_from_db()
        EmailMapLink.objects.filter(contestant=self.flight).delete()
        self.addCleanup(cache.delete, f"takeoff_time_flight_order_owner:{self.flight.pk}")

    def test_a_worker_that_finds_the_order_made_meanwhile_does_not_make_another(self, *_args):
        made = []

        def make_flight_order(contestant_pk, email, first_name, transmit_immediately=False):
            made.append(contestant_pk)
            EmailMapLink.objects.create(contestant_id=contestant_pk, orders=b"order")

        # The other worker owns the claim while this one starts, and has made the order by the time it is released
        cache.set(f"takeoff_time_flight_order_owner:{self.flight.pk}", "someone-else", 60)
        waits = []

        def other_worker_finishes(seconds):
            waits.append(seconds)
            EmailMapLink.objects.create(contestant=self.flight, orders=b"theirs")
            cache.delete(f"takeoff_time_flight_order_owner:{self.flight.pk}")

        with patch.object(notices.time, "sleep", side_effect=other_worker_finishes), patch(
            "display.tasks.generate_and_maybe_notify_flight_order", side_effect=make_flight_order
        ), patch("display.services.push_notifications.send_to_person", return_value=1):
            sent = notices.send_change_message(self.flight, self.old, True, now=FIRST, change_id="c1")

        self.assertTrue(sent)
        self.assertEqual([], made, "the order the other worker made is used, not replaced")
        self.assertEqual(1, len(waits))
        self.assertEqual(1, EmailMapLink.objects.filter(contestant=self.flight).count())
        link = EmailMapLink.objects.get(contestant=self.flight)
        self.assertIn(link.get_absolute_url(), mail.outbox[-1].body)

    def test_a_claim_that_is_never_released_does_not_block_for_ever_and_is_not_overridden(self, *_args):
        cache.set(f"takeoff_time_flight_order_owner:{self.flight.pk}", "dead-worker", 600)
        with patch.object(notices, "FLIGHT_ORDER_CLAIM_WAIT_SECONDS", 0), patch(
            "display.tasks.generate_and_maybe_notify_flight_order"
        ) as generate, patch("display.services.push_notifications.send_to_person", return_value=1):
            sent = notices.send_change_message(self.flight, self.old, True, now=FIRST, change_id="c2")
        self.assertTrue(sent)  # the message goes out, with the task's page
        generate.assert_not_called()
        self.assertEqual("dead-worker", cache.get(f"takeoff_time_flight_order_owner:{self.flight.pk}"))

    def test_the_claim_is_released_after_making_the_order(self, *_args):
        with patch("display.tasks.generate_and_maybe_notify_flight_order") as generate, patch(
            "display.services.push_notifications.send_to_person", return_value=1
        ):
            notices.send_change_message(self.flight, self.old, True, now=FIRST, change_id="c3")
        generate.assert_called_once()
        self.assertIsNone(cache.get(f"takeoff_time_flight_order_owner:{self.flight.pk}"))
