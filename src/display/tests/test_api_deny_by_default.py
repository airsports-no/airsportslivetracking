"""
The API denies by default (REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"] is IsAuthenticated): a view that forgets its
permission classes needs a signed-in user instead of being open to everybody. The public endpoints name their own
permission classes. The permission classes of the routes nested under contests/<contest_pk>/ refuse a write when the
URL has no contest: the top-level contestant/ route may read, and act on one contestant (checked against the
contestant's own contest), but not create one.
"""

import datetime
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Permission
from django.test import SimpleTestCase, override_settings
from django.urls import URLResolver, get_resolver, reverse
from guardian.shortcuts import assign_perm
from rest_framework import permissions, status
from rest_framework.settings import api_settings
from rest_framework.test import APITestCase
from rest_framework.views import APIView

from display import permissions as display_permissions
from display.default_scorecards.create_scorecards import create_scorecards
from display.models import Aeroplane, Contest, Contestant, Crew, EditableRoute, NavigationTask, Person, Scorecard, Team
from utilities.mock_utilities import TraccarMock

START = datetime.datetime(2026, 8, 1, 9, 0, tzinfo=datetime.timezone.utc)
FINISH = datetime.datetime(2026, 8, 1, 17, 0, tzinfo=datetime.timezone.utc)

# The API views that let anybody in for at least one route and method: by their permission classes (of the class, the
# function view or an @action), or by what their get_permissions() returns. A new one must be added here on purpose: an
# endpoint open to everybody is a decision, not a default.
ALLOW_ANY_VIEWS = {
    "display.viewsets.GetScorecardsViewSet",
    "display.viewsets.HighlightedContestViewSet",
    "display.viewsets.NewsletterSubscriberViewSet",
    # get_permissions(): AllowAny for safe methods (public series and standings), IsAuthenticated for the rest
    "display.viewsets_series.SeriesViewSet",
    # get_permissions(): AllowAny except generate (superusers); the views check flight_summaries.may_view themselves
    "display.viewsets_flight_summaries.FlightSummaryViewSet",
    "drf_spectacular.views.SpectacularAPIView",
    "drf_spectacular.views.SpectacularRedocView",
    "drf_spectacular.views.SpectacularSwaggerView",
    "live_tracking_map.api.PublicAPIRootView",
}

# The API views that override get_permissions(), so their permission_classes alone do not say who may come in. Each
# one is listed with the reason; test_views_open_to_everybody_are_the_known_ones also calls it for every route.
GET_PERMISSIONS_VIEWS = {
    # Open for safe methods, see ALLOW_ANY_VIEWS
    "display.viewsets_series.SeriesViewSet",
    # Open except generate, see ALLOW_ANY_VIEWS
    "display.viewsets_flight_summaries.FlightSummaryViewSet",
    # Only stricter: destroy and delete_photo_observation need ContestantDestroyPermissions, else permission_classes
    "display.viewsets.ContestantViewSet",
}


def _walk(patterns, prefix=""):
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            yield from _walk(pattern.url_patterns, prefix + str(pattern.pattern))
        else:
            yield prefix + str(pattern.pattern), pattern


def _function_view(view_class):
    """The function behind an @api_view view (rest_framework.decorators.api_view wraps it in a handler per method)."""
    for method in view_class.http_method_names:
        handler = view_class.__dict__.get(method)
        if handler is not None and handler.__closure__:
            for cell in handler.__closure__:
                if callable(cell.cell_contents):
                    return cell.cell_contents
    return None


def _view_name(view_class, function=None):
    if function is not None:
        return f"{function.__module__}.{function.__name__}"
    return f"{view_class.__module__}.{view_class.__name__}"


def _names_its_permissions(view_class, function=None) -> bool:
    if function is not None:
        return hasattr(function, "permission_classes")
    for klass in view_class.__mro__:
        if klass is APIView:
            return False
        if "permission_classes" in klass.__dict__ or "get_permissions" in klass.__dict__:
            return True
    return False


