import json
import time
from string import ascii_letters, digits

from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, get_user_model, login
from django.contrib.auth.models import Group
from django.core.management import BaseCommand, CommandError
from django.http import HttpRequest
from django.utils.crypto import get_random_string

from display.models import Person, UserEntitlementGrant
from display.utilities.task_type_group_definitions import CIMA_TASK_TYPE_GROUP, LEGACY_TASK_TYPE_GROUP

DEFAULT_EMAIL = "tutorials@demo.invalid"
# "Ace Demo": a name with flair, and the first pilot of tutorial_seed.PILOT_NAMES, so a flown task has the account as its first pilot
DEFAULT_FIRST_NAME = "Ace"
DEFAULT_LAST_NAME = "Demo"
CONTEST_CREATOR_GROUP = "ContestCreator"
GRANT_NOTE = "Made by the tutorial_account command for the tutorial video tool (tutorials/)"


class Command(BaseCommand):
    help = (
        "Development only. Makes (or repairs) the local account the tutorial video tool uses and prints a fresh login "
        "session for it, so the tool can log itself in."
    )

    def add_arguments(self, parser):
        parser.add_argument("--email", default=DEFAULT_EMAIL)
        parser.add_argument("--first-name", default=DEFAULT_FIRST_NAME)
        parser.add_argument("--last-name", default=DEFAULT_LAST_NAME)
        parser.add_argument(
            "--json", action="store_true", help="Print only a JSON object on stdout (what a browser storage state needs)"
        )
        parser.add_argument(
            "--app-tracking",
            action="store_true",
            help="Also give the account free app tracking (UserEntitlementGrant 'app_tracking'), so the mobile app does not "
            "ask for a subscription before it tracks",
        )
        parser.add_argument(
            "--api-token",
            action="store_true",
            help="Also create (or reuse) the account's DRF API token and print it (the debug build of the mobile app "
            "sends it as 'Authorization: Token <key>'); in the JSON output as apiToken",
        )

    def handle(self, *args, **options):
        # First thing, before anything is read or written: this command mints a login session.
        if not settings.DEBUG:
            raise CommandError(
                "tutorial_account only runs in development (MODE=dev, so DEBUG is on): it mints a login session."
            )
        email = options["email"].strip().lower()
        first_name = options["first_name"]
        last_name = options["last_name"]
        notes = []

        user = self._ensure_user(email, first_name, last_name)
        notes.append(self._ensure_person(user, first_name, last_name))
        notes.append(self._ensure_creator_group(user))
        notes.extend(self._ensure_entitlements(user))
        if options["app_tracking"]:
            notes.append(self._ensure_app_tracking(user))

        result = self._mint_session(user)
        result["email"] = user.email
        result["userId"] = user.pk  # the video tool deletes only contests this user created (tutorials/src/runner/cleanup.ts)
        result["displayName"] = f"{user.first_name} {user.last_name}".strip()
        result["notes"] = notes
        if options["api_token"]:
            from rest_framework.authtoken.models import Token

            result["apiToken"] = Token.objects.get_or_create(user=user)[0].key

        if options["json"]:
            for note in notes:
                self.stderr.write(note)
            self.stdout.write(json.dumps(result))
        else:
            self.stdout.write(f"Account: {result['displayName']} <{user.email}> (id {user.pk})")
            self.stdout.write("Set up:")
            for note in notes:
                self.stdout.write(f"  - {note}")
            cookie = result["sessionCookie"]
            self.stdout.write(f"Session cookie {cookie['name']}={cookie['value']} (expires {cookie['expires']})")
            if "apiToken" in result:
                self.stdout.write(f"API token {result['apiToken']}")

    def _ensure_user(self, email, first_name, last_name):
        User = get_user_model()
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            user = User(email=email)
            user.set_unusable_password()  # nobody logs in with a password: the session is minted directly
        user.first_name = first_name
        user.last_name = last_name
        user.is_active = True
        user.is_superuser = False  # a superuser sees every route and contest of the development database
        user.is_staff = False
        user.save()
        return user

    def _ensure_person(self, user, first_name, last_name) -> str:
        """The profile (Person) that a signed-in user is expected to have, complete and validated."""
        defaults = {"first_name": first_name, "last_name": last_name, "validated": True}
        warning = ""
        try:
            person, created = Person.objects.get_or_create(email=user.email, defaults=defaults)
        except Exception as error:
            # Creating a Person registers tracking devices with Traccar, which is often not set up on a development
            # machine. Fall back to creating the profile with the Traccar client replaced for this step only.
            reason = (str(error).strip().splitlines() or [""])[0][:200]
            person, created = self._create_person_without_traccar(user, defaults)
            warning = (
                f" WARNING: Traccar refused ({type(error).__name__}: {reason}): the profile has NO tracking devices in "
                "Traccar, so the account cannot be tracked with the app until Traccar works and this command is run again"
            )
        if created and not warning and not person.traccar_devices_registered:
            # Creating a Person no longer fails when Traccar refuses: the devices are marked as pending instead
            warning = (
                " WARNING: Traccar refused: the profile has NO tracking devices in Traccar yet, so the account cannot be "
                "tracked with the app until Traccar works and this command is run again"
            )
        # Repair a changed profile with a queryset update: no signals, so no Traccar and no welcome e-mail
        Person.objects.filter(pk=person.pk).update(**defaults)
        if not created and not warning:
            warning = self._register_missing_devices(person)
        picture = self._ensure_picture(person)
        return f"Person profile {'created' if created else 'present'} (validated){warning}{picture}"

    def _ensure_picture(self, person) -> str:
        """The generated profile picture: the top bar shows the first letter of the e-mail address unless the person has a
        picture (display.context_processors.user_profile). Drawn in code (display.services.tutorial_avatar), saved through the
        model's storage (/data/media in development, served at /media/); the same file every time."""
        from display.services.tutorial_avatar import give_account_picture

        try:
            return f", picture {give_account_picture(person)}"
        except Exception as error:  # decoration only: the account works without it
            return f" WARNING: the profile picture could not be saved ({type(error).__name__}: {str(error)[:120]})"

    def _create_person_without_traccar(self, user, defaults):
        from unittest.mock import patch

        from utilities.mock_utilities import TraccarMock

        with patch("display.signals.get_traccar_instance", return_value=TraccarMock):
            return Person.objects.get_or_create(email=user.email, defaults=defaults)

    def _register_missing_devices(self, person) -> str:
        """A later run with a working Traccar registers the devices a profile made in the fallback lacks (the application
        only registers them when a Person is first created). Best effort, and a no-op when they exist."""
        from display.utilities.traccar_factory import get_traccar_instance

        try:
            traccar = get_traccar_instance()
            traccar.get_or_create_device(str(person), person.app_tracking_id)
            traccar.get_or_create_device(str(person) + " simulator", person.simulator_tracking_id)
        except Exception as error:
            return f" WARNING: Traccar is not usable ({type(error).__name__}); tracking devices not checked"
        return " (tracking devices registered in Traccar)"

    def _ensure_creator_group(self, user) -> str:
        # The same thing the "upgrade to organizer" button does (display.views.upgrade_to_organizer)
        group, _ = Group.objects.get_or_create(name=CONTEST_CREATOR_GROUP)
        user.groups.add(group)
        missing = [
            code for code in ("add_contest", "add_editableroute") if not group.permissions.filter(codename=code).exists()
        ]
        if missing:
            return f"Added to group {CONTEST_CREATOR_GROUP}, but the group lacks {', '.join(missing)} (run migrations)"
        return f"Member of group {CONTEST_CREATOR_GROUP} (add_contest, add_editableroute)"

    def _ensure_entitlements(self, user) -> list[str]:
        """Personal task-type grants, the mechanism a beta tester gets CIMA task types through."""
        lines = []
        for group_name in (LEGACY_TASK_TYPE_GROUP, CIMA_TASK_TYPE_GROUP):
            grant, _ = UserEntitlementGrant.objects.update_or_create(
                user=user,
                kind=UserEntitlementGrant.KIND_TASK_TYPE_GROUP,
                value=group_name,
                defaults={"is_active": True, "expires_at": None, "notes": GRANT_NOTE},
            )
            lines.append(f"Task-type grant '{grant.value}' (UserEntitlementGrant, no expiry)")
        return lines

    def _ensure_app_tracking(self, user) -> str:
        grant, _ = UserEntitlementGrant.objects.update_or_create(
            user=user,
            kind=UserEntitlementGrant.KIND_APP_TRACKING,
            value="free",
            defaults={"is_active": True, "expires_at": None, "notes": GRANT_NOTE},
        )
        return f"Free app tracking grant '{grant.kind}' (UserEntitlementGrant, no expiry)"

    def _mint_session(self, user) -> dict:
        """What django.contrib.auth.login stores, in a new session of the configured engine."""
        from importlib import import_module

        engine = import_module(settings.SESSION_ENGINE)
        request = HttpRequest()
        request.session = engine.SessionStore()
        backend = settings.AUTHENTICATION_BACKENDS[0]
        login(request, user, backend=backend)
        request.session.save()
        assert request.session[BACKEND_SESSION_KEY] == backend
        now = int(time.time())
        age = request.session.get_expiry_age()
        csrf_token = get_random_string(32, ascii_letters + digits)
        return {
            "sessionCookie": {
                "name": settings.SESSION_COOKIE_NAME,
                "value": request.session.session_key,
                "path": settings.SESSION_COOKIE_PATH,
                "expires": now + age,
                "httpOnly": settings.SESSION_COOKIE_HTTPONLY,
                "secure": settings.SESSION_COOKIE_SECURE,
                "sameSite": settings.SESSION_COOKIE_SAMESITE or "Lax",
            },
            "csrfCookie": {
                "name": settings.CSRF_COOKIE_NAME,
                "value": csrf_token,
                "path": settings.CSRF_COOKIE_PATH,
                "expires": now + settings.CSRF_COOKIE_AGE if settings.CSRF_COOKIE_AGE else now + age,
                "httpOnly": settings.CSRF_COOKIE_HTTPONLY,
                "secure": settings.CSRF_COOKIE_SECURE,
                "sameSite": settings.CSRF_COOKIE_SAMESITE or "Lax",
            },
        }
