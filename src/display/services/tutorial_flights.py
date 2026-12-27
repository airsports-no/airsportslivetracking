"""Fictional pilots with generated, scored flights for any navigation task (the `tutorial_flights` command).

`tutorial_seed` makes the demonstration contest with its own route. This adds pilots to a task that already exists, such as
the one a tutorial video has just made through the website, so that the live map has aircraft to show. It shares the
making of the pilots, the recipe of the errors and the scoring with `tutorial_seed` (create_pilot_contestants,
role_deviations, fly_and_score); what it does itself is to find the task, to take the gates from the route of that task
(whatever the task type) and to recognise its own pilots.

How it recognises what it made (nothing is added to any model): a person is its own when the e-mail address is
`tutorial-pilot-<owner id>-<task id>-NN@demo.invalid` and the aeroplane registration is `LN-TP<owner id>-<task id>-<n>`. The
address names the task, so every task has pilots of its own, and the pilots of `tutorial_seed` (demo-pilot-..., which its
`--reset` removes) are a different family that this never touches and that never touches these. Running the command again for
a task replaces the pilots it made for that task and nothing else: the contestants that were already in the task are left as
they are (the new ones are numbered after the highest number there). Pilots left behind by tasks that were deleted since
(deleting a task does not delete the persons) are removed on the way, since nothing else refers to them.

What is flown depends on the task type, as for the `synthetic_flight` command: a gate-timed flight, with the declaration the
task type needs made for the pilot where it needs one (2.A1, 2.A2, 2.A3, 2.A6, 2.B2). The recipes are the errors of
tutorial_seed's: `clean` (no errors for the first pilot, then a second or two), `typical` (timing errors of 3 to 9 seconds at three
or four gates), `mixed` (the default: from four flights a missed gate, from eight a wide turn, one in five clean, the
rest typical).

An existing contestant can fly instead (`contestant_id`, the command's --contestant): the pilot the video added through the website,
whose team, start time and flight order the viewer has seen. Nothing is made and no other pilot of this command is touched: the
contestant's own track and score are replaced by a generated, scored flight at the contestant's own times, with the recipe's errors
of one pilot. The times are never changed, so what the page shows (the start time typed in the form, the flight order) stays true; the
flight must be over already (the contestant's tracking window ended, as for the pilots this command makes): when it is not, the
command stops before it changes anything and says which start time to give instead.

The errors are those of the task type's family, the ones `test_flights.available_errors` offers an organiser for it (and
translated by the same code, `_translate_errors`), so that every family gets flights that go wrong in a way its scoring
notices: gate-timed (as above, on the gates the route has), contract and hunts (late or early at the gates with a time, a missed
gate, a declared point not flown), circle (a radius that varies, a circle flown beside the centre), duration (a short airborne
time, a landing outside the area), poker run (gates left out, whose cards are not collected). `clean` is the perfect flight in
all of them, `typical` a mild error or two, a "missed gate" a clear one, a "wide turn" the pilot's worst of the family. The
landing task has no errors to choose, so its flights are all perfect. When the errors chosen cannot be flown on a route
(the generator says so), the pilot gets the mild ones, then none, and the flight says so in its list of errors.
"""

import datetime
import random
import re
import time
from dataclasses import dataclass, field
from typing import Optional
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from display.models import Contest, MyUser, NavigationTask, Person, Team
from display.services import tutorial_seed as seed_module
from display.services.synthetic_flight import Deviation, LateralOffset, ProcedureTurn, TimeOffset
from display.services.synthetic_flight_choices import (
    DEFAULT_CIRCLE_RADIUS_M,
    SyntheticFlightError,
    _default_airborne_minutes,
    synthetic_flight_for,
)
from display.services.test_flights import (
    CIRCLE_FAMILY,
    CONTRACT,
    DURATION_FAMILY,
    GATE_TIMED,
    HUNT,
    POKER_FAMILY,
    _remove_results_of_team,
    _translate_errors,
    error_family,
    gate_names,
)
from display.services.tutorial_seed import (
    DEFAULT_SEED,
    EMAIL_DOMAIN,
    FINISHED_BY_MINUTES_AFTER_TAKE_OFF,
    MARGIN_BEFORE_NOW,
    MAXIMUM_FLIGHTS,
    ROLE_CLEAN,
    ROLE_MISSED_GATE,
    ROLE_TYPICAL,
    ROLE_WIDE_TURN,
    Plan,
    SeededFlight,
    SeedError,
    busy_window,
    create_pilot_contestants,
    fly_and_score,
    make_plans,
    remove_person,
    replay_path_at,
    role_deviations,
    seeding_environment,
)
from display.templatetags.frontend_urls import fe_url

