import datetime
import logging
import uuid
from functools import wraps
from random import choice
from string import ascii_lowercase, ascii_uppercase, digits

from django.contrib.auth.models import Group, User
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver
from guardian.models import GroupObjectPermission, UserObjectPermission

from display.flight_order_and_maps.map_plotter_shared_utilities import country_code_to_map_source
from display.models import (
    TRACKING_DEVICE,
    Aeroplane,
    Club,
    Contest,
    Contestant,
    ContestantTaskConfiguration,
    ContestantTrack,
    ContestSummary,
    ContestTeam,
    ContestTokenAssignment,
    Crew,
    EmailMapLink,
    EditableRoute,
    FlightOrderConfiguration,
    MyUser,
    NavigationTask,
    Person,
    Photo,
    Route,
    ScoreLogEntry,
    SquadronContestShare,
    SquadronMembership,
    Task,
    TaskSummary,
    TaskTest,
    TeamTestScore,
    UserTokenGrant,
)
from display.models.scorecard_and_gate_score import Scorecard
from display.services.person_devices import (
    ensure_pending_person_devices,
    ensure_tracker_device,
    register_person_devices,
)
from display.utilities.calculator_termination_utilities import shorten_termination_request
from display.utilities.traccar_factory import get_traccar_instance
from display.utilities.tracking_definitions import TrackingService

logger = logging.getLogger(__name__)


CONTEST_LIST_VERSION_KEY = "contest_list_version"

# Contestant fields that neither the contest list nor the contest detail (ContestSerialiser, with its
# NavigationTasksLightSerialiser and ContestantTickerSerialiser) shows or filters on. A save(update_fields=...) that
# touches only these does not change any list, so it does not bump contest_list_version: the position processor and
# the live calculators write some of them during a contest, and every bump makes every browser and the CDN fetch the
# lists again. Deliberately short: a field missing here only costs a needless bump, a field wrongly here leaves a
# list stale for 24 hours. finished_by_time is not here (the ticker of active contestants shows it).
CONTESTANT_FIELDS_NOT_IN_CONTEST_LISTS = frozenset(
    {
        "has_been_tracked_by_simulator",
        "blocked_positions_at",
        "mock_positions_at",
        "predefined_gate_times",
        "annotation_index",
        "track_version",
        "score_version",
    }
)


def _fresh_contest_list_version() -> int:
    # Timestamp-based so that a missing key (a cleared cache) never starts again at a number an ETag in a CDN or a
    # browser was already made from.
    return int(datetime.datetime.now(datetime.timezone.utc).timestamp())


def bump_contest_list_version():
    """
    Atomically increments contest_list_version (Redis INCR). When the key is missing it is created with a fresh
    timestamp (add, so a concurrent bump is not overwritten); it is never set back to a lower number. Kept in the
    default cache with no timeout: Redis evicts only keys with a TTL (volatile-lru), and nothing flushes that cache in
    production any more (see settings.CACHES).
    """
    try:
        try:
            new_version = cache.incr(CONTEST_LIST_VERSION_KEY)
        except ValueError:
            # Missing key. If another process creates it first, add() fails and the increment is retried.
            new_version = _fresh_contest_list_version()
            if not cache.add(CONTEST_LIST_VERSION_KEY, new_version, timeout=None):
                new_version = cache.incr(CONTEST_LIST_VERSION_KEY)
        logger.debug(f"Updated contest_list_version to {new_version}")
    except Exception as e:
        # Redis is down: nothing can be written. get_contest_list_version() then serves a fresh timestamp per request.
        logger.error(f"Failed to update contest_list_version: {e}")


def invalidate_contest_list_cache(sender, **kwargs):
    """
    Bumps contest_list_version once the change is committed, not in post_save: a list request between the save and
    the commit would otherwise read the old rows and cache them for 24 hours under the new version (#742 was the same
    for gate_scorecard_version). Outside a transaction on_commit runs at once; on a rollback it never runs.
    """
    update_fields = kwargs.get("update_fields")
    if sender is Contestant and update_fields and set(update_fields) <= CONTESTANT_FIELDS_NOT_IN_CONTEST_LISTS:
        return
    transaction.on_commit(bump_contest_list_version)


@receiver(post_save, sender=Contest)
@receiver(post_delete, sender=Contest)
@receiver(post_save, sender=NavigationTask)
@receiver(post_delete, sender=NavigationTask)
@receiver(post_save, sender=ContestTeam)
@receiver(post_delete, sender=ContestTeam)
@receiver(post_save, sender=Contestant)
@receiver(post_delete, sender=Contestant)
@receiver(post_save, sender=ContestTokenAssignment)
@receiver(post_delete, sender=ContestTokenAssignment)
@receiver(post_save, sender=UserTokenGrant)
# Who is in a squadron and which contests it has decides which private contests a user's list holds
@receiver(post_save, sender=SquadronMembership)
@receiver(post_delete, sender=SquadronMembership)
@receiver(post_save, sender=SquadronContestShare)
@receiver(post_delete, sender=SquadronContestShare)
def invalid_cache_handler(sender, **kwargs):
    invalidate_contest_list_cache(sender, **kwargs)


