from django.core.exceptions import ObjectDoesNotExist
from guardian.mixins import PermissionRequiredMixin
from rest_framework import permissions
from rest_framework.generics import get_object_or_404
from rest_framework.permissions import SAFE_METHODS

from display.models import Contest
from display.services.contest_visibility import can_view_contest, can_view_navigation_task, is_contest_audience


def _without_contest_in_url(request) -> bool:
    """
    has_permission of the classes below for a URL without contests/<contest_pk>/: reads go on to the object
    permissions, which look at the object's own contest; a write is refused, there is no contest to check it against.
    """
    return request.method in SAFE_METHODS


class IsSuperUser(permissions.BasePermission):
    """
    Allows access only to super users.
    """

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_superuser)


class ContestPermissionsWithoutObjects(permissions.BasePermission):
    def has_permission(self, request, view):
        if request.method in ["POST"]:
            return request.user.has_perm("display.add_contest")
        if request.method in ["PUT", "PATCH"]:
            return request.user.has_perm("display.change_contest")
        if request.method in ["DELETE"]:
            return request.user.has_perm("display.delete_contest")
        return request.method in SAFE_METHODS


class ContestPermissions(ContestPermissionsWithoutObjects):
    def has_object_permission(self, request, view, obj):
        if request.method in ["GET"]:
            return is_contest_audience(request.user, obj)
        if request.method in ["POST"]:
            return request.user.has_perm("display.add_contest", obj)
        if request.method in ["PUT", "PATCH"]:
            return request.user.has_perm("display.change_contest", obj)
        if request.method in ["DELETE"]:
            return request.user.has_perm("display.delete_contest", obj)
        return False


class EditableRoutePermission(ContestPermissionsWithoutObjects):
    def has_permission(self, request, view):
        return request.user.has_perm("display.add_editableroute")

    def has_object_permission(self, request, view, obj):
        if request.method in ["GET"]:
            return request.user.has_perm("display.view_editableroute", obj)
        if request.method in ["POST"]:
            return request.user.has_perm("display.add_editableroute", obj)
        if request.method in ["PUT", "PATCH"]:
            return request.user.has_perm("display.change_editableroute", obj)
        if request.method in ["DELETE"]:
            return request.user.has_perm("display.delete_editableroute", obj)
        return False


class OrganiserPermission(permissions.BasePermission):
    def has_permission(self, request, view):
        return request.user.has_perm("display.add_contest")


class ContestModificationPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        return True

    def has_object_permission(self, request, view, obj):
        return request.user.has_perm("display.change_contest", obj)


class ContestPublicPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        return request.method in SAFE_METHODS

    def has_object_permission(self, request, view, obj):
        if request.method in ["GET"]:
            return obj.is_public
        return False


class ContestPublicModificationPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        return True

    def has_object_permission(self, request, view, obj):
        """Signing up and withdrawing: anybody may take part in a contest they may see."""
        return can_view_contest(request.user, obj) or request.user.has_perm("display.change_contest", obj)


class TaskTestContestPublicPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        return request.method in SAFE_METHODS

    def has_object_permission(self, request, view, obj):
        if request.method in ["GET"]:
            return obj.task.contest.is_public
        return False


class TaskContestPublicPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        return request.method in SAFE_METHODS

    def has_object_permission(self, request, view, obj):
        if request.method in ["GET"]:
            return obj.contest.is_public
        return False


class TeamContestPublicPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        return request.method in SAFE_METHODS

    def has_object_permission(self, request, view, obj):
        pk = view.kwargs.get("contest_pk")
        contest = get_object_or_404(Contest, pk=pk)
        if request.method in ["GET"]:
            return contest.is_public
        return False


class NavigationTaskPublicPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        return request.method in SAFE_METHODS

    def has_object_permission(self, request, view, obj):
        if request.method in ["GET"]:
            return obj.is_public and obj.contest.is_public
        return False


class ContestantPublicPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        return request.method in SAFE_METHODS

    def has_object_permission(self, request, view, obj):
        if request.method in ["GET"]:
            return obj.navigation_task.is_public and obj.navigation_task.contest.is_public
        return False


class TeamContestPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        pk = view.kwargs.get("contest_pk")
        if not pk:
            return _without_contest_in_url(request)
        contest = get_object_or_404(Contest, pk=pk)
        return request.user.has_perm("display.change_contest", contest)

    def has_object_permission(self, request, view, obj):
        pk = view.kwargs.get("contest_pk")
        contest = get_object_or_404(Contest, pk=pk)
        if request.method in ["GET"]:
            return request.user.has_perm("view_contest", contest)
        if request.method in ["POST"]:
            return request.user.has_perm("add_contest", contest)
        if request.method in ["PUT", "PATCH"]:
            return request.user.has_perm("change_contest", contest)
        if request.method in ["DELETE"]:
            return request.user.has_perm("delete_contest", contest)
        return False


class ChangeContestKeyPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        pk = view.kwargs.get("id")
        if not pk:
            return False
        contest = get_object_or_404(Contest, pk=pk)
        return request.user.has_perm("display.change_contest", contest)


class TaskContestPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        pk = view.kwargs.get("contest_pk")
        if not pk:
            return _without_contest_in_url(request)
        contest = get_object_or_404(Contest, pk=pk)
        if request.method in SAFE_METHODS:
            return is_contest_audience(request.user, contest)
        return request.user.has_perm("display.change_contest", contest)

    def has_object_permission(self, request, view, obj):
        if request.method in ["GET"]:
            return is_contest_audience(request.user, obj.contest)
        if request.method in ["POST"]:
            return request.user.has_perm("display.change_contest", obj.contest)
        if request.method in ["PUT", "PATCH"]:
            return request.user.has_perm("display.change_contest", obj.contest)
        if request.method in ["DELETE"]:
            return request.user.has_perm("display.change_contest", obj.contest)
        return False


class TaskTestContestPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        pk = view.kwargs.get("contest_pk")
        if not pk:
            return _without_contest_in_url(request)
        contest = get_object_or_404(Contest, pk=pk)
        if request.method in SAFE_METHODS:
            return is_contest_audience(request.user, contest)
        return request.user.has_perm("display.change_contest", contest)

    def has_object_permission(self, request, view, obj):
        if request.method in ["GET"]:
            return is_contest_audience(request.user, obj.task.contest)
        if request.method in ["POST"]:
            return request.user.has_perm("display.change_contest", obj.task.contest)
        if request.method in ["PUT", "PATCH"]:
            return request.user.has_perm("display.change_contest", obj.task.contest)
        if request.method in ["DELETE"]:
            return request.user.has_perm("display.change_contest", obj.task.contest)
        return False


class ContestTeamContestPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        pk = view.kwargs.get("contest_pk")
        if not pk:
            return _without_contest_in_url(request)
        contest = get_object_or_404(Contest, pk=pk)
        return request.user.has_perm("display.change_contest", contest)

    def has_object_permission(self, request, view, obj):
        if request.method in ["GET"]:
            # The registrations' tracking set-up is for the organisers; the audience sees teams through the contest
            return request.user.has_perm("change_contest", obj.contest)
        if request.method in ["POST"]:
            return request.user.has_perm("add_contest", obj.contest)
        if request.method in ["PUT", "PATCH"]:
            return request.user.has_perm("change_contest", obj.contest)
        if request.method in ["DELETE"]:
            return request.user.has_perm("delete_contest", obj.contest)
        return False


class NavigationTaskContestPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        pk = view.kwargs.get("contest_pk")
        if not pk:
            return _without_contest_in_url(request)
        contest = get_object_or_404(Contest, pk=pk)
        if request.method in SAFE_METHODS:
            return is_contest_audience(request.user, contest)
        return request.user.has_perm("display.change_contest", contest)

    def has_object_permission(self, request, view, obj):
        if request.method in ["GET"]:
            return is_contest_audience(request.user, obj.contest)
        if request.method in ["POST"]:
            return request.user.has_perm("change_contest", obj.contest)
        if request.method in ["PUT", "PATCH"]:
            return request.user.has_perm("change_contest", obj.contest)
        if request.method in ["DELETE"]:
            return request.user.has_perm("delete_contest", obj.contest)
        return False


class NavigationTaskManagerPermissions(permissions.BasePermission):
    """Organiser screens of a navigation task: reading them needs change_contest as well, the audience is not enough."""

    def has_permission(self, request, view):
        pk = view.kwargs.get("contest_pk")
        if not pk:
            return _without_contest_in_url(request)
        contest = get_object_or_404(Contest, pk=pk)
        return request.user.has_perm("display.change_contest", contest)

    def has_object_permission(self, request, view, obj):
        if request.method == "DELETE":
            return request.user.has_perm("display.delete_contest", obj.contest)
        return request.user.has_perm("display.change_contest", obj.contest)