DEFAULT_FLIGHTS = 3
# An existing contestant's flight must have been over this long (the tracking window of the pilots this command makes ends 75 minutes
# after take-off, and they are placed 15 minutes before now)
EXISTING_MARGIN_BEFORE_NOW = datetime.timedelta(minutes=1)
# The first take-off is this long after the start of the task (the trackers start ten minutes before it)
FIRST_TAKE_OFF_MINUTES_AFTER_TASK_START = 15
RECIPE_CLEAN = "clean"
RECIPE_TYPICAL = "typical"
RECIPE_MIXED = "mixed"
# The first pilot flies perfectly and every other pilot flies wide of one gate (a lateral offset, by default 700 m, on a gate of the
# route chosen by the seed or by `wide_gate`): for a corridor, a flight that leaves it where the corridor is narrow
RECIPE_WIDE = "wide"
# The first pilot flies perfectly and every other pilot flies a path of their own: a list of lateral offsets at gates of the route
# (`paths`, "WP 2:700,WP 3:700;WP 4:-800": one path for each pilot after the first, the paths in turn when there are more pilots), and
# no other error. For a flight that passes beside a zone, through it, or round it (a zone drawn on a leg or at the inside of a turn).
RECIPE_PATHS = "paths"
RECIPES = (RECIPE_CLEAN, RECIPE_TYPICAL, RECIPE_MIXED, RECIPE_WIDE, RECIPE_PATHS)
DEFAULT_WIDE_METRES = 700.0


def parse_paths(text: Optional[str]) -> list[list[tuple[str, float]]]:
    """The paths of --paths: pilots separated by ';', the offsets of one pilot by ',', each offset "<gate>:<metres>" (metres to the
    right of the gate centre, negative: to the left). Raises FlightsError for what it cannot read."""
    paths = []
    for pilot in (text or "").split(";"):
        offsets = []
        for item in pilot.split(","):
            if not item.strip():
                continue
            gate, separator, metres = item.rpartition(":")
            try:
                value = float(metres)
            except ValueError:
                value = None
            if not separator or not gate.strip() or value is None or value != value or abs(value) == float("inf"):
                raise FlightsError(f"--paths: {item.strip()!r} is not <gate>:<metres> (for example 'WP 3:-700').")
            offsets.append((gate.strip(), value))
        if offsets:
            paths.append(offsets)
    return paths


def parse_places(text: Optional[str]) -> frozenset[int]:
    """The pilots of --skip-procedure-turns: places among the pilots made (1 = the first), separated by ','. Raises FlightsError
    for what it cannot read."""
    places = set()
    for item in (text or "").split(","):
        if not item.strip():
            continue
        if not item.strip().isdigit() or int(item) < 1:
            raise FlightsError(
                f"--skip-procedure-turns: {item.strip()!r} is not a pilot's place (1 is the first pilot)."
            )
        places.add(int(item))
    return frozenset(places)


def recipe_role(recipe: str, index: int) -> str:
    """The role the pilot number [index] (from 0) flies under a recipe other than the mixed one."""
    if recipe == RECIPE_CLEAN:
        return ROLE_CLEAN
    if recipe in (RECIPE_WIDE, RECIPE_PATHS):
        return ROLE_CLEAN if index == 0 else ROLE_WIDE_TURN
    return ROLE_TYPICAL

PILOT_EMAIL = "tutorial-pilot-{owner}-{task}-{number:02d}@" + EMAIL_DOMAIN
PILOT_REGISTRATION = "LN-TP{owner}-{task}-{number}"
OWN_PILOT = re.compile(
    r"^tutorial-pilot-(?P<owner>\d+)-(?P<task>\d+)-\d{2}@" + re.escape(EMAIL_DOMAIN) + "$", re.IGNORECASE
)