@receiver(post_save, sender=UserObjectPermission)
@receiver(post_delete, sender=UserObjectPermission)
@receiver(post_save, sender=GroupObjectPermission)
@receiver(post_delete, sender=GroupObjectPermission)
def invalidate_contest_list_on_permission_change(sender, instance, **kwargs):
    """Who has a permission on a contest decides which contests a user's cached list holds (and whether they edit it)."""
    if instance.content_type_id == ContentType.objects.get_for_model(Contest).pk:
        invalidate_contest_list_cache(sender, **kwargs)


def prevent_recursion(func):
    @wraps(func)
    def no_recursion(sender, instance=None, **kwargs):
        if not instance:
            return

        if hasattr(instance, "_dirty"):
            return

        func(sender, instance=instance, **kwargs)

        try:
            instance._dirty = True
            instance.save()
        finally:
            del instance._dirty

    return no_recursion


def queue_team_test_score_update(instance: TeamTestScore):
    from websocket_channels import WebsocketFacade

    contest = instance.task_test.task.contest
    team_id = instance.team_id
    task_id = instance.task_test.task_id
    task_test_id = instance.task_test_id
    score_id = instance.pk

    def send_update():
        ws = WebsocketFacade()
        ws.transmit_score_update(
            contest=contest,
            team_id=team_id,
            task_id=task_id,
            task_test_id=task_test_id,
            score_id=score_id,
        )

    transaction.on_commit(send_update)


@receiver(post_delete, sender=Photo)
def auto_delete_file_on_delete(sender, instance: Photo, **kwargs):
    """
    Deletes file from filesystem
    when corresponding Photo object is deleted.
    """
    if instance.file:
        instance.file.delete(save=False)


@receiver(post_save, sender=TaskTest)
def update_score_on_test_configuration_change(sender, instance: TaskTest, **kwargs):
    for team_test_score in instance.teamtestscore_set.all():
        auto_summarise_tests(sender, team_test_score, **kwargs)


@receiver(post_save, sender=TeamTestScore)
@receiver(post_delete, sender=TeamTestScore)
def auto_summarise_tests(sender, instance: TeamTestScore, **kwargs):
    try:
        if instance.task_test.task.autosum_scores:
            task_summary = TaskSummary.objects.filter(task=instance.task_test.task, team=instance.team).first()
            if task_summary is None:
                task_summary = TaskSummary(task=instance.task_test.task, team=instance.team, points=instance.points)
                task_summary._skip_results_broadcast = True
                try:
                    task_summary.save()
                except IntegrityError:
                    task_summary = TaskSummary.objects.get(task=instance.task_test.task, team=instance.team)
            task_summary._skip_results_broadcast = True
            task_summary.update_sum()
    except ObjectDoesNotExist:
        pass


@receiver(post_save, sender=Task)
def update_score_on_task_configuration_change(sender, instance: Task, **kwargs):
    for task_summary in instance.tasksummary_set.all():
        auto_summarise_tasks(sender, task_summary, **kwargs)


@receiver(post_save, sender=TaskSummary)
@receiver(post_delete, sender=TaskSummary)
def auto_summarise_tasks(sender, instance: TaskSummary, **kwargs):
    try:
        if instance.task.contest.autosum_scores:
            for task in Task.objects.filter(contest=instance.task.contest):
                if task.id == instance.task_id:
                    continue
                task_summary = TaskSummary.objects.filter(task=task, team=instance.team).first()
                if task_summary is None:
                    tests = TeamTestScore.objects.filter(team=instance.team, task_test__task=task)
                    if not tests.exists():
                        continue
                    task_summary = TaskSummary(task=task, team=instance.team, points=0)
                    task_summary._skip_results_broadcast = True
                    try:
                        task_summary.save()
                    except IntegrityError:
                        task_summary = TaskSummary.objects.get(task=task, team=instance.team)
                    task_summary._skip_results_broadcast = True
                    task_summary.update_sum()

            contest_summary = ContestSummary.objects.filter(contest=instance.task.contest, team=instance.team).first()
            if contest_summary is None:
                contest_summary = ContestSummary(
                    contest=instance.task.contest, team=instance.team, points=instance.points
                )
                contest_summary._skip_results_broadcast = True
                try:
                    contest_summary.save()
                except IntegrityError:
                    contest_summary = ContestSummary.objects.get(contest=instance.task.contest, team=instance.team)
            contest_summary._skip_results_broadcast = True
            contest_summary.update_sum()
            # Update contestants
            from websocket_channels import WebsocketFacade

            ws = WebsocketFacade()
            for c in instance.team.contestant_set.filter(navigation_task__contest=instance.task.contest):
                ws.transmit_basic_information(c)
    except ObjectDoesNotExist:
        pass