class NavigationTaskChangeContestPermissions(permissions.BasePermission):
    """Organiser tools of a navigation task whose every method, DELETE too, only needs change_contest of the contest."""

    def has_permission(self, request, view):
        pk = view.kwargs.get("contest_pk")
        if not pk:
            return _without_contest_in_url(request)
        contest = get_object_or_404(Contest, pk=pk)
        return request.user.has_perm("display.change_contest", contest)

    def has_object_permission(self, request, view, obj):
        return request.user.has_perm("display.change_contest", obj.contest)


class NavigationTaskParticipantPermissions(permissions.BasePermission):
    """Registering and cancelling one's own flight: anybody who may see the task may take part in it."""

    def has_permission(self, request, view):
        return True

    def has_object_permission(self, request, view, obj):
        return can_view_navigation_task(request.user, obj) or request.user.has_perm("display.change_contest", obj.contest)


class NavigationTaskSelfManagementPermissions(permissions.BasePermission):
    def has_object_permission(self, request, view, obj):
        return obj.allow_self_management


class ContestantNavigationTaskContestPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        pk = view.kwargs.get("contest_pk")
        if not pk:
            # The top-level contestant/ route: an action on one contestant (detail=True) is checked against the
            # contestant's own contest, in has_object_permission or by the action itself (the crew registering a photo
            # observation). A write to the collection (create, create_with_team) has no contest to check against.
            return request.method in SAFE_METHODS or bool(getattr(view, "detail", False))
        contest = get_object_or_404(Contest, pk=pk)
        if request.method in SAFE_METHODS:
            return is_contest_audience(request.user, contest)
        return request.user.has_perm("display.change_contest", contest)

    def has_object_permission(self, request, view, obj):
        if request.method in ["GET"]:
            return is_contest_audience(request.user, obj.navigation_task.contest)
        if request.method in ["POST"]:
            return request.user.has_perm("change_contest", obj.navigation_task.contest)
        if request.method in ["PUT", "PATCH"]:
            return request.user.has_perm("change_contest", obj.navigation_task.contest)
        if request.method in ["DELETE"]:
            return request.user.has_perm("delete_contest", obj.navigation_task.contest)
        return False


class ContestantDestroyPermissions(ContestantNavigationTaskContestPermissions):
    """
    ContestantViewSet.destroy() uses this instead of ContestantNavigationTaskContestPermissions -
    deleting a single contestant is authorized the same way the classic ContestantDeleteView was,
    via "change_contest", not the stricter "delete_contest" the base class's DELETE branch maps
    to (that's reserved for deleting the whole Contest).
    """

    def has_object_permission(self, request, view, obj):
        if request.method == "DELETE":
            return request.user.has_perm("change_contest", obj.navigation_task.contest)
        return super().has_object_permission(request, view, obj)


class RoutePermissions(permissions.BasePermission):
    def has_object_permission(self, request, view, obj):
        if request.method in ["GET"]:
            return request.user.has_perm("view_route", obj.navigation_task)
        if request.method in ["POST"]:
            return request.user.has_perm("add_route", obj.navigation_task)
        if request.method in ["PUT", "PATCH"]:
            return request.user.has_perm("change_route", obj.navigation_task)
        if request.method in ["DELETE"]:
            return request.user.has_perm("delete_route", obj.navigation_task)
        return False


class TeamPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return request.user.is_authenticated
        if request.method == "POST":
            return request.user.has_perm("display.add_contest")
        return request.user.is_authenticated

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return request.user.has_perm("display.change_contest") or request.user.has_perm("display.change_contest", obj)


class PhotoPermissions(permissions.BasePermission):
    def has_permission(self, request, view):
        return True

    def has_object_permission(self, request, view, obj):
        if request.user.is_superuser:
            return True

        try:
            # NavigationTask is OneToOne to Route. Reverse relation is 'navigationtask'
            nav_task = obj.route.navigationtask
            contest = nav_task.contest
        except (AttributeError, ObjectDoesNotExist):
            # Fallback for photos that might be on routes not yet linked to a task (though unlikely in this UI)
            return False

        if request.method in SAFE_METHODS:
            return can_view_navigation_task(request.user, nav_task)

        return request.user.has_perm("display.change_contest", contest) or request.user.has_perm(
            "change_contest", contest
        )