class FlightsError(SeedError):
    """The flights cannot be made; the message is for the person who ran the command."""


@dataclass
class FlightsResult:
    owner: str
    task: NavigationTask
    recipe: str
    removed: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    flights: list[SeededFlight] = field(default_factory=list)
    flight_day: Optional[datetime.date] = None
    seconds: float = 0.0
    scoring_seconds: float = 0.0
    busy: Optional[dict] = None

    @property
    def live_map_path(self) -> str:
        return fe_url("COMPETITION_MAP_DETAIL", contestId=self.task.contest_id, navigationTaskId=self.task.pk)

    @property
    def replay_path(self) -> str:
        return f"{self.live_map_path}?mode=playback&autoplay=true"

    @property
    def replay_path_busy(self) -> Optional[str]:
        """The replay address that starts where most of the field is airborne (busy_window), None when there is no such time."""
        return replay_path_at(self.replay_path, self.busy)

    def as_dict(self) -> dict:
        """What a script needs: ids and names of the contest and the task, the live map and replay paths, and the contestants
        with ids, names and scores (and where the flight order of each is downloaded, once it has been generated)."""
        return {
            "owner": self.owner,
            "recipe": self.recipe,
            "contest": {"id": self.task.contest_id, "name": self.task.contest.name},
            "task": {"id": self.task.pk, "name": self.task.name},
            "live_map_path": self.live_map_path,
            "replay_path": self.replay_path,
            "busy_window": self.busy,
            "replay_path_busy": self.replay_path_busy,
            "flight_day": self.flight_day.isoformat() if self.flight_day else None,
            "contestants": [
                {
                    "id": flight.contestant_id,
                    "number": flight.number,
                    "name": flight.name,
                    "registration": flight.registration,
                    "air_speed_kt": flight.air_speed,
                    "score": flight.score,
                    "role": flight.role,
                    "deviations": flight.deviations,
                    "flight_order_path": f"/display/navigationtask/{self.task.pk}/downloadflightorders/?contestant_pks={flight.contestant_id}",
                }
                for flight in self.flights
            ],
        }


def find_task(owner: MyUser, task_name: str, contest_name: Optional[str] = None) -> NavigationTask:
    """The task called [task_name] of a contest [owner] manages (and of the contest called [contest_name], when given)."""
    candidates = NavigationTask.objects.filter(name=task_name).select_related("contest")
    if contest_name:
        candidates = candidates.filter(contest__name=contest_name)
    tasks = [task for task in candidates if owner.has_perm("display.change_contest", task.contest)]
    where = f" in the contest {contest_name!r}" if contest_name else ""
    if not tasks:
        raise FlightsError(f"There is no navigation task {task_name!r}{where} in a contest that {owner.email} manages.")
    if len(tasks) > 1:
        listing = ", ".join(f"{task.contest.name!r} (task {task.pk})" for task in tasks)
        raise FlightsError(f"There are several tasks called {task_name!r}{where}: {listing}. Give --contest.")
    return tasks[0]


def _own_pilots(owner: MyUser, task: Optional[NavigationTask] = None) -> list[Person]:
    """The persons this command made for [owner] (for [task]: the pilots of that task)."""
    wanted = f"tutorial-pilot-{owner.pk}-{task.pk if task else ''}"
    persons = Person.objects.filter(Q(email__istartswith=wanted) & Q(email__iendswith="@" + EMAIL_DOMAIN))
    return [person for person in persons if OWN_PILOT.match(person.email)]


def _remove_pilot(person: Person) -> bool:
    """The pilot with the results of their team (the results are keyed on the team and protect it, as test_flights knows) and
    all that belongs to them. False when something that is not the pilot's own still refers to them."""
    teams = Team.objects.filter(Q(crew__member1=person) | Q(crew__member2=person))
    for team in teams:
        for contest in Contest.objects.filter(Q(contestteam__team=team) | Q(contestsummary__team=team)).distinct():
            _remove_results_of_team(contest, team)
    return remove_person(person)


def _remove_orphans(owner: MyUser) -> int:
    """Pilots whose task has been deleted since (deleting a task leaves the persons): nothing refers to them any more."""
    removed = 0
    for person in _own_pilots(owner):
        task_id = int(OWN_PILOT.match(person.email).group("task"))
        if not NavigationTask.objects.filter(pk=task_id).exists():
            removed += _remove_pilot(person)
    return removed


