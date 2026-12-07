"""
The signup page answers a valid submission the same whether or not the address has an account, so it cannot be used to
find out who is registered. An address that already has an account is sent a message instead (see
display/services/signup_notices.py), at most once a day.
"""

import logging
import time
from unittest.mock import MagicMock, patch

from django.core import mail, signing
from django.core.cache import cache, caches
from django.test import TestCase, override_settings
from django.urls import reverse
from firebase_admin import auth

from display.services import signup_notices
from display.utilities import signup_protection

LOCMEM = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "signup-probing-tests"},
    "durable": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "signup-probing-durable"},
}


@override_settings(CACHES=LOCMEM)
class TestSignupDoesNotRevealRegisteredAddresses(TestCase):
    def setUp(self):
        cache.clear()
        caches["durable"].clear()
        self.url = reverse("signup")
        mail.outbox = []

    def data(self, **overrides):
        data = {
            "first_name": "Jane",
            "last_name": "Doe",
            "email": "jane.doe@example.com",
            "country": "NO",
            "form_started": signing.dumps(int(time.time()) - 30, salt=signup_protection.SALT),
            "website": "",
        }
        data.update(overrides)
        return data

    def post(self, data, exists=False, verified=True, ip="203.0.113.7"):
        """Posts the form; with exists=True Firebase says the address is taken. Returns response, create_user, delay."""
        response_ok = MagicMock()
        response_ok.json.return_value = {"idToken": "token"}
        create_user = MagicMock()
        if exists:
            create_user.side_effect = auth.EmailAlreadyExistsError("EMAIL_EXISTS", None, None)
        existing = MagicMock(email_verified=verified)
        with (
            patch("display.auth_backends.FirebaseMigrationBackend._initialize_firebase"),
            patch("firebase_admin.auth.create_user", create_user),
            patch("firebase_admin.auth.get_user_by_email", return_value=existing),
            patch("requests.post", return_value=response_ok),
            patch("display.tasks.send_signup_notice_email_task.delay") as delay,
        ):
            response = self.client.post(self.url, data, REMOTE_ADDR=ip)
        return response, create_user, delay

    def test_a_new_and_a_registered_address_get_the_same_answer(self):
        new, _, new_delay = self.post(self.data())
        caches["durable"].clear()  # the once-a-day claim of the first
        taken, _, taken_delay = self.post(self.data(), exists=True)
        self.assertEqual(new.status_code, taken.status_code)
        self.assertEqual(new.get("Location"), taken.get("Location"))
        self.assertEqual(new.content, taken.content)
        self.assertTemplateUsed(taken, "registration/signup_success.html")
        self.assertNotContains(taken, "already exists")
        new_delay.assert_called_once()
        taken_delay.assert_called_once()

    def test_a_new_address_is_sent_the_choose_a_password_message_and_the_account_has_a_random_password(self):
        _, create_user, delay = self.post(self.data())
        self.assertEqual(delay.call_args.args[:2], ("jane.doe@example.com", "finish_setup"))
        self.assertGreaterEqual(len(create_user.call_args.kwargs["password"]), 40)
        self.assertEqual(create_user.call_args.kwargs["display_name"], "Jane Doe")

    def test_the_form_has_no_password_field(self):
        response = self.client.get(self.url)
        self.assertNotContains(response, 'type="password"')
        self.assertContains(response, 'name="email"')
        self.assertContains(response, 'name="form_started"')

    def test_the_unverified_account_gets_the_same_answer_and_the_same_message_as_a_new_one(self):
        new, _, new_delay = self.post(self.data())
        caches["durable"].clear()
        taken, _, taken_delay = self.post(self.data(), exists=True, verified=False)
        self.assertEqual((new.status_code, new.content), (taken.status_code, taken.content))
        self.assertEqual(new_delay.call_args, taken_delay.call_args)

    def test_nothing_that_goes_wrong_with_the_notice_changes_the_answer(self):
        new, _, _ = self.post(self.data())
        reference = (new.status_code, new.content)
        for exists in (False, True):
            caches["durable"].clear()
            for failure in ("broker", "claim", "release", "lookup"):
                caches["durable"].clear()
                with (
                    patch("display.auth_backends.FirebaseMigrationBackend._initialize_firebase"),
                    patch(
                        "firebase_admin.auth.create_user",
                        side_effect=auth.EmailAlreadyExistsError("EMAIL_EXISTS", None, None) if exists else None,
                    ),
                    patch(
                        "firebase_admin.auth.get_user_by_email",
                        side_effect=RuntimeError("lookup") if failure == "lookup" else None,
                        return_value=MagicMock(email_verified=False),
                    ),
                    patch(
                        "display.services.signup_notices.claim_notice",
                        side_effect=RuntimeError("cache down") if failure == "claim" else signup_notices.claim_notice,
                    ),
                    patch(
                        "display.services.signup_notices.release_notice",
                        side_effect=RuntimeError("cache down"),
                    ),
                    patch("display.tasks.send_signup_notice_email_task.delay") as delay,
                ):
                    if failure in ("broker", "release"):
                        delay.side_effect = OSError("broker down")
                    response = self.client.post(self.url, self.data(), REMOTE_ADDR="203.0.113.7")
                self.assertEqual((response.status_code, response.content), reference, (exists, failure))

    def test_a_verified_address_is_told_it_has_an_account_and_gets_no_new_one(self):
        from display.tasks import send_signup_notice_email_task

        _, create_user, delay = self.post(self.data(), exists=True, verified=True)
        create_user.assert_called_once()
        email, kind, login_url, reset_url = delay.call_args.args
        self.assertEqual((email, kind), ("jane.doe@example.com", "account_exists"))
        send_signup_notice_email_task.run(*delay.call_args.args)
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["jane.doe@example.com"])
        self.assertIn("already have an account", message.body)
        self.assertIn(login_url, message.alternatives[0][0])
        self.assertIn(reset_url, message.alternatives[0][0])
        self.assertTrue(login_url.startswith("http"))

    def test_an_unverified_address_is_sent_a_link_to_choose_its_own_password_not_a_verification_link(self):
        from display.tasks import send_signup_notice_email_task

        _, _, delay = self.post(self.data(), exists=True, verified=False)
        self.assertEqual(delay.call_args.args[1], "finish_setup")
        with (
            patch("display.auth_backends.FirebaseMigrationBackend._initialize_firebase"),
            patch("firebase_admin.auth.generate_password_reset_link", return_value="https://reset.example/abc"),
            patch("firebase_admin.auth.generate_email_verification_link") as verification_link,
        ):
            send_signup_notice_email_task.run(*delay.call_args.args)
        verification_link.assert_not_called()
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("https://reset.example/abc", mail.outbox[0].alternatives[0][0])
        self.assertIn("Choose a password", mail.outbox[0].alternatives[0][0])

    def test_a_failure_before_sending_is_retried_and_the_log_has_no_address(self):
        from celery.exceptions import Retry

        from display.tasks import send_signup_notice_email_task

        with (
            patch("display.auth_backends.FirebaseMigrationBackend._initialize_firebase"),
            patch("firebase_admin.auth.generate_password_reset_link", side_effect=RuntimeError("for jane.doe@example.com")),
            patch.object(send_signup_notice_email_task, "retry", side_effect=Retry()) as retry,
            self.assertLogs("display.tasks", level="ERROR") as logs,
        ):
            with self.assertRaises(Retry):
                send_signup_notice_email_task.run("jane.doe@example.com", "finish_setup", "http://x/l", "http://x/r")
        retry.assert_called_once()
        self.assertEqual(len(mail.outbox), 0)
        self.assertFalse(any("example.com" in line for line in logs.output))

    def test_after_the_last_retry_nothing_is_raised_and_the_log_has_no_address(self):
        from display.tasks import send_signup_notice_email_task

        task = send_signup_notice_email_task
        with (
            patch("display.auth_backends.FirebaseMigrationBackend._initialize_firebase"),
            patch("firebase_admin.auth.generate_password_reset_link", side_effect=RuntimeError("for jane.doe@example.com")),
            patch.object(task, "retry") as retry,
            patch.object(type(task.request), "retries", new=task.max_retries, create=True),
            self.assertLogs("display.tasks", level="ERROR") as logs,
        ):
            task.run("jane.doe@example.com", "finish_setup", "http://x/l", "http://x/r")
        retry.assert_not_called()
        self.assertEqual(len(mail.outbox), 0)
        self.assertFalse(any("example.com" in line for line in logs.output))

    def test_a_refused_recipient_is_not_retried_and_not_logged_with_its_address(self):
        import smtplib

        from display.tasks import send_signup_notice_email_task

        refused = smtplib.SMTPRecipientsRefused({"jane.doe@example.com": (550, b"no")})
        with (
            patch("display.services.signup_notices.send_mail", side_effect=refused),
            patch.object(send_signup_notice_email_task, "retry") as retry,
            self.assertLogs("display.tasks", level="ERROR") as logs,
        ):
            send_signup_notice_email_task.run("jane.doe@example.com", "account_exists", "http://x/l", "http://x/r")
        retry.assert_not_called()
        self.assertFalse(any("example.com" in line for line in logs.output))
        self.assertTrue(any("SMTPRecipientsRefused" in line for line in logs.output))

    def test_a_claim_survives_the_processor_clearing_the_default_cache(self):
        self.post(self.data(), exists=True)
        cache.clear()
        _, _, delay = self.post(self.data(), exists=True)
        delay.assert_not_called()

    def test_a_rejected_enqueue_gives_the_claim_back_so_a_later_attempt_sends(self):
        response_ok = MagicMock()
        with (
            patch("display.auth_backends.FirebaseMigrationBackend._initialize_firebase"),
            patch("firebase_admin.auth.create_user", side_effect=auth.EmailAlreadyExistsError("EMAIL_EXISTS", None, None)),
            patch("firebase_admin.auth.get_user_by_email", return_value=MagicMock(email_verified=True)),
            patch("requests.post", return_value=response_ok),
            patch("display.tasks.send_signup_notice_email_task.delay", side_effect=OSError("broker down")),
        ):
            rejected = self.client.post(self.url, self.data(), REMOTE_ADDR="203.0.113.7")
        self.assertTemplateUsed(rejected, "registration/signup_success.html")
        _, _, delay = self.post(self.data(), exists=True)
        delay.assert_called_once()

    def test_giving_back_a_claim_leaves_another_attempts_claim(self):
        first = signup_notices.claim_notice("a@example.com")
        signup_notices.release_notice("a@example.com", "someone-else")
        self.assertIsNone(signup_notices.claim_notice("a@example.com"))
        signup_notices.release_notice("a@example.com", first)
        self.assertIsNotNone(signup_notices.claim_notice("a@example.com"))

    def test_the_rate_limit_is_kept_in_the_durable_cache(self):
        signup_protection.over_limit("203.0.113.60")
        cache.clear()
        for _ in range(4):
            self.assertFalse(signup_protection.over_limit("203.0.113.60"))
        self.assertTrue(signup_protection.over_limit("203.0.113.60"))

    def test_a_failing_mail_does_not_raise(self):
        from display.tasks import send_signup_notice_email_task

        with patch("display.services.signup_notices.send_mail", side_effect=OSError("smtp down")):
            send_signup_notice_email_task.run("jane.doe@example.com", "account_exists", "http://x/login", "http://x/reset")
        self.assertEqual(len(mail.outbox), 0)

    def test_a_second_attempt_within_a_day_sends_nothing_more_with_the_same_answer(self):
        first, _, first_delay = self.post(self.data(), exists=True)
        second, _, second_delay = self.post(self.data(email="Jane.Doe@Example.com"), exists=True)
        first_delay.assert_called_once()
        second_delay.assert_not_called()
        self.assertEqual(first.status_code, second.status_code)

    def test_the_notice_counts_against_the_rate_limit_like_a_signup(self):
        for _ in range(5):
            self.post(self.data(), exists=True, ip="203.0.113.98")
        response, create_user, delay = self.post(self.data(), exists=True, ip="203.0.113.98")
        create_user.assert_not_called()
        delay.assert_not_called()
        self.assertContains(response, "Too many sign-ups")

    def test_no_address_is_part_of_a_cache_key(self):
        self.post(self.data(), exists=True)
        keys = list(caches["durable"]._cache.keys())
        self.assertTrue(any("signup-notice:" in key for key in keys))
        self.assertFalse(any("jane" in key.lower() or "example.com" in key for key in keys))
        self.assertEqual(
            signup_notices.notice_cache_key("Jane.Doe@example.com"), signup_notices.notice_cache_key("jane.doe@example.com")
        )

    def test_the_address_is_not_logged_at_info_level(self):
        with self.assertLogs("display", level="INFO") as logs:
            logging.getLogger("display.views").info("marker")
            self.post(self.data(), exists=True)
            self.post(self.data(email="other.person@example.com"))
        self.assertFalse(any("example.com" in line for line in logs.output))

    def test_the_bot_checks_and_form_errors_are_unchanged(self):
        response, create_user, delay = self.post(self.data(website="x"), exists=True)
        create_user.assert_not_called()
        delay.assert_not_called()
        self.assertTemplateUsed(response, "registration/signup_success.html")
        response, create_user, delay = self.post(self.data(form_started=signup_protection.new_form_token()), exists=True)
        create_user.assert_not_called()
        self.assertContains(response, "That was quick")
        response, _, _ = self.post(self.data(email="not-an-address"), exists=True)
        self.assertTemplateUsed(response, "registration/signup.html")
        delay.assert_not_called()