@receiver(pre_save, sender=Contest)
def remember_overall_result_settings(sender, instance: Contest, **kwargs):
    instance._overall_result_before_save = (
        Contest.objects.filter(pk=instance.pk).values_list("overall_result_method", "standings_points_table").first()
        if instance.pk
        else None
    )


@receiver(post_save, sender=Contest)
def recompute_overall_result_on_contest_change(sender, instance: Contest, created=False, **kwargs):
    """Changing the method or the points table changes every overall result, so they are all written again."""
    if created or kwargs.get("raw"):
        return
    before = getattr(instance, "_overall_result_before_save", None)
    now = (instance.overall_result_method, instance.standings_points_table)
    if before is None or tuple(before) == now or not instance.autosum_scores:
        return
    if instance.overall_result_method == Contest.STANDINGS_POINTS:
        from display.services.contest_standings_points import recompute_contest_summaries

        recompute_contest_summaries(instance)
        return
    for contest_summary in ContestSummary.objects.filter(contest=instance):
        contest_summary.contest = instance
        contest_summary._skip_results_broadcast = True
        contest_summary.update_sum()
    from display.services.contest_standings_points import announce_results

    announce_results(instance)


@receiver(pre_delete, sender=Task)
def update_contest_summary_on_task_delete(sender, instance: Task, **kwargs):
    if instance.contest.overall_result_method == Contest.STANDINGS_POINTS:
        # One recomputation for all teams (the task and its results are gone from it by the post_delete signals)
        from display.services.contest_standings_points import recompute_contest_summaries

        recompute_contest_summaries(instance.contest, exclude_task_id=instance.pk)
        return
    for contest_summary in ContestSummary.objects.filter(contest=instance.contest):
        contest_summary.update_sum()


@receiver(pre_delete, sender=TaskTest)
def update_task_summary_on_task_test_delete(sender, instance: TaskTest, **kwargs):
    try:
        for task_summary in TaskSummary.objects.filter(task=instance.task):
            task_summary.update_sum()
    except ObjectDoesNotExist:
        # tasktest deleted already
        pass


@receiver(post_save, sender=ContestTeam)
@receiver(post_delete, sender=ContestTeam)
def post_contest_team_change(sender, instance: ContestTeam, **kwargs):
    from websocket_channels import WebsocketFacade

    ws = WebsocketFacade()
    ws.transmit_teams(instance.contest)


@receiver(post_save, sender=TeamTestScore)
@receiver(post_delete, sender=TeamTestScore)
def post_team_test_score_change(sender, instance: TeamTestScore, **kwargs):
    try:
        queue_team_test_score_update(instance)
    except ObjectDoesNotExist:
        pass


@receiver(post_save, sender=TaskSummary)
@receiver(post_delete, sender=TaskSummary)
def post_task_summary_change(sender, instance: TaskSummary, **kwargs):
    from websocket_channels import WebsocketFacade

    if getattr(instance, "_skip_results_broadcast", False):
        return

    # Resolve eagerly, not inside send_update: if this TaskSummary is being cascade-deleted
    # along with its Task/Contest (e.g. DELETE /api/v1/contests/{pk}/), instance.task.contest
    # is already gone by the time on_commit fires, since that only runs after the whole
    # cascade has committed - raising Task.DoesNotExist from inside Contest.delete() itself
    # (Sentry PYTHON-DJANGO-1M). Contest still exists at signal time since children are
    # deleted before parents.
    try:
        contest = instance.task.contest
    except ObjectDoesNotExist:
        return  # the results task went first (see push_test_change)

    def send_update():
        ws = WebsocketFacade()
        ws.transmit_contest_results(contest)

    transaction.on_commit(send_update)


@receiver(post_save, sender=ContestSummary)
@receiver(post_delete, sender=ContestSummary)
def push_contest_summary_change(sender, instance: ContestSummary, **kwargs):
    from websocket_channels import WebsocketFacade

    if getattr(instance, "_skip_results_broadcast", False):
        return

    # See post_task_summary_change above - resolve eagerly, not inside send_update.
    contest = instance.contest

    def send_update():
        ws = WebsocketFacade()
        ws.transmit_contest_results(contest)

    transaction.on_commit(send_update)


@receiver(pre_save, sender=Task)
def remember_task_weight(sender, instance: Task, **kwargs):
    if instance.pk:
        instance._weight_before_save = Task.objects.filter(pk=instance.pk).values_list("weight", flat=True).first()