def remove_flights(owner: MyUser, task: NavigationTask) -> int:
    """The pilots this command made for [task], with their teams and contestants and flights. Returns how many were removed."""
    return sum(1 for person in _own_pilots(owner, task) if _remove_pilot(person))


def first_take_off(task: NavigationTask, plans: list[Plan], now: Optional[datetime.datetime] = None):
    """The first take-off: [FIRST_TAKE_OFF_MINUTES_AFTER_TASK_START] after the start of the task, and on the latest day (the
    task's own, or a day earlier, and so on) on which the last flight is over by now with a margin, since a flight ahead of
    the clock cannot be scored. Returns the time and how many days it was moved."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    start = task.start_time.astimezone(ZoneInfo(seed_module.TIME_ZONE)) + datetime.timedelta(
        minutes=FIRST_TAKE_OFF_MINUTES_AFTER_TASK_START
    )
    start = start.replace(second=0, microsecond=0)
    last = datetime.timedelta(
        seconds=max(plan.seconds_after_first for plan in plans), minutes=FINISHED_BY_MINUTES_AFTER_TAKE_OFF
    )
    days = 0
    while start - datetime.timedelta(days=days) + last + MARGIN_BEFORE_NOW > now:
        days += 1
    return start - datetime.timedelta(days=days), days


def _gate_names(contestant) -> list[str]:
    """The gates of the route that have a time, in route order: the named waypoints the organiser placed (what
    test_flights.gate_names says an error can be put on), not the untimed points a curved leg is expanded into ("Curve 7.1")
    and not the gates the route has no time for. [] when the task type has none."""
    return gate_names(contestant.navigation_task, GATE_TIMED)["timed"]


def _procedure_turn_gates(contestant, names: list[str]) -> list[str]:
    """The gates of [names] where the task's route asks for a procedure turn (a turn of 90 degrees or more at a turning point, in a
    task whose scorecard uses procedure turns: Route.waypoints' is_procedure_turn)."""
    route = getattr(contestant.navigation_task, "route", None)
    marked = {
        waypoint.name
        for waypoint in (route.waypoints if route else [])
        if getattr(waypoint, "is_procedure_turn", False)
    }
    return [name for name in names if name in marked]


def _off(rng: random.Random, low: int, high: int) -> int:
    """A number of seconds between [low] and [high], early or late."""
    return rng.choice((-1, 1)) * rng.randint(low, high)


def _offsets(rng: random.Random, gates: list[str], count: int, low: int, high: int, avoid=()) -> list[dict]:
    """[count] errors of "late or early at a gate" (test_flights' `time_offset`) on different gates of [gates]."""
    candidates = [gate for gate in gates if gate not in avoid]
    chosen = rng.sample(candidates, min(count, len(candidates)))
    return [{"key": "time_offset", "gate": gate, "seconds": _off(rng, low, high)} for gate in chosen]