def _api_views():
    """(route, view class, function of an @api_view or None, callback) of every Django REST framework view in the URLs."""
    for route, pattern in _walk(get_resolver().url_patterns):
        view_class = getattr(pattern.callback, "cls", None)
        if view_class is None or not issubclass(view_class, APIView):
            continue
        function = _function_view(view_class) if view_class.__name__ == "WrappedAPIView" else None
        yield route, view_class, function, pattern.callback


def _overrides_get_permissions(view_class) -> bool:
    for klass in view_class.__mro__:
        if klass is APIView:
            return False
        if "get_permissions" in klass.__dict__:
            return True
    return False


def _contains_allow_any(permission_classes) -> bool:
    return any(permission is permissions.AllowAny for permission in permission_classes or [])


def _lets_anybody_in(view_class, callback) -> bool:
    """Whether a route lets anybody in for one of its methods: what the view's get_permissions() returns for it."""
    actions = getattr(callback, "actions", None) or {
        method: None for method in view_class.http_method_names if hasattr(view_class, method)
    }
    for method, action in actions.items():
        # As the view is set up for the request: the route's initkwargs carry an @action's own permission_classes
        view = view_class(**getattr(callback, "initkwargs", {}))
        view.request = SimpleNamespace(method=method.upper(), user=AnonymousUser(), query_params={})
        view.action = action
        view.kwargs = {}
        view.args = ()
        view.format_kwarg = None
        if any(isinstance(permission, permissions.AllowAny) for permission in view.get_permissions()):
            return True
    return False


class TestEveryApiViewIsCovered(SimpleTestCase):
    def test_default_is_authenticated(self):
        self.assertEqual([permissions.IsAuthenticated], list(api_settings.DEFAULT_PERMISSION_CLASSES))

    def test_every_view_names_its_permissions_or_needs_a_user(self):
        views = list(_api_views())
        self.assertGreater(len(views), 100)
        for route, view_class, function, _callback in views:
            with self.subTest(route=route, view=_view_name(view_class, function)):
                if not _names_its_permissions(view_class, function):
                    self.assertEqual([permissions.IsAuthenticated], list(view_class.permission_classes))

    def test_views_open_to_everybody_are_the_known_ones(self):
        open_views = set()
        for _route, view_class, function, callback in _api_views():
            name = _view_name(view_class, function)
            if _contains_allow_any(view_class.permission_classes) or _lets_anybody_in(view_class, callback):
                open_views.add(name)
            # The @actions' own permission classes, also of actions some route above may not reach
            if function is None and hasattr(view_class, "get_extra_actions"):
                for extra_action in view_class.get_extra_actions():
                    if _contains_allow_any(extra_action.kwargs.get("permission_classes")):
                        open_views.add(name)
        self.assertEqual(ALLOW_ANY_VIEWS, open_views)

    def test_views_overriding_get_permissions_are_the_known_ones(self):
        overriding = {
            _view_name(view_class, function)
            for _route, view_class, function, _callback in _api_views()
            if function is None and _overrides_get_permissions(view_class)
        }
        self.assertEqual(GET_PERMISSIONS_VIEWS, overriding)