@receiver(post_save, sender=Task)
@receiver(post_delete, sender=Task)
def push_task_change(sender, instance: Task, **kwargs):
    from websocket_channels import WebsocketFacade

    ws = WebsocketFacade()
    ws.transmit_tasks(instance.contest)
    if (
        kwargs.get("created") is not False
        or getattr(instance, "_weight_before_save", instance.weight) == instance.weight
    ):
        return
    # A new weight has had the contest sums recomputed without a broadcast of their own
    # (update_score_on_task_configuration_change): send the whole results, as push_test_change does for a test.
    contest = instance.contest

    def send_update():
        WebsocketFacade().transmit_contest_results(contest)

    transaction.on_commit(send_update)


@receiver(post_save, sender=Task)
def update_task_index(sender, instance: Task, created, **kwargs):
    if created:
        if instance.contest.task_set.all().count() > 0:
            highest_index = max([item.index for item in instance.contest.task_set.all()])
            instance.index = highest_index + 1
            instance.save()


@receiver(post_save, sender=TaskTest)
def update_task_test_index(sender, instance: TaskTest, created, **kwargs):
    if created:
        if instance.task.tasktest_set.all().count() > 0:
            highest_index = max([item.index for item in instance.task.tasktest_set.all()])
            instance.index = highest_index + 1
            instance._skip_results_broadcast = True
            try:
                instance.save()
            finally:
                del instance._skip_results_broadcast


@receiver(post_save, sender=TaskTest)
@receiver(post_delete, sender=TaskTest)
def push_test_change(sender, instance: TaskTest, **kwargs):
    from websocket_channels import WebsocketFacade

    if getattr(instance, "_skip_results_broadcast", False):
        return

    # See post_task_summary_change above - resolve eagerly, not inside send_update. When the contest is deleted its
    # navigation tasks' own pre_delete (clear_navigation_task_results_service_test) deletes the results task first, so
    # that this test's task can be gone when its post_delete arrives: nothing to announce for a task that is not there.
    try:
        contest = instance.task.contest
    except ObjectDoesNotExist:
        return

    def send_update():
        ws = WebsocketFacade()
        ws.transmit_contest_results(contest)

    transaction.on_commit(send_update)


#
#
# @receiver(post_save, sender=ContestTeam)
# def populate_team_results(sender, instance: ContestTeam, **kwargs):
#     for task in Task.objects.filter(contest=instance.contest):
#         TaskSummary.objects.create(team=instance.team, task=task, points=0)
#     for task_test in TaskTest.objects.filter(
#             task__contest=instance.contest):
#         TeamTestScore.objects.create(team=instance.team, task=task_test)
#     ContestSummary.objects.create(team=instance.team, contest=instance.contest, points=0)


@receiver(post_save, sender=Contestant)
def create_contestant_track_if_not_exists(sender, instance: Contestant, **kwargs):
    from display.services.task_scoring import initial_track_score

    ContestantTrack.objects.get_or_create(
        contestant=instance, defaults={"score": initial_track_score(instance.navigation_task)}
    )
    from websocket_channels import WebsocketFacade

    ws = WebsocketFacade()
    ws.transmit_contestant(instance)


@receiver(pre_save, sender=Contestant)
def validate_contestant(sender, instance: Contestant, **kwargs):
    instance.clean()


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


def _same_moment(a, b) -> bool:
    if isinstance(a, datetime.datetime) and isinstance(b, datetime.datetime):
        return a.replace(microsecond=0) == b.replace(microsecond=0)
    return a == b


def _flight_order_fields_changed(previous: Contestant, current: Contestant, gate_times_submitted: bool = False) -> bool:
    """
    What a flight order shows has changed, so one made before is out of date. Once the calculator has started the finished-by
    time is moved by the calculator itself when the flight ends: that does not make the flight order out of date.
    """
    track = getattr(previous, "contestanttrack", None)
    started = track is not None and track.calculator_started
    # The times a caller has put on the flight (a starting point override, a gate time) are on the flight order too; times the
    # calculator itself works out (an adaptive start) are not a change a caller made
    if gate_times_submitted and (previous.predefined_gate_times or None) != (current.predefined_gate_times or None):
        return True
    return any(
        not _same_moment(getattr(previous, name), getattr(current, name))
        for name in FIELDS_ON_THE_FLIGHT_ORDER
        if not (started and name == "finished_by_time")
    )