def family_errors(task, family: str, role: str, rng: random.Random, clean_seen: int, contestant=None) -> list[dict]:
    """The errors of one flight of [role] for a task of a family other than the gate-timed one, as the dicts of
    test_flights.available_errors (a `key` and the values of its parameters), so that what is chosen is what an organiser could
    choose in the dialog, and `_translate_errors` checks and translates it. See the module text for what each family gets.
    [clean_seen]: how many clean flights came before this one (the first of them is perfect)."""
    names = gate_names(task, family)
    perfect = role == ROLE_CLEAN and clean_seen == 0
    if family in (CONTRACT, HUNT):
        # SP is where the flight starts, not a gate to be early at: contract errors go on MP and FP
        timed = names["timed"][1:] if family == CONTRACT else names["timed"]
        points = names["points"]
        if perfect:
            return []
        if role == ROLE_CLEAN:
            return _offsets(rng, timed, 1, 1, 2)
        if role == ROLE_TYPICAL:
            return _offsets(rng, timed, rng.choice((1, 2)), 8, 30)
        if role == ROLE_MISSED_GATE:
            gate = rng.choice(timed)
            return [{"key": "missed_gate", "gate": gate}] + _offsets(rng, timed, 1, 8, 20, avoid=(gate,))
        # The worst: a declared point that is not flown (a catalogue point is only declared by some pilots), else wide of a gate
        if points:
            return [{"key": "skipped_point", "point": rng.choice(points)}] + _offsets(rng, timed, 1, 8, 20)
        gate = rng.choice(timed)
        return [{"key": "wide_of_gate", "gate": gate, "metres": 700}] + _offsets(rng, timed, 1, 8, 20, avoid=(gate,))
    if family == CIRCLE_FAMILY:
        radius = DEFAULT_CIRCLE_RADIUS_M
        if perfect:
            return []
        if role == ROLE_CLEAN:
            return [{"key": "radius_varies", "rmin_m": radius - 12, "rmax_m": radius + 12}]
        if role == ROLE_TYPICAL:
            return [
                {
                    "key": "radius_varies",
                    "rmin_m": radius - rng.randint(30, 90),
                    "rmax_m": radius + rng.randint(30, 90),
                }
            ]
        if role == ROLE_MISSED_GATE:
            return [{"key": "radius_varies", "rmin_m": radius * 0.6, "rmax_m": radius * 1.4}]
        return [{"key": "circle_beside_centre", "metres": 1200}]
    if family == DURATION_FAMILY:
        minutes = _default_airborne_minutes(contestant) if contestant is not None else 10.0
        if perfect:
            return []
        if role == ROLE_CLEAN:
            return [{"key": "short_flight", "minutes": round(minutes * 0.97, 1)}]
        if role == ROLE_TYPICAL:
            return [{"key": "short_flight", "minutes": max(1.0, round(minutes * rng.uniform(0.6, 0.9), 1))}]
        if role == ROLE_MISSED_GATE:
            return [{"key": "landing_outside_area"}]
        return [
            {"key": "short_flight", "minutes": max(1.0, round(minutes * rng.uniform(0.35, 0.5), 1))},
            {"key": "landing_outside_area"},
        ]
    if family == POKER_FAMILY:
        gates = names["gates"]
        if perfect or role == ROLE_CLEAN or len(gates) < 2:
            return []
        count = 2 if role in (ROLE_MISSED_GATE, ROLE_WIDE_TURN) and len(gates) >= 4 else 1
        return [{"key": "skipped_gate", "gate": gate} for gate in rng.sample(gates, count)]
    return []  # the landing task: nothing to choose


DEVIATION_KEYS = ("time_offset", "missed_gate", "wide_of_gate", "skipped_point")


def describe_error(error: dict) -> str:
    """One error of family_errors in words, for the list of a flight's errors."""
    key = error["key"]
    if key == "time_offset":
        return f"{error['gate']} {error['seconds']:+g} s"
    if key == "missed_gate":
        return f"{error['gate']} missed"
    if key == "wide_of_gate":
        return f"{error['gate']} {error['metres']:+g} m to the side"
    if key == "skipped_point":
        return f"{error['point']} skipped"
    if key == "skipped_gate":
        return f"{error['gate']} not flown"
    if key == "radius_varies":
        return f"radius {error['rmin_m']:g}-{error['rmax_m']:g} m"
    if key == "circle_beside_centre":
        return f"circle {error['metres']:g} m beside the centre"
    if key == "short_flight":
        return f"airborne {error['minutes']:g} min"
    if key == "landing_outside_area":
        return "lands outside the area"
    return key


def _fly_family(contestant, plan: Plan, seed: int, family: str, clean_seen: int):
    """The flight of a pilot of a family other than the gate-timed one: the errors of family_errors, and when the generator
    refuses them for this route, the mild ones (timing), and then none. The plan says what was flown."""
    task = contestant.navigation_task
    number = contestant.contestant_number
    rng = random.Random(seed * 1000 + number)
    errors = family_errors(task, family, plan.role, rng, clean_seen, contestant)
    attempts = [errors]
    mild = [error for error in errors if error["key"] == "time_offset"]
    if mild != errors:
        attempts.append(mild)
    if errors:
        attempts.append([])
    last_error: Optional[Exception] = None
    for attempt in attempts:
        try:
            options: dict = {"seed": seed + number}
            chosen = None
            if attempt:
                chosen = _translate_errors(task, attempt)
                options.update(chosen.options)
                options.update(deviations=chosen.deviations, include_points=chosen.include_points)
            flight = synthetic_flight_for(contestant, **options)
        except (SyntheticFlightError, ValidationError) as error:
            last_error = error
            continue
        plan.deviations = list(chosen.deviations) if chosen else []
        # What the deviations list does not say (the others are described from the Deviation objects)
        plan.extra = [describe_error(error) for error in attempt if error["key"] not in DEVIATION_KEYS]
        if attempt != errors:
            plan.extra.append(f"(the errors planned could not be flown on this route: {last_error})")
        return flight
    raise SyntheticFlightError(str(last_error))


