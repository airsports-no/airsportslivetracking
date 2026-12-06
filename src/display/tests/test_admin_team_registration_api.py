"""
Coverage for ContestViewSet.register_team/import_teams and AdminTeamRegistrationSerialiser -
the React admin team-registration flow's backend, replacing RegisterTeamWizard (slice 4 of the
wizard->SPA migration plan). Pins down the "real bugs fixed by this migration" list:
- non-mutation of a reused aeroplane/club's fields (RegisterTeamWizard always overwrote them)
- a bad person id returns 400, not an unhandled 500 (member2 used to use Person.objects.get())
- the wizard never called assert_can_register_team at all
- no duplicate/cross-team/self-as-copilot checks existed
- no row locking / atomicity existed
"""

import datetime
import json

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

from display.models import Aeroplane, Club, Contest, ContestTeam, Person, Team

# A minimal valid 1x1 GIF - small enough to inline, and real enough for ImageField's Pillow-backed
# validation (a plain b"fake image bytes" string, as used elsewhere in this file for non-image
# FileFields, fails ImageField's content validation).
_TINY_GIF = bytes.fromhex("47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b")


def _tiny_image(name: str) -> SimpleUploadedFile:
    return SimpleUploadedFile(name, _TINY_GIF, content_type="image/gif")


def _make_contest(owner, name="Admin registration contest"):
    contest = Contest.objects.create(
        name=name,
        time_zone="Europe/Oslo",
        start_time=datetime.datetime(2026, 10, 1, 9, 0, tzinfo=datetime.timezone.utc),
        finish_time=datetime.datetime(2026, 10, 1, 17, 0, tzinfo=datetime.timezone.utc),
        location="60.0,11.0",
    )
    contest.initialise(owner)
    return contest