@receiver(pre_save, sender=Contestant)
def delete_flight_order_and_gate_times_if_changed(sender, instance: Contestant, **kwargs):
    """
    A flight order shows the take-off time, the times of the gates and the wind and speed they were planned with, so one made
    for other values must not stay downloadable (the pilot's e-mailed link serves it). The stored fields are compared, not the
    times read from the compiled configuration: that is still the old one while the flight is being saved.
    """
    gate_times_submitted = instance.__dict__.pop("_gate_times_submitted", False)
    if not instance.pk:
        return
    previous = Contestant.objects.filter(pk=instance.pk).first()
    if previous is None:
        return
    if not _flight_order_fields_changed(previous, instance, gate_times_submitted):
        return
    logger.debug(f"Key parameters changed for contestant {instance}, deleting previous flight orders and resetting gate times")
    previous.emailmaplink_set.all().delete()
    # Gate times planned for the old take-off follow the flight when only the take-off time moved; any other change
    # (speed, wind, starting point) makes them wrong, and they are worked out again.
    # Times the caller has put on the flight in this save (the contestant form and the API submit gate_times, which sets
    # predefined_gate_times before the save) are what was asked for and are kept. Only times that are the ones stored, that
    # nobody submitted, follow the take-off or are worked out again.
    stored = previous.predefined_gate_times
    # The gate_times setter says so (also when the times equal the stored ones); a value put on the field directly is
    # recognised by differing from the stored one.
    submitted = gate_times_submitted or instance.predefined_gate_times != stored
    shifted = None
    plan_fields = ("air_speed", "wind_speed", "wind_direction", "minutes_to_starting_point", "adaptive_start")
    # An adaptive-start flight that has not crossed the starting line has placeholder times anchored at midnight, whatever its
    # take-off time is: they do not follow it
    placeholder_times = previous.adaptive_start and previous._actual_starting_line_crossing_time() is None
    if stored and all(getattr(previous, name) == getattr(instance, name) for name in plan_fields):
        if placeholder_times:
            # Kept as they are, neither moved along nor thrown away
            shifted = dict(stored)
        else:
            try:
                shift = instance.takeoff_time - previous.takeoff_time
                shifted = {gate: moment + shift for gate, moment in stored.items()}
            except (TypeError, AttributeError):
                shifted = None
    if not submitted:
        instance.predefined_gate_times = shifted


@receiver(pre_save, sender=ContestantTaskConfiguration)
def delete_flight_orders_of_changed_declaration(sender, instance: ContestantTaskConfiguration, **kwargs):
    """
    A flight order shows the declared route, so one made for an earlier declaration must not stay downloadable as if it were
    current: it goes when the declaration changes (whoever changes it and whether or not the new one is complete). Where a new
    one is due, the code that saved the declaration queues it (send_flight_order_after_declaration).
    """
    if not instance.pk:
        return
    previous = ContestantTaskConfiguration.objects.filter(pk=instance.pk).values_list("declaration_payload", flat=True).first()
    if previous is not None and previous != instance.declaration_payload:
        EmailMapLink.objects.filter(contestant_id=instance.contestant_id).delete()


@receiver(pre_delete, sender=Contestant)
def stop_any_calculators(sender, instance: Contestant, **kwargs):
    from websocket_channels import WebsocketFacade

    ws = WebsocketFacade()
    ws.transmit_delete_contestant(instance)
    # Without expiry: if the delete rolls back the contestant stays, and so must a terminate or reset already in effect.
    instance.request_calculator_termination()
    ScoreLogEntry.objects.filter(contestant=instance).delete()


@receiver(post_delete, sender=Contestant)
def expire_termination_request_of_deleted_contestant(sender, instance: Contestant, **kwargs):
    # Only once the delete has committed, so the key does not outlive the contestant.
    contestant_pk = instance.pk
    transaction.on_commit(lambda: shorten_termination_request(contestant_pk))


@receiver(pre_delete, sender=Contestant)
def clear_team_test_score_on_contestant_delete(sender, instance: Contestant, **kwargs):
    """
    TeamTestScore/TaskSummary/ContestSummary are keyed on team, not Contestant, so deleting a
    contestant used to leave the team's score for this navigation task's auto-generated TaskTest
    (and therefore its penalties) permanently stuck on the leaderboard - same class of staleness
    as ContestantTrack.reset() already guards against for restarts, and
    clear_navigation_task_results_service_test already guards against for deleting the whole
    navigation task. This is the missing third case: deleting one contestant while the task
    itself (and other contestants' scores on it) stay untouched.
    """
    if not hasattr(instance.navigation_task, "tasktest"):
        return
    from display.calculators.calculator_output import _set_team_test_score_from_track
    from display.contestant_scheduling.schedule_contestants import has_flown

    # A team can fly a task more than once, and the team's result row is shared by its flights (each score change of
    # any of them writes it, a reset of one writes its empty score into it). When another flight of the team in this task
    # has flown and stays (Clear contestants keeps flown flights), the row is rebuilt from that flight's score - the
    # latest by take-off if there are several - the way a calculator writes it, instead of being deleted or kept as it is.
    survivors = [
        other
        for other in Contestant.objects.filter(navigation_task=instance.navigation_task, team=instance.team)
        .exclude(pk=instance.pk)
        .select_related("contestanttrack")
        .order_by("takeoff_time", "pk")
        if has_flown(other) and getattr(other, "contestanttrack", None) is not None
    ]
    if survivors:
        _set_team_test_score_from_track(
            survivors[-1].contestanttrack.pk, instance.team, instance.navigation_task.tasktest
        )
        return
    for team_test_score in TeamTestScore.objects.filter(
        task_test=instance.navigation_task.tasktest, team=instance.team
    ):
        # Must be an explicit per-row .delete() (not a bulk .filter().delete()) so the
        # post_delete signal fires and TaskSummary/ContestSummary get recalculated - same
        # requirement noted in clear_navigation_task_results_service_test above.
        team_test_score.delete()