def make_flight(
    recipe_roles: dict[int, str],
    wide_gate: Optional[str] = None,
    wide_metres: float = DEFAULT_WIDE_METRES,
    paths: Optional[list[list[tuple[str, float]]]] = None,
    skip_procedure_turns: frozenset[int] = frozenset(),
):
    """The function that makes a pilot's flight on the route of the contestant's own task: the errors of the plan's role on the
    gates the route has (not the demonstration route's), by the family of the task type (see the module text).
    [recipe_roles]: the role each contestant number flies. [wide_gate]: the gate a wide turn is flown at (the seed chooses one of the
    gates between the first and the last otherwise), [wide_metres]: how far to the side of it. [paths]: the recipe `paths`: the
    offsets each pilot who is not clean flies, in the order of the contestant numbers (and nothing else is wrong with the flight).
    Every pilot flies the procedure turns the route asks for (gate-timed tasks), as a pilot of the task would; the pilots whose
    place among the pilots made (1 = the first) is in [skip_procedure_turns] fly straight on at them instead (a missed procedure
    turn)."""

    first_clean = min((number for number, role in recipe_roles.items() if role == ROLE_CLEAN), default=None)

    def fly(contestant, plan: Plan, seed: int):
        number = contestant.contestant_number
        # The first clean flight is the perfect one; the later clean ones are a second or two off
        clean_seen = 0 if plan.role == ROLE_CLEAN and number == first_clean else 1
        family = error_family(contestant.navigation_task)
        if family != GATE_TIMED:
            return _fly_family(contestant, plan, seed, family, clean_seen)
        names = _gate_names(contestant)
        place = sorted(recipe_roles).index(number) + 1 if number in recipe_roles else 1
        turns: list[Deviation] = (
            []
            if place in skip_procedure_turns
            else [ProcedureTurn(gate) for gate in _procedure_turn_gates(contestant, names)]
        )
        deviations: list[Deviation] = []
        if paths and plan.role == ROLE_WIDE_TURN:
            rank = sorted(n for n, role in recipe_roles.items() if role == ROLE_WIDE_TURN).index(number)
            # Any gate of the route, timed or not: an ANR corridor's turning points have no time, and are where a path leaves it
            every_gate = gate_names(contestant.navigation_task, GATE_TIMED)["gates"]
            for gate, metres in paths[rank % len(paths)]:
                if gate not in every_gate:
                    raise SyntheticFlightError(
                        f"--paths: the route has no gate {gate!r} (it has {', '.join(every_gate)})."
                    )
                deviations.append(LateralOffset(gate, metres))
            # No fallback: a path that cannot be flown must not become a perfect flight unseen
            flight = synthetic_flight_for(contestant, seed=seed + number, deviations=deviations + turns)
            plan.deviations = list(deviations + turns)
            return flight
        # SP is not the pilot's to be early at, and the last gate ends the flight: errors go on the gates between
        inner = names[1:-1]
        # A gate asked for is flown wide of even on a route with few timed gates (an ANR corridor has only SP and FP)
        if len(names) >= 4 or (wide_gate and plan.role == ROLE_WIDE_TURN):
            rng = random.Random(seed * 1000 + number)
            deviations = role_deviations(
                rng,
                plan.role,
                clean_seen=clean_seen,
                timed=names[1:],
                miss_candidates=inner,
                wide_candidates=[wide_gate] if wide_gate else inner,
                wide_metres=wide_metres,
            )
        # What the route cannot take (a time offset that does not fit between the neighbouring gates, a leg that is too short)
        # costs this pilot the errors, not the whole command: first the same gates a few seconds off, then none
        mild = [TimeOffset(d.gate, max(-3, min(3, d.seconds))) for d in deviations if isinstance(d, TimeOffset)]
        error = None
        attempts = [deviations + turns, mild + turns, turns] + ([[]] if turns else [])
        for attempt in attempts:
            try:
                flight = synthetic_flight_for(contestant, seed=seed + number, deviations=attempt)
            except (SyntheticFlightError, ValueError) as failure:
                error = failure
                continue
            plan.deviations = list(attempt)
            if attempt != deviations + turns:
                plan.extra = [f"(the errors planned did not fit this route: {error})"]
            return flight
        raise SyntheticFlightError(str(error)) if not isinstance(error, SyntheticFlightError) else error

    return fly


