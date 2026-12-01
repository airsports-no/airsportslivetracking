import datetime
import json
import tempfile
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.files.storage import FileSystemStorage
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from display.models import Contest, Person
from display.services.capacity_enforcement import assert_can_add_navigation_task
from display.services.task_type_visibility import can_user_see_cima_task_types
from display.utilities.task_types import CURVE_NAVIGATION_TIME_ESTIMATION

EMAIL = "tutorials@demo.invalid"


def run_command(*args):
    out, err = StringIO(), StringIO()
    call_command("tutorial_account", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


def run_json(*args):
    out, _ = run_command("--json", *args)
    return json.loads(out)


@override_settings(DEBUG=True)
class TestTutorialAccount(TestCase):
    def setUp(self):
        # What migrations 0178 and 0179 give the group (a transaction test earlier in the suite can have wiped it)
        group, _ = Group.objects.get_or_create(name="ContestCreator")
        group.permissions.add(
            *Permission.objects.filter(
                content_type__app_label="display", codename__in=["add_contest", "add_editableroute"]
            )
        )

    def test_refused_outside_development_before_anything_is_written(self):
        with override_settings(DEBUG=False):
            with self.assertRaises(CommandError):
                run_command("--json")
        self.assertFalse(get_user_model().objects.filter(email=EMAIL).exists())
        self.assertFalse(Person.objects.filter(email=EMAIL).exists())

    def test_api_token_is_only_printed_on_request_and_is_reused(self):
        from rest_framework.authtoken.models import Token

        self.assertNotIn("apiToken", run_json())
        self.assertFalse(Token.objects.filter(user__email=EMAIL).exists())
        first = run_json("--api-token")
        second = run_json("--api-token")
        self.assertEqual(first["apiToken"], second["apiToken"])
        self.assertEqual(Token.objects.filter(user__email=EMAIL).count(), 1)
        out, _ = run_command("--api-token")
        self.assertIn(f"API token {first['apiToken']}", out)
        # The token authenticates the account on the API (DRF TokenAuthentication)
        response = self.client.get(
            "/api/v1/userprofile/retrieve_profile/", HTTP_AUTHORIZATION=f"Token {first['apiToken']}"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["email"], EMAIL)

    def test_app_tracking_is_only_granted_on_request_and_once(self):
        from display.models import UserEntitlementGrant
        from display.services.tracking_access import free_tracking_access

        run_json()
        user = get_user_model().objects.get(email=EMAIL)
        self.assertFalse(UserEntitlementGrant.objects.filter(user=user, kind="app_tracking").exists())
        self.assertFalse(free_tracking_access(user))
        run_json("--app-tracking")
        run_json("--app-tracking")
        self.assertEqual(UserEntitlementGrant.objects.filter(user=user, kind="app_tracking").count(), 1)
        self.assertTrue(free_tracking_access(user))

    def test_api_token_is_refused_outside_development_and_none_is_made(self):
        from rest_framework.authtoken.models import Token

        with override_settings(DEBUG=False):
            with self.assertRaises(CommandError):
                run_command("--json", "--api-token")
        self.assertFalse(Token.objects.exists())

    def test_json_tells_the_users_id_so_that_the_tool_deletes_only_what_the_account_created(self):
        result = run_json()
        self.assertEqual(result["userId"], get_user_model().objects.get(email=EMAIL).pk)

    def test_creates_the_account_once(self):
        first = run_json()
        second = run_json()
        self.assertEqual(get_user_model().objects.filter(email=EMAIL).count(), 1)
        self.assertEqual(Person.objects.filter(email=EMAIL).count(), 1)
        self.assertNotEqual(first["sessionCookie"]["value"], second["sessionCookie"]["value"])
        self.assertEqual(first["email"], EMAIL)
        self.assertEqual(first["displayName"], "Ace Demo")

    def test_the_account_gets_a_generated_picture_that_the_top_bar_shows(self):
        # The picture is saved through the model's storage, here a temporary folder instead of the media folder
        with tempfile.TemporaryDirectory() as folder:
            storage = FileSystemStorage(location=folder, base_url="/media/")
            with patch("display.services.tutorial_avatar.default_storage", storage):
                out, _ = run_command()
                run_command()  # again: the same file, not a second one beside it
                person = Person.objects.get(email=EMAIL)
                self.assertEqual(person.picture.name, "tutorial-avatars/tutorial-account.png")
                self.assertEqual(storage.listdir("tutorial-avatars")[1], ["tutorial-account.png"])
                with storage.open(person.picture.name) as picture:
                    self.assertEqual(picture.read(8), b"\x89PNG\r\n\x1a\n")
                self.assertIn("picture /media/tutorial-avatars/tutorial-account.png", out)
                # What the navbar reads (display.context_processors.user_profile) and the page it is drawn in
                data = run_json()
                self.client.cookies[data["sessionCookie"]["name"]] = data["sessionCookie"]["value"]
                page = self.client.get("/")
                self.assertEqual(
                    page.context["user_profile_picture_url"], "/media/tutorial-avatars/tutorial-account.png"
                )
                self.assertContains(page, 'src="/media/tutorial-avatars/tutorial-account.png"')

    def test_account_is_ordinary_with_a_complete_profile(self):
        run_command()
        user = get_user_model().objects.get(email=EMAIL)
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.is_staff)
        self.assertTrue(user.has_perm("display.add_contest"))
        self.assertTrue(user.has_perm("display.add_editableroute"))
        person = Person.objects.get(email=EMAIL)
        self.assertTrue(person.validated)
        self.assertFalse(person.is_test_flight_person)
        self.assertEqual((person.first_name, person.last_name), ("Ace", "Demo"))

    def test_repairs_an_account_that_was_changed(self):
        run_command()
        user = get_user_model().objects.get(email=EMAIL)
        user.is_superuser = True
        user.is_staff = True
        user.is_active = False
        user.save()
        Person.objects.filter(email=EMAIL).update(validated=False)
        run_command()
        user.refresh_from_db()
        self.assertFalse(user.is_superuser or user.is_staff)
        self.assertTrue(user.is_active)
        self.assertTrue(Person.objects.get(email=EMAIL).validated)

    def test_session_logs_in_a_client(self):
        data = run_json()
        cookie = data["sessionCookie"]
        self.assertEqual(cookie["httpOnly"], True)
        self.assertEqual(cookie["sameSite"], "Lax")
        self.assertGreater(cookie["expires"], datetime.datetime.now().timestamp() + 7 * 24 * 3600)
        self.assertTrue(data["csrfCookie"]["value"])
        self.client.cookies[cookie["name"]] = cookie["value"]
        page = self.client.get("/", follow=False)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.wsgi_request.user.email, EMAIL)
        self.assertEqual(self.client.get("/api/v1/editableroutes/").status_code, 200)
        # Without the session the API refuses
        self.client.cookies.clear()
        self.assertIn(self.client.get("/api/v1/editableroutes/").status_code, (401, 403))

    def test_account_can_see_and_use_cima_task_types_when_cima_is_gated(self):
        with override_settings(
            GATE_CIMA_TASK_VISIBILITY=True,
            DEFAULT_FREE_TASK_TYPE_GROUPS=["legacy"],
            ACCESS_ENFORCEMENT_MODE="enforce",
            DEFAULT_FREE_CONTESTANT_LIMIT=1,
        ):
            run_command()
            user = get_user_model().objects.get(email=EMAIL)
            self.assertTrue(can_user_see_cima_task_types(user))
            now = datetime.datetime.now(datetime.timezone.utc)
            contest = Contest.objects.create(
                name="Tutorial contest", start_time=now, finish_time=now + datetime.timedelta(days=1), created_by=user
            )
            resolution = assert_can_add_navigation_task(
                contest, task_type="precision", task_subtype=CURVE_NAVIGATION_TIME_ESTIMATION, user=user
            )
            self.assertIn("cima", resolution.allowed_task_type_groups)

    def test_traccar_failing_still_gives_a_validated_person(self):
        # Creating a Person registers devices with Traccar; with it refusing, the profile is made with the client
        # replaced, and the command says it has no devices
        with patch("display.signals.get_traccar_instance", side_effect=Exception("401 Unauthorized")):
            out, err = run_command("--json")
        data = json.loads(out)
        self.assertTrue(data["sessionCookie"]["value"])
        self.assertIn("NO tracking devices", err)
        person = Person.objects.get(email=EMAIL)
        self.assertTrue(person.validated)
        self.assertEqual((person.first_name, person.last_name), ("Ace", "Demo"))
        self.assertFalse(person.is_test_flight_person)
        self.assertEqual(get_user_model().objects.get(email=EMAIL).person, person)
        self.client.cookies[data["sessionCookie"]["name"]] = data["sessionCookie"]["value"]
        self.assertEqual(self.client.get("/api/v1/editableroutes/").status_code, 200)

    def test_json_mode_prints_only_json_on_stdout(self):
        out, _ = run_command("--json", "--email", "other@demo.invalid", "--first-name", "Sam", "--last-name", "Example")
        self.assertEqual(json.loads(out)["displayName"], "Sam Example")