class TestAdminTeamRegistrationApi(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(email="admin-reg-owner@example.com", password="secret")
        self.owner.user_permissions.add(Permission.objects.get(codename="add_contest"))
        self.contest = _make_contest(self.owner)
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.url = f"/api/v1/contests/{self.contest.pk}/register_team/"

    def _payload(self, **overrides):
        payload = {
            "pilot": {"mode": "create", "first_name": "New", "last_name": "Pilot", "email": "new-pilot@example.com"},
            "copilot": {"mode": "skip"},
            "aeroplane": {"registration": "LN-NEW", "type": "Cessna 172", "colour": "White"},
            "club": {"name": "New Flying Club", "country": "NO"},
            "air_speed": 90,
            "tracking_service": "traccar",
            "tracking_device": "pilot_app",
        }
        payload.update(overrides)
        return payload

    def test_registers_new_team(self):
        response = self.client.post(self.url, self._payload(), format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertTrue(Person.objects.filter(email="new-pilot@example.com", validated=True).exists())
        self.assertTrue(ContestTeam.objects.filter(contest=self.contest).exists())

    def test_reusing_existing_aeroplane_and_club_does_not_mutate_them(self):
        existing_aeroplane = Aeroplane.objects.create(registration="LN-ABC", type="Cessna", colour="Red")
        existing_club = Club.objects.create(name="Existing Club", country="SE")

        response = self.client.post(
            self.url,
            self._payload(
                aeroplane={"registration": "LN-ABC", "type": "Piper", "colour": "Blue"},
                club={"name": "Existing Club", "country": "NO"},
            ),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

        existing_aeroplane.refresh_from_db()
        existing_club.refresh_from_db()
        self.assertEqual(existing_aeroplane.type, "Cessna")
        self.assertEqual(existing_aeroplane.colour, "Red")
        self.assertEqual(existing_club.country, "SE")

    def test_bad_existing_person_id_returns_400_not_500(self):
        response = self.client.post(
            self.url,
            self._payload(pilot={"mode": "existing", "person": 999999}),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)

    def test_duplicate_email_for_a_new_pilot_returns_400_not_500(self):
        Person.objects.create(first_name="Existing", last_name="Person", email="duplicate@example.com")
        response = self.client.post(
            self.url,
            self._payload(
                pilot={"mode": "create", "first_name": "New", "last_name": "Person", "email": "duplicate@example.com"}
            ),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)

    def test_invalid_email_format_for_a_new_pilot_is_rejected(self):
        response = self.client.post(
            self.url,
            self._payload(pilot={"mode": "create", "first_name": "New", "last_name": "Pilot", "email": "not-an-email"}),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)

    def test_pilot_and_copilot_cannot_be_the_same_person(self):
        person = Person.objects.create(first_name="Same", last_name="Person", email="same@example.com")
        response = self.client.post(
            self.url,
            self._payload(
                pilot={"mode": "existing", "person": person.pk},
                copilot={"mode": "existing", "person": person.pk},
            ),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)

    def test_duplicate_team_registration_is_rejected(self):
        response = self.client.post(self.url, self._payload(), format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

        team = Team.objects.get(aeroplane__registration="LN-NEW")
        response = self.client.post(
            self.url,
            self._payload(pilot={"mode": "existing", "person": team.crew.member1.pk}),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertEqual(ContestTeam.objects.filter(contest=self.contest, team=team).count(), 1)

    def test_pilot_already_registered_in_a_different_team_is_rejected(self):
        self.client.post(self.url, self._payload(), format="json")
        pilot = Person.objects.get(email="new-pilot@example.com")

        response = self.client.post(
            self.url,
            self._payload(
                pilot={"mode": "existing", "person": pilot.pk},
                aeroplane={"registration": "LN-OTHER", "type": "Piper", "colour": "Blue"},
            ),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)

    def test_non_editor_forbidden(self):
        # ContestViewSet.get_queryset() scopes every action (not just list/retrieve) to contests
        # the user can view - a non-editor, non-viewer user 404s before ContestModificationPermissions
        # even runs, same as every other admin action on this ViewSet (e.g. update_contest_summary).
        other_user = get_user_model().objects.create_user(email="not-an-editor@example.com", password="secret")
        client = APIClient()
        client.force_authenticate(other_user)
        response = client.post(self.url, self._payload(), format="json")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND, response.content)

    def test_edit_replaces_the_registered_team(self):
        create_response = self.client.post(self.url, self._payload(), format="json")
        contest_team_id = create_response.json()["id"]
        original_team_id = create_response.json()["team"]
        pilot_id = Team.objects.get(pk=original_team_id).crew.member1_id

        # A realistic edit keeps the same pilot ("existing" mode, not "create" again - which
        # would try to create a second Person with the same email and hit Person.validate()'s
        # duplicate-email guard) while changing the aircraft.
        response = self.client.post(
            self.url,
            self._payload(
                contest_team=contest_team_id,
                pilot={"mode": "existing", "person": pilot_id},
                aeroplane={"registration": "LN-REPLACED", "type": "Piper", "colour": "Blue"},
            ),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        new_team_id = response.json()["team"]
        self.assertNotEqual(new_team_id, original_team_id)
        self.assertFalse(ContestTeam.objects.filter(contest=self.contest, team_id=original_team_id).exists())
        self.assertTrue(ContestTeam.objects.filter(contest=self.contest, team_id=new_team_id).exists())

    @override_settings(ACCESS_ENFORCEMENT_MODE="enforce", DEFAULT_FREE_CONTESTANT_LIMIT=0)
    def test_capacity_rejection_leaves_no_new_rows(self):
        person_count_before = Person.objects.count()
        team_count_before = Team.objects.count()
        contest_team_count_before = ContestTeam.objects.count()

        response = self.client.post(self.url, self._payload(), format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertEqual(Person.objects.count(), person_count_before)
        self.assertEqual(Team.objects.count(), team_count_before)
        self.assertEqual(ContestTeam.objects.count(), contest_team_count_before)

    @override_settings(ACCESS_ENFORCEMENT_MODE="enforce", DEFAULT_FREE_CONTESTANT_LIMIT=0)
    def test_owner_team_bypasses_capacity_limit(self):
        owner_person = Person.objects.create(first_name="Owner", last_name="Person", email=self.owner.email)
        response = self.client.post(
            self.url,
            self._payload(pilot={"mode": "existing", "person": owner_person.pk}),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

    def test_editing_a_registration_is_not_blocked_by_capacity(self):
        # Register while unconstrained, then edit under a contest whose usage-based capacity
        # check would reject any *new* registration - the edit must still succeed, since it
        # doesn't change how many pilots have started in this contest.
        create_response = self.client.post(self.url, self._payload(), format="json")
        contest_team_id = create_response.json()["id"]
        original_team_id = create_response.json()["team"]
        pilot_id = Team.objects.get(pk=original_team_id).crew.member1_id

        with self.settings(ACCESS_ENFORCEMENT_MODE="enforce", DEFAULT_FREE_CONTESTANT_LIMIT=0):
            response = self.client.post(
                self.url,
                self._payload(
                    contest_team=contest_team_id,
                    pilot={"mode": "existing", "person": pilot_id},
                    aeroplane={"registration": "LN-EDITED", "type": "Piper", "colour": "Blue"},
                ),
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

    def test_editing_a_registration_to_a_different_pilot_is_still_capacity_checked(self):
        # Unlike the same-pilot edit above, swapping in a pilot who wasn't already on this
        # registration is capacity-wise equivalent to a fresh registration for that pilot, so it
        # must still be rejected at a contest whose usage is at its limit.
        create_response = self.client.post(self.url, self._payload(), format="json")
        contest_team_id = create_response.json()["id"]
        new_pilot = Person.objects.create(first_name="Swapped", last_name="In", email="swapped-in@example.com")

        with self.settings(ACCESS_ENFORCEMENT_MODE="enforce", DEFAULT_FREE_CONTESTANT_LIMIT=0):
            response = self.client.post(
                self.url,
                self._payload(contest_team=contest_team_id, pilot={"mode": "existing", "person": new_pilot.pk}),
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)


class TestAdminTeamRegistrationPictureUpload(TestCase):
    """
    Optional pilot/copilot/aeroplane/club picture upload - the follow-up slice restoring what
    RegisterTeamWizard's picture-upload templates (deleted, since orphaned, in commit a97d5a0e)
    used to offer. A plain JSON body (as in TestAdminTeamRegistrationApi above) never carries a
    picture; this exercises the multipart "payload" + separate file fields path
    ContestViewSet.register_team stitches back together instead - see there and
    api.registerTeam (react_vite) for why it's shaped this way.
    """

    def setUp(self):
        self.owner = get_user_model().objects.create_user(email="picture-owner@example.com", password="secret")
        self.owner.user_permissions.add(Permission.objects.get(codename="add_contest"))
        self.contest = _make_contest(self.owner, name="Picture upload contest")
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        self.url = f"/api/v1/contests/{self.contest.pk}/register_team/"

    def _payload(self, **overrides):
        payload = {
            "pilot": {"mode": "create", "first_name": "New", "last_name": "Pilot", "email": "pic-pilot@example.com"},
            "copilot": {"mode": "skip"},
            "aeroplane": {"registration": "LN-PIC", "type": "Cessna 172", "colour": "White"},
            "club": {"name": "Picture Flying Club", "country": "NO"},
            "air_speed": 90,
            "tracking_service": "traccar",
            "tracking_device": "pilot_app",
        }
        payload.update(overrides)
        return payload

    def test_new_pilot_picture_is_saved(self):
        response = self.client.post(
            self.url,
            {"payload": json.dumps(self._payload()), "pilot_picture": _tiny_image("pilot.gif")},
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        pilot = Person.objects.get(email="pic-pilot@example.com")
        self.assertTrue(pilot.picture)

    def test_new_aeroplane_picture_is_saved(self):
        response = self.client.post(
            self.url,
            {"payload": json.dumps(self._payload()), "aeroplane_picture": _tiny_image("plane.gif")},
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        aeroplane = Aeroplane.objects.get(registration="LN-PIC")
        self.assertTrue(aeroplane.picture)

    def test_new_club_logo_is_saved(self):
        response = self.client.post(
            self.url,
            {"payload": json.dumps(self._payload()), "club_logo": _tiny_image("logo.gif")},
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        club = Club.objects.get(name="Picture Flying Club")
        self.assertTrue(club.logo)

    def test_reusing_an_existing_aeroplane_does_not_attach_a_new_picture(self):
        # Same non-mutation-on-reuse contract as the plain-JSON test above - a picture attached
        # alongside a registration/name that matches an existing row must be silently ignored,
        # not overwrite that (possibly shared) row's existing picture.
        existing = Aeroplane.objects.create(registration="LN-PIC")
        self.assertFalse(existing.picture)

        response = self.client.post(
            self.url,
            {"payload": json.dumps(self._payload()), "aeroplane_picture": _tiny_image("plane.gif")},
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        existing.refresh_from_db()
        self.assertFalse(existing.picture)

    def test_a_plain_json_request_with_no_files_still_works(self):
        # The common case (no picture attached at all) must keep working unchanged.
        response = self.client.post(self.url, self._payload(), format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)

    def test_malformed_payload_json_returns_400_not_500(self):
        response = self.client.post(
            self.url,
            {"payload": "{not valid json", "pilot_picture": _tiny_image("pilot.gif")},
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)

    def test_non_object_payload_json_returns_400_not_500(self):
        # Valid JSON, but not the object register_team's setdefault()-based file-stitching needs.
        response = self.client.post(
            self.url,
            {"payload": json.dumps(["not", "an", "object"]), "pilot_picture": _tiny_image("pilot.gif")},
            format="multipart",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)


class TestImportTeamsApi(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(email="import-owner@example.com", password="secret")
        self.owner.user_permissions.add(Permission.objects.get(codename="add_contest"))
        self.source_contest = _make_contest(self.owner, name="Import source contest")
        self.target_contest = _make_contest(self.owner, name="Import target contest")
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

        pilot = Person.objects.create(first_name="Import", last_name="Pilot", email="import-pilot@example.com")
        from display.models import Crew

        crew = Crew.objects.create(member1=pilot)
        aeroplane = Aeroplane.objects.create(registration="LN-IMPORT")
        club = Club.objects.create(name="Import Club", country="NO")
        self.team = Team.objects.create(crew=crew, aeroplane=aeroplane, club=club)
        self.source_contest_team = ContestTeam.objects.create(contest=self.source_contest, team=self.team, air_speed=80)

    def test_imports_teams_from_another_contest(self):
        response = self.client.post(
            f"/api/v1/contests/{self.target_contest.pk}/import_teams/",
            {"source_contest": self.source_contest.pk},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertTrue(ContestTeam.objects.filter(contest=self.target_contest, team=self.team).exists())
        # Source registration is untouched by the copy.
        self.assertTrue(
            ContestTeam.objects.filter(pk=self.source_contest_team.pk, contest=self.source_contest).exists()
        )

    def test_explicit_empty_team_ids_imports_nothing(self):
        # team_ids=[] means "select none of them" - it must not be treated the same as omitting
        # team_ids entirely (which means "import everything").
        response = self.client.post(
            f"/api/v1/contests/{self.target_contest.pk}/import_teams/",
            {"source_contest": self.source_contest.pk, "team_ids": []},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertFalse(ContestTeam.objects.filter(contest=self.target_contest).exists())

    def test_import_teams_requires_source_contest(self):
        response = self.client.post(
            f"/api/v1/contests/{self.target_contest.pk}/import_teams/",
            {},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)

    def _second_source_team(self, *, pilot=None, registration="LN-IMPORT2"):
        from display.models import Crew

        pilot = pilot or Person.objects.create(
            first_name="Import2", last_name="Pilot", email=f"{registration.lower()}@example.com"
        )
        team = Team.objects.create(
            crew=Crew.objects.get_or_create(member1=pilot, member2=None)[0],
            aeroplane=Aeroplane.objects.create(registration=registration),
            club=self.team.club,
        )
        ContestTeam.objects.create(contest=self.source_contest, team=team, air_speed=80)
        return team

    def test_import_reports_the_imported_teams(self):
        response = self.client.post(
            f"/api/v1/contests/{self.target_contest.pk}/import_teams/",
            {"source_contest": self.source_contest.pk},
            format="json",
        )
        self.assertEqual(len(response.json()["imported"]), 1)
        self.assertEqual(response.json()["already_registered"], [])
        self.assertEqual(response.json()["not_imported"], [])

    def test_importing_twice_skips_every_team_and_reports_them_as_already_registered(self):
        url = f"/api/v1/contests/{self.target_contest.pk}/import_teams/"
        first = self.client.post(url, {"source_contest": self.source_contest.pk}, format="json")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED, first.content)

        second = self.client.post(url, {"source_contest": self.source_contest.pk}, format="json")
        self.assertEqual(second.status_code, status.HTTP_201_CREATED, second.content)
        self.assertEqual(second.json()["imported"], [])
        self.assertEqual(second.json()["already_registered"], [str(self.team)])
        self.assertEqual(ContestTeam.objects.filter(contest=self.target_contest, team=self.team).count(), 1)

    def test_import_adds_the_missing_teams_when_some_are_already_registered(self):
        team2 = self._second_source_team()
        url = f"/api/v1/contests/{self.target_contest.pk}/import_teams/"
        self.client.post(url, {"source_contest": self.source_contest.pk, "team_ids": [self.team.pk]}, format="json")

        response = self.client.post(url, {"source_contest": self.source_contest.pk}, format="json")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertEqual(len(response.json()["imported"]), 1)
        self.assertEqual(response.json()["already_registered"], [str(self.team)])
        self.assertEqual(ContestTeam.objects.filter(contest=self.target_contest).count(), 2)
        self.assertTrue(ContestTeam.objects.filter(contest=self.target_contest, team=team2).exists())

    def test_a_team_whose_pilot_is_in_another_team_here_is_reported_by_name_not_failed(self):
        # The same pilot flying another aeroplane in the source contest: a pilot can only be in one team per contest.
        clash = self._second_source_team(pilot=self.team.crew.member1, registration="LN-CLASH")
        other = self._second_source_team(registration="LN-OTHER")

        response = self.client.post(
            f"/api/v1/contests/{self.target_contest.pk}/import_teams/",
            {"source_contest": self.source_contest.pk},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        body = response.json()
        registered_here = set(ContestTeam.objects.filter(contest=self.target_contest).values_list("team_id", flat=True))
        # Source rows come in one order or the other; exactly one of the two teams of the shared pilot gets in.
        self.assertIn(other.pk, registered_here)
        self.assertEqual(len(registered_here & {self.team.pk, clash.pk}), 1)
        self.assertEqual(len(body["not_imported"]), 1)
        self.assertIn(body["not_imported"][0]["team"], {str(self.team), str(clash)})
        self.assertIn("already registered", body["not_imported"][0]["reason"])

    @override_settings(ACCESS_ENFORCEMENT_MODE="enforce", DEFAULT_FREE_CONTESTANT_LIMIT=0)
    def test_import_respects_capacity_and_is_all_or_nothing(self):
        pilot2 = Person.objects.create(first_name="Import2", last_name="Pilot", email="import-pilot2@example.com")
        from display.models import Crew

        crew2 = Crew.objects.create(member1=pilot2)
        aeroplane2 = Aeroplane.objects.create(registration="LN-IMPORT2")
        team2 = Team.objects.create(crew=crew2, aeroplane=aeroplane2, club=self.team.club)
        ContestTeam.objects.create(contest=self.source_contest, team=team2, air_speed=80)

        response = self.client.post(
            f"/api/v1/contests/{self.target_contest.pk}/import_teams/",
            {"source_contest": self.source_contest.pk},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        # Neither team was imported - the failed second row rolled back the first too.
        self.assertEqual(ContestTeam.objects.filter(contest=self.target_contest).count(), 0)