class TestPermissionsWithoutContestInUrl(SimpleTestCase):
    """The permission classes of the nested routes, reached by a URL without contests/<contest_pk>/."""

    CLASSES = [
        display_permissions.TeamContestPermissions,
        display_permissions.TaskContestPermissions,
        display_permissions.TaskTestContestPermissions,
        display_permissions.ContestTeamContestPermissions,
        display_permissions.NavigationTaskContestPermissions,
        display_permissions.NavigationTaskManagerPermissions,
        display_permissions.NavigationTaskChangeContestPermissions,
    ]

    @staticmethod
    def _request(method):
        return SimpleNamespace(method=method, user=AnonymousUser())

    def test_reads_go_on_to_the_object_permissions(self):
        for permission_class in self.CLASSES + [display_permissions.ContestantNavigationTaskContestPermissions]:
            for detail in (False, True):
                with self.subTest(permission=permission_class.__name__, detail=detail):
                    view = SimpleNamespace(kwargs={}, detail=detail)
                    self.assertTrue(permission_class().has_permission(self._request("GET"), view))

    def test_writes_are_refused(self):
        for permission_class in self.CLASSES:
            for method in ("POST", "PUT", "PATCH", "DELETE"):
                for detail in (False, True):
                    with self.subTest(permission=permission_class.__name__, method=method, detail=detail):
                        view = SimpleNamespace(kwargs={}, detail=detail)
                        self.assertFalse(permission_class().has_permission(self._request(method), view))

    def test_contestant_collection_writes_are_refused(self):
        for permission_class in (
            display_permissions.ContestantNavigationTaskContestPermissions,
            display_permissions.ContestantDestroyPermissions,
        ):
            for method in ("POST", "PUT", "PATCH", "DELETE"):
                with self.subTest(permission=permission_class.__name__, method=method):
                    view = SimpleNamespace(kwargs={}, detail=False)
                    self.assertFalse(permission_class().has_permission(self._request(method), view))

    def test_contestant_detail_writes_go_on_to_the_object_permissions(self):
        # One contestant of the top-level route: checked against its own contest (has_object_permission or the action)
        for permission_class in (
            display_permissions.ContestantNavigationTaskContestPermissions,
            display_permissions.ContestantDestroyPermissions,
        ):
            for method in ("POST", "PUT", "PATCH", "DELETE"):
                with self.subTest(permission=permission_class.__name__, method=method):
                    view = SimpleNamespace(kwargs={"pk": "1"}, detail=True)
                    self.assertTrue(permission_class().has_permission(self._request(method), view))