@receiver(pre_save, sender=ContestTeam)
def validate_contest_team(sender, instance: ContestTeam, **kwargs):
    instance.clean()


@receiver(pre_save, sender=Crew)
def validate_crew(sender, instance: Crew, **kwargs):
    instance.validate()


@receiver(pre_save, sender=Club)
def validate_club(sender, instance: Club, **kwargs):
    instance.validate()


@receiver(pre_save, sender=Aeroplane)
def validate_aeroplane(sender, instance: Aeroplane, **kwargs):
    instance.validate()


@receiver(pre_save, sender=Route)
def validate_route(sender, instance: Route, **kwargs):
    instance.clean()


@receiver(post_delete, sender=NavigationTask)
def remove_route_from_deleted_navigation_task(sender, instance: NavigationTask, **kwargs):
    instance.route.delete()
    if instance.scorecard:
        instance.scorecard.delete()


@receiver(pre_save, sender=NavigationTask)
def prevent_change_scorecard(sender, instance: NavigationTask, **kwargs):
    if instance.id is None:  # new object will be created
        pass  # write your code here
    else:
        previous = NavigationTask.objects.get(id=instance.id)

        if previous.original_scorecard != instance.original_scorecard:  # field will be updated
            raise ValidationError(
                f"Cannot change scorecard to {instance.original_scorecard.name}. You must create a new task."
            )


@receiver(pre_save, sender=Scorecard)
def update_contestant_initial_score(sender, instance: Scorecard, **kwargs):
    if instance.pk is not None:
        existing_initial_score = Scorecard.objects.get(pk=instance.pk).initial_score
        difference = instance.initial_score - existing_initial_score
        if difference != 0 and hasattr(instance, "navigation_task_override"):
            from display.services.task_scoring import scoring_parameters_for
            from display.utilities.task_types import stored_task_type

            task = instance.navigation_task_override
            if scoring_parameters_for(instance, stored_task_type(task)).is_quality:
                # A quality task starts nobody above zero: its scores are derived by display.services.task_scoring
                return
            for contestant in task.contestant_set.all():
                contestant.contestanttrack.increment_score(difference)


@receiver(post_save, sender=Scorecard)
def rescore_quality_task_when_its_scorecard_changes(sender, instance: Scorecard, created, **kwargs):
    """The scoring model, qmax policy and task value of a quality task decide every contestant's task score."""
    if created or not hasattr(instance, "navigation_task_override"):
        return
    from display.services.task_scoring import recompute_task_scores

    task = instance.navigation_task_override
    # The task still holds its previous scorecard object when it is not the one just saved
    task.scorecard = instance
    # The theoretical maximum and the starting quality come from the scorecard as well
    transaction.on_commit(lambda: recompute_task_scores(task, rebaseline=True))


@receiver(post_delete, sender=Contestant)
def rescore_quality_task_when_a_contestant_is_deleted(sender, instance: Contestant, **kwargs):
    """The best Q of the task may have been the deleted contestant's: renormalise the others."""
    from display.services.task_scoring import contestant_deleted

    task_id = instance.navigation_task_id
    # After the commit, so that a task deleted together with its contestants is gone by then
    transaction.on_commit(lambda: contestant_deleted(task_id))


@receiver(post_save, sender=NavigationTask)
def initialise_navigation_task_dependencies(sender, instance: NavigationTask, created, **kwargs):
    if created:
        instance.assign_scorecard_from_original(force=False)
        instance.create_results_service_test()
        map_source = country_code_to_map_source(instance.contest.country)
        FlightOrderConfiguration.objects.get_or_create(navigation_task=instance, defaults={"map_source": map_source})


