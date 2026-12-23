import datetime

import dateutil
from django.db import transaction
from django.http import Http404

from display.models import Contest, ContestantTaskConfiguration, ContestTeam, Contestant
from display.services.contestant_task_compiler import ContestantTaskCompiler


TIME_FIELDS = ("takeoff_time", "tracker_start_time", "finished_by_time")
TEAM_DEFAULT_FIELDS = (
    "tracking_service",
    "tracking_device",
    "tracker_device_id",
    "air_speed",
)


def _normalize_datetime_fields(validated_data: dict) -> dict:
    normalized = dict(validated_data)
    for field_name in TIME_FIELDS:
        value = normalized.get(field_name)
        if isinstance(value, datetime.datetime) and value.tzinfo is not None:
            normalized[field_name] = value.astimezone(datetime.timezone.utc)
    return normalized


def _parse_gate_times(gate_times: dict | None) -> dict:
    gate_times = gate_times or {}
    return {key: dateutil.parser.parse(value) for key, value in gate_times.items()}


def _apply_contest_team_defaults(contest_team, validated_data: dict) -> dict:
    if contest_team is None:
        return validated_data
    normalized = dict(validated_data)
    for field_name in TEAM_DEFAULT_FIELDS:
        if field_name not in normalized or normalized[field_name] in (None, ""):
            normalized[field_name] = getattr(contest_team, field_name)
    return normalized


def _sync_contest_team(contestant: Contestant) -> None:
    ContestTeam.objects.update_or_create(
        defaults={
            "tracker_device_id": contestant.tracker_device_id,
            "tracking_service": contestant.tracking_service,
            "tracking_device": contestant.tracking_device,
            "air_speed": contestant.air_speed,
        },
        contest=contestant.navigation_task.contest,
        team=contestant.team,
    )


def _compile_contestant_configuration(contestant: Contestant, declaration_input, keep_stored: bool = False) -> None:
    compiler = ContestantTaskCompiler(contestant)
    stored = (
        ContestantTaskConfiguration.objects.filter(contestant=contestant).first()
        if keep_stored and declaration_input is None
        else None
    )
    if stored is not None:
        # A save that does not mention the declaration (the contestant form) leaves it as it is. Read from the database: the
        # relation cached on [contestant] may be older (see below).
        declaration_payload = stored.declaration_payload or {}
    else:
        declaration_payload = compiler.build_declaration_payload_from_input(declaration_input)
    if declaration_payload or contestant.navigation_task.task_subtype:
        config = compiler.compile(declaration_payload=declaration_payload, force=True)
        # Contestant.save() (called just above, in both create_contestant_with_related_state
        # and update_contestant_with_related_state) fires the post_save signal synchronously,
        # and create_contestant_track_if_not_exists (display/signals.py) serializes this same
        # `contestant` object for a websocket broadcast, which reads c.gate_times ->
        # hasattr(self, "contestanttaskconfiguration") - caching the *pre-compile* config (or,
        # for a brand new contestant, caching "does not exist") on this instance's reverse
        # one-to-one descriptor. Without overwriting that cache here, every later read of
        # contestant.contestanttaskconfiguration in this same request/response cycle (the
        # declaration_payload/declaration_status/compiled_effective_route_payload serializer
        # fields) sees that stale object - and ContestantNestedTeamSerialiserWithContestantTrack.
        # get_compiled_effective_route_payload's own compile(force=False) call, comparing the
        # DB's fresh config against that stale declaration_payload, then "wins" and overwrites
        # the just-persisted declaration back to the stale value on disk.
        contestant.contestanttaskconfiguration = config
    else:
        # Nothing to compile (a task without a subtype, no declaration), but the post_save signal has read the
        # configuration on its way to the websocket broadcast and cached what was there before this save: forget it, so
        # what is serialised next is read again and is what the next request reads.
        contestant._state.fields_cache.pop("contestanttaskconfiguration", None)


def create_contestant_with_related_state(navigation_task, validated_data: dict, gate_times: dict | None = None, declaration_input=None) -> Contestant:
    team = validated_data["team"]
    contest_team = ContestTeam.objects.filter(contest=navigation_task.contest, team=team).first()
    normalized_data = _apply_contest_team_defaults(contest_team, _normalize_datetime_fields(validated_data))
    normalized_data["navigation_task"] = navigation_task
    parsed_gate_times = _parse_gate_times(gate_times)

    # Ordering is deliberate: create contestant first, then apply gate-time
    # overrides, then normalize/compile declaration payload against the saved
    # contestant/task context, and finally sync ContestTeam defaults.
    with transaction.atomic():
        contestant = Contestant.objects.create(**normalized_data)
        if parsed_gate_times:
            contestant.gate_times = parsed_gate_times
            contestant.save(update_fields=["predefined_gate_times"])
        _compile_contestant_configuration(contestant, declaration_input)
        _sync_contest_team(contestant)
    return contestant


def update_contestant_with_related_state(
    instance: Contestant,
    validated_data: dict,
    gate_times: dict | None = None,
    declaration_input=None,
    partial: bool = False,
    before_save=None,
) -> Contestant:
    """`before_save(flight, data)`, when given, runs under the contest's lock with the flight as it is stored now (refreshed,
    nothing applied yet) and may change `data` in place or raise to refuse the change (the contestant form's recalculated
    finish, ContestantViewSet.update)."""
    normalized_data = _normalize_datetime_fields(validated_data)
    if not partial:
        team = normalized_data["team"]
        contest_team = ContestTeam.objects.filter(contest=instance.navigation_task.contest, team=team).first()
        normalized_data = _apply_contest_team_defaults(contest_team, normalized_data)
    parsed_gate_times = _parse_gate_times(gate_times)

    # Ordering is deliberate here too: apply base contestant fields to the
    # in-memory instance, apply gate-time overrides, then persist everything
    # in one save() - this must go through save() (not a queryset .update(),
    # which bypasses pre_save/clean() entirely) so Contestant.clean()'s
    # "no timing changes after calculator start" guard actually compares
    # against the real pre-request DB row instead of a row this call already
    # overwrote. Then recompile declaration-derived contestant state, and
    # only afterwards mirror the resolved tracking/speed defaults back onto
    # ContestTeam.
    with transaction.atomic():
        # The contest's lock, the one a scheduling run takes before it reads its planning inputs again and writes, and the flight
        # as it is now: a run that moved it since the request loaded it must not have its times overwritten from the old copy.
        Contest.objects.select_for_update().get(pk=instance.navigation_task.contest_id)
        try:
            instance.refresh_from_db()
        except Contestant.DoesNotExist:
            # Deleted while this waited for the lock (a confirmed scheduling run, for example): a missing flight, not a 500
            raise Http404("The flight no longer exists (it was deleted meanwhile).") from None
        if before_save is not None:
            before_save(instance, normalized_data)
        for field_name, value in normalized_data.items():
            setattr(instance, field_name, value)
        # Serializer/view callers pass gate_times=None when they intend to
        # clear predefined overrides, so updates always rewrite the persisted
        # gate-time payload instead of silently preserving stale values.
        instance.gate_times = parsed_gate_times
        instance.save()
        _compile_contestant_configuration(instance, declaration_input, keep_stored=True)
        _sync_contest_team(instance)
    return instance