@override_settings(ACCESS_ENFORCEMENT_MODE="audit")
@patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
@patch("display.signals.get_traccar_instance", return_value=TraccarMock)
class TestApiAccess(APITestCase):
    @patch("display.models.contestant.get_traccar_instance", return_value=TraccarMock)
    @patch("display.signals.get_traccar_instance", return_value=TraccarMock)
    def setUp(self, *_args):
        create_scorecards()
        scorecard = Scorecard.get_originals().get(shortcut_name="FAI Precision")
        self.manager = get_user_model().objects.create(email="deny-default-manager@example.com")
        self.manager.user_permissions.add(Permission.objects.get(codename="add_contest"))
        self.signed_in = get_user_model().objects.create(email="deny-default-user@example.com")
        self.contest = Contest.objects.create(
            name="Deny by default contest",
            time_zone="Europe/Oslo",
            start_time=START,
            finish_time=FINISH,
            location="60.0,11.0",
            created_by=self.manager,
            is_public=True,
        )
        for permission in ("view_contest", "change_contest", "delete_contest"):
            assign_perm(permission, self.manager, self.contest)
        with open("display/tests/NM.csv", "r") as file:
            editable_route, _ = EditableRoute.create_from_csv("Deny by default route", file.readlines()[1:])
        route = editable_route.create_precision_route(True, scorecard)
        self.task = NavigationTask.create(
            name="Deny by default task",
            contest=self.contest,
            route=route,
            original_scorecard=scorecard,
            start_time=START,
            finish_time=FINISH,
            is_public=True,
        )
        get_user_model().objects.create(email="deny-default-pilot@example.com")
        self.team = Team.objects.create(
            crew=Crew.objects.create(
                member1=Person.objects.create(
                    first_name="Deny", last_name="Pilot", email="deny-default-pilot@example.com"
                )
            ),
            aeroplane=Aeroplane.objects.create(registration="LN-DBD"),
        )
        self.contestant = Contestant.objects.create(
            navigation_task=self.task,
            team=self.team,
            contestant_number=1,
            takeoff_time=START + datetime.timedelta(hours=1),
            tracker_start_time=START + datetime.timedelta(minutes=50),
            finished_by_time=START + datetime.timedelta(hours=3),
            minutes_to_starting_point=5,
            air_speed=70,
            wind_speed=0,
            wind_direction=0,
        )

    def _contestant_payload(self, number):
        return {
            "team": self.team.pk,
            "contestant_number": number,
            "takeoff_time": "2026-08-01T11:55:00Z",
            "adaptive_start": False,
            "tracker_start_time": "2026-08-01T11:45:00Z",
            "finished_by_time": "2026-08-01T13:30:00Z",
            "minutes_to_starting_point": 5,
            "air_speed": 70,
            "wind_direction": 0,
            "wind_speed": 0,
            "gate_times": {},
        }

    def test_public_endpoints_answer_anonymous_callers(self, *_args):
        for url in (
            "/api/v1/",
            "/api/v1/contests/",
            f"/api/v1/contests/{self.contest.pk}/",
            "/api/v1/highlighted_contests/",
            f"/api/v1/contests/{self.contest.pk}/navigationtasks/{self.task.pk}/",
            f"/api/v1/contests/{self.contest.pk}/navigationtasks/{self.task.pk}/contestants/",
            f"/api/v1/contestant/{self.contestant.pk}/",
            "/api/v1/scorecards/",
            "/api/v1/scorecards/choices/",
            "/api/v1/series/",
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(status.HTTP_200_OK, response.status_code, response.content[:300])

    def test_private_endpoints_refuse_anonymous_callers(self, *_args):
        for method, url in (
            ("get", "/api/v1/aircraft/"),
            ("get", "/api/v1/editableroutes/"),
            ("get", "/api/v1/admin/flight-stats/"),
            ("get", "/api/v1/scorecards/explanation/"),
            ("post", reverse("getcountrycode")),
            ("get", reverse("navigationtask_getrunningcalculators", kwargs={"pk": self.task.pk})),
            ("post", "/api/v1/contestant/"),
        ):
            with self.subTest(method=method, url=url):
                response = getattr(self.client, method)(url)
                self.assertIn(
                    response.status_code,
                    (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
                    response.content[:300],
                )

    def test_root_contestant_create_is_refused_for_a_signed_in_user(self, *_args):
        self.client.force_login(self.signed_in)
        for name in ("all-contestants-list", "all-contestants-create-with-team"):
            with self.subTest(name=name):
                response = self.client.post(reverse(name), self._contestant_payload(2), format="json")
                self.assertEqual(status.HTTP_403_FORBIDDEN, response.status_code, response.content)
        self.assertEqual(1, Contestant.objects.count())

    def test_root_contestant_create_is_refused_for_the_organiser_too(self, *_args):
        # The route has no task to create the contestant in: the nested route is the one to use.
        self.client.force_login(self.manager)
        response = self.client.post(reverse("all-contestants-list"), self._contestant_payload(2), format="json")
        self.assertEqual(status.HTTP_403_FORBIDDEN, response.status_code, response.content)
        self.assertEqual(1, Contestant.objects.count())

    def test_root_contestant_detail_write_is_checked_against_its_contest(self, *_args):
        self.client.force_login(self.signed_in)
        response = self.client.delete(reverse("all-contestants-detail", kwargs={"pk": self.contestant.pk}))
        self.assertIn(response.status_code, (status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND), response.content)
        self.assertTrue(Contestant.objects.filter(pk=self.contestant.pk).exists())

    def test_nested_contestant_create_by_the_organiser_still_works(self, *_args):
        self.client.force_login(self.manager)
        response = self.client.post(
            reverse("contestants-list", kwargs={"contest_pk": self.contest.pk, "navigationtask_pk": self.task.pk}),
            self._contestant_payload(2),
            format="json",
        )
        self.assertEqual(status.HTTP_200_OK, response.status_code, response.content)
        self.assertEqual(2, Contestant.objects.filter(navigation_task=self.task).count())