@receiver(pre_delete, sender=NavigationTask)
def clear_navigation_task_results_service_test(sender, instance: NavigationTask, **kwargs):
    if hasattr(instance, "tasktest") and instance.tasktest:
        task = instance.tasktest.task
        for team_test_score in instance.tasktest.teamtestscore_set.all():
            # Must be explicitly called for the signal to recalculate summary to be called.
            team_test_score.delete()
        instance.tasktest.delete()
        task.refresh_from_db()
        if task.tasktest_set.all().count() == 0:
            for task_summary in task.tasksummary_set.all():
                # Must be explicitly called for the signal to recalculate summary to be called.
                task_summary.delete()
            task.delete()


@receiver(post_save, sender=Contestant)
def create_tracker_in_traccar(sender, instance: Contestant, **kwargs):
    if (
        instance.tracking_service == TrackingService.TRACCAR
        and instance.tracker_device_id
        and len(instance.tracker_device_id) > 0
        and instance.tracking_device == TRACKING_DEVICE
        and not instance.is_test_flight  # nobody sends positions for a generated flight
    ):
        # Warns and carries on if Traccar is down; display.tasks.register_pending_person_devices retries it.
        ensure_tracker_device(instance.tracker_device_id, get_traccar_instance)


@receiver(post_save, sender=Contestant)
def ensure_crew_devices_for_contestant(sender, instance: Contestant, **kwargs):
    """A flight is being given to (or moved for) the team: if the devices of its crew could not be registered when
    the people were created, try again now, so that the app can track the flight."""
    if instance.is_test_flight:
        return
    if not Person.objects.filter(traccar_devices_registered=False).exists():
        return  # the usual case: one indexed query
    crew = instance.team.crew
    ensure_pending_person_devices([crew.member1, crew.member2], get_traccar_instance)


def generate_random_string(length) -> str:
    return "".join(choice(ascii_uppercase + ascii_lowercase + digits) for i in range(length))


@receiver(pre_save, sender=Person)
def register_personal_tracker(sender, instance: Person, **kwargs):
    instance.validate()
    if instance.pk is None:
        app_random_string = "SHOULD_NOT_BE_HERE"
        simulator_random_string = "SHOULD_NOT_BE_HERE"
        existing = True
        while existing:
            app_random_string = generate_random_string(28)
            simulator_random_string = generate_random_string(28)
            logger.debug(f"Generated random string {app_random_string} for person {instance}")
            existing = Person.objects.filter(
                Q(app_tracking_id=app_random_string) | Q(simulator_tracking_id=simulator_random_string)
            ).exists()
        instance.app_tracking_id = app_random_string
        instance.simulator_tracking_id = simulator_random_string
        logger.debug(f"Assigned random string {instance.app_tracking_id} to person {instance}")
        if not instance.is_test_flight_person:  # nobody sends positions for a test pilot: no devices
            try:
                register_person_devices(instance, get_traccar_instance)
            except Exception:
                # Traccar being down or refusing us must not stop the person (and the team they are being added to)
                # from being created. The mark makes ensure_person_devices register the devices later.
                instance.traccar_devices_registered = False
                logger.warning(
                    f"Could not register the Traccar devices of new person {instance}; they stay pending",
                    exc_info=True,
                )
    else:
        original = Person.objects.get(pk=instance.pk)
        # Update traccar device names
        if str(original) != str(instance) and not instance.is_test_flight_person:
            try:
                traccar = get_traccar_instance()
                renamed = [
                    traccar.update_device_name(str(instance), instance.app_tracking_id),
                    traccar.update_device_name(str(instance) + " simulator", instance.simulator_tracking_id),
                ]
                if not all(renamed):
                    # No such device (it was never registered) or Traccar refused: ensure_person_devices fixes both.
                    instance.traccar_devices_registered = False
                    logger.warning(f"Could not rename the Traccar devices of {instance}; they stay pending")
            except Exception:
                # The rename must not fail because Traccar is down. Marking the person makes ensure_person_devices
                # run again, which writes the person's current name (for an anonymised person: the anonymised name)
                # to the devices, and only then sets the mark.
                instance.traccar_devices_registered = False
                logger.warning(f"Could not rename the Traccar devices of {instance}; they stay pending", exc_info=True)
    # Send welcome email if the person is validated, but previously was not
    previous_person = Person.objects.filter(pk=instance.pk).first()
    if instance.validated and ((previous_person and not previous_person.validated) or not previous_person):
        user = MyUser.objects.filter(email=instance.email).first()
        if user:
            user.send_welcome_email(instance)


@receiver(pre_delete, sender=Person)
def delete_personal_tracker(sender, instance: Person, **kwargs):
    if instance.is_test_flight_person:
        return  # it never had devices (the service removes those of older test pilots, best effort)
    if instance.app_tracking_id is not None:
        traccar = get_traccar_instance()
        original_device = traccar.get_device(instance.app_tracking_id)
        if original_device is not None:
            traccar.delete_device(original_device["id"])
    if instance.simulator_tracking_id is not None:
        traccar = get_traccar_instance()
        original_device = traccar.get_device(instance.simulator_tracking_id)
        if original_device is not None:
            traccar.delete_device(original_device["id"])


