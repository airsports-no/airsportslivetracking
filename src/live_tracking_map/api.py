from rest_framework import permissions
from rest_framework.routers import APIRootView
from rest_framework_nested import routers

from django.urls import path, include

from display.viewsets_declarations import ContestantDeclarationViewSet
from display.viewsets_flight_summaries import FlightSummaryViewSet
from display.viewsets_series import SeriesRequestViewSet, SeriesViewSet
from display.viewsets_squadrons import SquadronInvitationViewSet, SquadronJoinViewSet, SquadronViewSet
from display.viewsets import (
    AdminActivityTrendsViewSet,
    AdminFlightStatsViewSet,
    AdminMobileAppsViewSet,
    AdminSystemStatsViewSet,
    AdminUpcomingContestantsViewSet,
    AdminUserFlightsViewSet,
    ContestViewSet,
    ImportFCNavigationTask,
    ImportFCNavigationTaskTeamId,
    NavigationTaskViewSet,
    TaskViewSet,
    TaskTestViewSet,
    ContestTeamViewSet,
    ContestantViewSet,
    ContestantTeamIdViewSet,
    UserPersonViewSet,
    AircraftViewSet,
    ClubViewSet,
    TeamViewSet,
    GetScorecardsViewSet,
    EditableRouteViewSet,
    PhotoViewSet,
    NewsletterSubscriberViewSet,
    HighlightedContestViewSet,
)


class PublicAPIRootView(APIRootView):
    """The browsable index of /api/v1/: only the names of the routes, open as before the API denied by default."""

    permission_classes = [permissions.AllowAny]


router = routers.DefaultRouter()
router.APIRootView = PublicAPIRootView
router.register(r"contests", ContestViewSet, basename="contests")
router.register(r"highlighted_contests", HighlightedContestViewSet, basename="highlighted_contests")
router.register(r"contestant", ContestantViewSet, basename="all-contestants")
router.register(r"newsletter", NewsletterSubscriberViewSet, basename="newsletter")
# router.register(r'navigationtasks', NavigationTaskNestedViewSet, basename="rootnavigationtasks")

# router.register(r'routes', RouteViewSet, basename="routes")

navigation_task_router = routers.NestedSimpleRouter(router, r"contests", lookup="contest")
navigation_task_router.register(r"importnavigationtask", ImportFCNavigationTask, basename="importnavigationtask")
navigation_task_router.register(
    r"importnavigationtaskteamid", ImportFCNavigationTaskTeamId, basename="importnavigationtaskteamid"
)
navigation_task_router.register(r"navigationtasks", NavigationTaskViewSet, basename="navigationtasks")
navigation_task_router.register(r"tasks", TaskViewSet, basename="tasks")
navigation_task_router.register(r"tasktests", TaskTestViewSet, basename="tasktests")
navigation_task_router.register(r"contestteams", ContestTeamViewSet, basename="contestteams")

contestant_router = routers.NestedSimpleRouter(
    navigation_task_router, r"navigationtasks", "navigationtasks", lookup="navigationtask"
)
contestant_router.register(r"contestants", ContestantViewSet, basename="contestants")
contestant_router.register(r"contestantsteamid", ContestantTeamIdViewSet, basename="contestantsteamid")

router.register(r"userprofile", UserPersonViewSet, basename="userprofile")
router.register(r"aircraft", AircraftViewSet, basename="aircraft")
router.register(r"clubs", ClubViewSet, basename="clubs")
router.register(r"declarations", ContestantDeclarationViewSet, basename="declarations")
router.register(r"flight_summaries", FlightSummaryViewSet, basename="flight-summaries")
router.register(r"series", SeriesViewSet, basename="series")
router.register(r"series_requests", SeriesRequestViewSet, basename="series-requests")
router.register(r"squadrons", SquadronViewSet, basename="squadrons")
router.register(r"squadron_invitations", SquadronInvitationViewSet, basename="squadron-invitations")
router.register(r"squadron_join", SquadronJoinViewSet, basename="squadron-join")
router.register(r"teams", TeamViewSet, basename="teams")
router.register(r"scorecards", GetScorecardsViewSet, basename="scorecards")
router.register(r"editableroutes", EditableRouteViewSet, basename="editableroutes")
router.register(r"photos", PhotoViewSet, basename="photos")
router.register(r"admin/flight-stats", AdminFlightStatsViewSet, basename="admin-flight-stats")
router.register(r"admin/upcoming-contestants", AdminUpcomingContestantsViewSet, basename="admin-upcoming-contestants")
router.register(r"admin/system-stats", AdminSystemStatsViewSet, basename="admin-system-stats")
router.register(r"admin/mobile-apps", AdminMobileAppsViewSet, basename="admin-mobile-apps")
router.register(r"admin/activity-trends", AdminActivityTrendsViewSet, basename="admin-activity-trends")
router.register(r"admin/user-flights", AdminUserFlightsViewSet, basename="admin-user-flights")
# results_details_router = routers.NestedSimpleRouter(router, r'contestresults', lookup='contest')
# results_details_router.register(r'details', ContestResultsDetailsViewSet, basename="contestresultsdetails")

urlpatterns = [
    path("", include(router.urls)),
    path("", include(navigation_task_router.urls)),
    path("", include(contestant_router.urls)),
    # path('', include(results_details_router.urls))
]