def _check_flight_is_over(contestant, now: Optional[datetime.datetime] = None) -> None:
    """A flight ahead of the clock cannot be scored: the contestant's tracking window must be over (with a minute to spare)."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    if contestant.finished_by_time + EXISTING_MARGIN_BEFORE_NOW > now:
        zone = ZoneInfo(seed_module.TIME_ZONE)
        raise FlightsError(
            f"The flight of contestant {contestant.pk} ({contestant.team}) is not over yet: its tracking window ends at "
            f"{contestant.finished_by_time.astimezone(zone):%Y-%m-%d %H:%M}, and it is {now.astimezone(zone):%H:%M} now. A flight "
            "ahead of the clock cannot be scored: give the contestant an earlier start time. Nothing was changed."
        )


def fly_existing_contestant(
    owner: MyUser,
    task: NavigationTask,
    contestant_id: int,
    *,
    seed: int,
    recipe: str,
    now: Optional[datetime.datetime] = None,
    wide_gate: Optional[str] = None,
    wide_metres: float = DEFAULT_WIDE_METRES,
    paths: Optional[list[list[tuple[str, float]]]] = None,
) -> FlightsResult:
    """A generated, scored flight for the contestant [contestant_id] of [task] at the contestant's own times (see the module text).
    Replaces the contestant's track and score. Raises FlightsError, before anything is changed, when the contestant is not in the
    task or the flight is not over yet."""
    started = time.monotonic()
    contestant = task.contestant_set.filter(pk=contestant_id).select_related("team__crew__member1", "team__aeroplane").first()
    if contestant is None:
        raise FlightsError(f"The task {task.name!r} has no contestant {contestant_id}.")
    _check_flight_is_over(contestant, now)
    result = FlightsResult(owner=owner.email, task=task, recipe=recipe)
    plan = make_plans(1, seed)[0]
    if recipe != RECIPE_MIXED:
        plan.role = recipe_role(recipe, 1 if recipe in (RECIPE_WIDE, RECIPE_PATHS) else 0)
    plan.air_speed = float(contestant.air_speed)
    plan.seconds_after_first = 0
    plan.deviations = []
    result.flight_day = contestant.takeoff_time.astimezone(ZoneInfo(seed_module.TIME_ZONE)).date()
    fly = make_flight({contestant.contestant_number: plan.role}, wide_gate, wide_metres, paths)

    def fly_checked(contestant_to_fly, plan_of_flight, flight_seed):
        flight = fly(contestant_to_fly, plan_of_flight, flight_seed)
        # The positions are generated from the contestant's own times; none may be ahead of the clock
        if flight.positions and flight.positions[-1].time > (now or datetime.datetime.now(datetime.timezone.utc)):
            raise FlightsError(f"The flight of contestant {contestant_id} would end after now: give it an earlier start time.")
        return flight

    with seeding_environment():
        try:
            result.flights, result.scoring_seconds = fly_and_score(
                [(contestant, plan, contestant.team)], seed, fly_checked
            )
        except SyntheticFlightError as error:
            raise FlightsError(f"No flight could be made for contestant {contestant_id}: {error}") from error
    result.busy = busy_window(result.flights)
    result.seconds = time.monotonic() - started
    return result


def add_flights(
    owner_email: str,
    task_name: str,
    *,
    contest_name: Optional[str] = None,
    flights: int = DEFAULT_FLIGHTS,
    seed: int = DEFAULT_SEED,
    recipe: str = RECIPE_MIXED,
    remove_only: bool = False,
    spacing: Optional[tuple[int, int]] = None,
    contestant_id: Optional[int] = None,
    wide_gate: Optional[str] = None,
    wide_metres: float = DEFAULT_WIDE_METRES,
    paths: Optional[list[list[tuple[str, float]]]] = None,
    skip_procedure_turns: frozenset[int] = frozenset(),
) -> FlightsResult:
    """Replaces the pilots this made for the task with [flights] new ones with generated, scored flights (or, with
    [remove_only], only removes them). With [contestant_id], instead: the flight of that existing contestant of the task, and
    nothing else (see the module text). [skip_procedure_turns]: the places (1 = the first pilot made) of the pilots who fly straight
    on where the route asks for a procedure turn; every other pilot flies them."""
    started = time.monotonic()
    owner = MyUser.objects.filter(email__iexact=(owner_email or "").strip()).first()
    if owner is None:
        raise FlightsError(
            f"There is no user with the e-mail address {owner_email!r}. The owner must be an existing user."
        )
    if not 1 <= flights <= MAXIMUM_FLIGHTS:
        raise FlightsError(f"The number of flights must be between 1 and {MAXIMUM_FLIGHTS}.")
    if recipe not in RECIPES:
        raise FlightsError(f"The recipe must be one of {', '.join(RECIPES)}.")
    if contestant_id is not None and skip_procedure_turns:
        raise FlightsError(
            "--skip-procedure-turns chooses among the pilots made: it cannot be combined with --contestant."
        )
    if (recipe == RECIPE_PATHS) != bool(paths):
        raise FlightsError("--recipe paths needs --paths, and --paths belongs to --recipe paths.")
    task = find_task(owner, task_name, contest_name)
    if contestant_id is not None:
        if remove_only or spacing is not None or flights != DEFAULT_FLIGHTS:
            raise FlightsError("--contestant flies that one contestant: it cannot be combined with --flights, --spacing-seconds or --remove.")
        return fly_existing_contestant(
            owner, task, contestant_id, seed=seed, recipe=recipe, wide_gate=wide_gate, wide_metres=wide_metres, paths=paths
        )
    result = FlightsResult(owner=owner.email, task=task, recipe=recipe)
    with seeding_environment():
        orphans = _remove_orphans(owner)
        if orphans:
            result.removed.append(f"{orphans} pilot(s) of tasks that no longer exist")
        removed = remove_flights(owner, task)
        if removed:
            result.removed.append(f"{removed} pilot(s) of this task from an earlier run")
        if remove_only:
            result.seconds = time.monotonic() - started
            return result
        plans = make_plans(flights, seed, spacing)
        if recipe != RECIPE_MIXED:
            for index, plan in enumerate(plans):
                plan.role = recipe_role(recipe, index)
        take_off, moved = first_take_off(task, plans)
        result.flight_day = take_off.date()
        if moved:
            result.notes.append(
                f"The flights are {moved} day(s) before the task: they are scored from tracks that must be in the past, "
                "and they would not have ended yet at the time of the task."
            )
        highest = max([number for number in task.contestant_set.values_list("contestant_number", flat=True)] or [0])
        first_number = highest + 1
        try:
            with transaction.atomic():
                contestants = create_pilot_contestants(
                    task,
                    plans,
                    take_off,
                    email=lambda number: PILOT_EMAIL.format(owner=owner.pk, task=task.pk, number=number - highest),
                    registration=lambda number: PILOT_REGISTRATION.format(
                        owner=owner.pk, task=task.pk, number=number - highest
                    ),
                    first_number=first_number,
                )
            roles = {contestant.contestant_number: plan.role for contestant, plan, _ in contestants}
            result.flights, result.scoring_seconds = fly_and_score(
                contestants, seed, make_flight(roles, wide_gate, wide_metres, paths, skip_procedure_turns)
            )
        except SyntheticFlightError as error:
            remove_flights(owner, task)
            raise FlightsError(f"No flight could be made for the task {task.name!r}: {error}") from error
        except Exception:
            remove_flights(owner, task)
            raise
    result.busy = busy_window(result.flights)
    result.seconds = time.monotonic() - started
    return result