# Source - https://stackoverflow.com/a
# Posted by Dong
# Retrieved 2026-01-21, License - CC BY-SA 4.0

import secrets


def make_random_password(length=10, allowed_chars="abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"):
    return "".join(secrets.choice(allowed_chars) for i in range(length))


@receiver(post_save, sender=MyUser)
def create_random_password_for_user(sender, instance: MyUser, created: bool, **kwargs):
    if created:
        person = Person.objects.filter(email=instance.email).first()
        if person and person.validated:
            # This is a new user object for an already existing valid person. Send the welcome email.
            instance.send_welcome_email(person)

    # Do NOT set random passwords for users who are migrated to Firebase.
    # Firebase-migrated users have unusable passwords by design.
    # Also prevent infinite recursion if we do decide to save.
    if not instance.has_usable_password() and not getattr(instance, "_is_firebase_migrated", False):
        # Only set a random password if it's a truly new/empty local user
        # that hasn't been explicitly marked as Firebase-migrated.
        # But wait, if they have an unusable password, we should probably
        # only set a random one if they were just created and aren't migrated.
        if created:
            instance.set_password(make_random_password(length=20))
            instance.save(update_fields=["password"])


@receiver(signal=m2m_changed, sender=User.groups.through)
def adjust_group_notifications(instance, action, reverse, model, pk_set, using, *args, **kwargs):
    if model == Group and not reverse:
        logger.info("User %s deleted their relation to groups «%s»", instance.username, pk_set)
        if action == "post_remove":
            pass
        elif action == "post_add":
            logger.info(
                "User %s created a relation to groups «%s»", instance.username, ", ".join([str(i) for i in pk_set])
            )
            group = Group.objects.filter(pk__in=pk_set, name="ContestCreator").first()
            if group:
                person = Person.objects.filter(email=instance.email).first()
                if person:
                    instance.send_contest_creator_email(person)
    else:
        logger.info("Group %s is modifying its relation to users «%s»", instance, pk_set)


@receiver(post_save, sender=Scorecard)
def sync_scorecard_sorting_direction(sender, instance: Scorecard, **kwargs):
    if hasattr(instance, "navigation_task_override"):
        nt = instance.navigation_task_override
        if hasattr(nt, "tasktest"):
            from display.services.task_scoring import scoring_parameters_for
            from display.utilities.task_types import stored_task_type

            # A quality task always sorts descending (see NavigationTask.score_sorting_direction)
            quality = scoring_parameters_for(instance, stored_task_type(nt)).is_quality
            direction = "desc" if quality else instance.score_sorting_direction
            nt.tasktest.sorting = direction
            nt.tasktest.save(update_fields=["sorting"])
            nt.tasktest.task.summary_score_sorting_direction = direction
            nt.tasktest.task.save(update_fields=["summary_score_sorting_direction"])


@receiver(post_save, sender=Scorecard)
def bump_gate_scorecard_cache_version(sender, instance: Scorecard, **kwargs):
    # Scorecard.get_gate_scorecard() memoizes GateScoreValue per-process, keyed by this
    # version token - rewriting it here makes every daphne/celery/live-calculator
    # process notice a mid-event scoring-rule edit on its next lookup instead of
    # silently scoring against a copy cached before the edit until it restarts.
    #
    # Phase 2 of the scorecard-system review roadmap moved per-gate scoring config out of
    # the GateScore table and into Scorecard.config["gates"][...] - this fires on every
    # Scorecard save, including ones only touching gate config through `config` (Phase 2e
    # made every writer, seed data included, write config directly instead of going through
    # a GateScore row + mirror signal, so this is now the only trigger).
    #
    # Published via on_commit rather than synchronously here (#742): post_save fires before
    # the enclosing transaction commits, so a synchronous write let another connection see the
    # new token - and cache a fresh GateScoreValue under it - before it could see the committed
    # Scorecard.config the token is supposed to describe. That GateScoreValue then stayed
    # wrongly cached until the token changed again. transaction.on_commit defers the write
    # until Scorecard.config is actually visible to other connections (and no-ops if the
    # transaction rolls back); outside a transaction it still runs immediately.
    pk = instance.pk
    transaction.on_commit(lambda: cache.set(f"gate_scorecard_version_{pk}", uuid.uuid4().hex, timeout=None))


@receiver(post_save, sender=EditableRoute)
def calculate_editable_route_statistics(sender, instance: EditableRoute, **kwargs):
    EditableRoute.objects.filter(pk=instance.pk).update(
        number_of_waypoints=instance.calculate_number_of_waypoints(), route_length=instance.calculate_route_length()
    )

