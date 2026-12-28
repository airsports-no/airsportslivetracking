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

A poker run's pilots can also be told which gates to leave out (`skip_gates`, by their place among the pilots made: the flight
passes outside the gate's circle) and to fly the gates from the last to the first (`reverse_gates`: the perfect flight's path flown
backwards), since a poker run deals its cards in any order. Its cards are dealt from the seed (`seeded_cards`), and each card's
log entry is given the time of its crossing (`time_cards_at_crossings`; the site stamps it with the time it was scored).

A pilot of a gate-timed task with declared times (2.A1, 2.A2, 2.A4) can be told to declare a time at single points before flying
(`declare_times`, by place: seconds added to the calculated time, `declare_shifted_times`); the flight then flies to the declared
time, so that a video can show what a declaration changes.

A turnpoint hunt pilot can also fly the round the other way (`reverse_gates`: the compulsory points declared and flown in the
reverse of the shortest order, the targets placed on the way as usual), which 2.B2 scores like any other order, and a 2.B2 pilot
can declare a fuel endurance (`fuel_endurance`, minutes after take-off): every gate crossed after it costs the fuel deadline
penalty. Both are saved as a declaration before the flight, as the pilot's declaration page saves it, and the flight is then
flown to it. `declare_sequence` makes every 2.B2 pilot declare the sequence it flies as well (where the declaration is optional): without
a sequence the site lays each target's gate line along the list of compulsory points and targets, not the pilot's way, and a target can
lie along the track and never be crossed (finding 2026-12-28).
"""

import dataclasses
import datetime
import random
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Optional, Sequence
from unittest.mock import patch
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
    _choose_hunt_order,
    _declare,
    _default_airborne_minutes,
    _distance,
    _fresh,
    _hunt_points,
    _isoformat_utc,
    _stored_declaration,
    _whole_seconds,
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
# An item of a path can also be "<gate>:<seconds>s" (that many seconds late at the gate, negative: early) or "<gate>:cut" (the curved
# leg that ends at the gate flown as a straight line, which leaves out the curve and the hidden gates on it: 2.A1). In a turnpoint hunt
# or contract navigation the paths' items are the errors of that family: "<gate>:<seconds>s" at a timed point, "<point>:skip" (a
# declared catalogue point that is not flown) and "<gate>:<metres>" (wide of a gate, missed beyond half its width).
RECIPE_PATHS = "paths"
PATH_CUT = "cut"
PATH_SKIP = "skip"
RECIPES = (RECIPE_CLEAN, RECIPE_TYPICAL, RECIPE_MIXED, RECIPE_WIDE, RECIPE_PATHS)
DEFAULT_WIDE_METRES = 700.0


@dataclass(frozen=True)
class PathSeconds:
    """An item "<gate>:<seconds>s" of --paths: that many seconds late at the gate (negative: early)."""

    seconds: float


@dataclass(frozen=True)
class PathRange:
    """A value "<low>-<high>" of --paths, for the circle (2.A7): "radius:450-550" flies a radius that varies between them."""

    low: float
    high: float


# The circle (2.A7) has no gates to be wide of or late at: its items of --paths are "radius:<Rmin>-<Rmax>" (the radius varies
# between them over every turn) and "beside:<metres>" (the circle flown round a point that far beyond CM along the run in: CM is
# outside it when that is more than the radius).
PATH_CIRCLE_RADIUS = "radius"
PATH_CIRCLE_BESIDE = "beside"
# A gate-timed task's item "late:<seconds>s" of --paths flies the whole flight that many seconds later than planned, every gate
# alike (a pilot held before take-off): scored against the planned start time every gate is late, and recalculated with the
# start time moved by as much ("Recalculate with new start time") the flight is on time again.
PATH_LATE_START = "late"
# The duration task (2.B3) has no gates to be wide of or late at either: its items of --paths are "airborne:<minutes>" (the pilot
# stays in the air that many minutes, where the perfect first pilot flies the default) and "landing:outside" (the aircraft comes to
# rest beyond the landing area, which costs the landing outside the area penalty).
PATH_DURATION_AIRBORNE = "airborne"
PATH_DURATION_LANDING = "landing"
PATH_OUTSIDE = "outside"
_RANGE = re.compile(r"^(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)$")


def parse_paths(text: Optional[str]) -> list[list[tuple[str, object]]]:
    """The paths of --paths: pilots separated by ';', the items of one pilot by ',', each item "<gate>:<metres>" (metres to the
    right of the gate centre, negative: to the left), "<gate>:<seconds>s" (late at the gate, negative: early, as a PathSeconds) or
    "<gate>:cut" (the curved leg to the gate flown straight, as PATH_CUT) or "<point>:skip" (hunts and contract: a declared catalogue
    point not flown, as PATH_SKIP). Raises FlightsError for what it cannot read."""
    paths = []
    for pilot in (text or "").split(";"):
        offsets = []
        for item in pilot.split(","):
            if not item.strip():
                continue
            gate, separator, raw = item.rpartition(":")
            raw = raw.strip()
            value: object = None
            if raw.lower() in (PATH_CUT, PATH_SKIP, PATH_OUTSIDE):
                value = raw.lower()
            elif _RANGE.match(raw):
                low, high = _RANGE.match(raw).groups()
                value = PathRange(float(low), float(high))
            else:
                seconds = raw.lower().endswith("s")
                try:
                    number = float(raw[:-1] if seconds else raw)
                except ValueError:
                    number = None
                if number is not None and number == number and abs(number) != float("inf"):
                    value = PathSeconds(number) if seconds else number
            if not separator or not gate.strip() or value is None:
                raise FlightsError(
                    f"--paths: {item.strip()!r} is not <gate>:<metres>, <gate>:<seconds>s, <gate>:cut, <point>:skip, "
                    "radius:<Rmin>-<Rmax>, beside:<metres>, airborne:<minutes> or landing:outside (for example 'WP 3:-700', "
                    "'WP 3:15s', 'WP 3:cut', 'TP 2:skip', 'radius:450-550', 'beside:1200', 'airborne:6' or 'landing:outside')."
                )
            offsets.append((gate.strip(), value))
        if offsets:
            paths.append(offsets)
    return paths


@dataclass
class CutCurve(Deviation):
    """Fly straight from `start` to `gate`: the curve points and the hidden gates between are left out, so the curved leg from
    `start` to `gate` is cut by its chord (the times of the gates stay; the chord is flown at the speed that keeps them)."""

    gate: str
    start: str
    phase = 20

    def apply(self, plan):
        first, end = plan.index_of(self.start), plan.index_of(self.gate)
        between = plan.knots[first + 1 : end]
        if not between:
            raise SyntheticFlightError(
                f"--paths: the leg from {self.start!r} to {self.gate!r} is not curved, so there is nothing to cut."
            )
        plan.knots[first + 1 : end] = [knot for knot in between if knot.overfly_of == self.start]
        plan.validate()

    def __repr__(self) -> str:
        return f"{self.gate}: the curved leg from {self.start} flown straight"


def _gate_before_curve(task: NavigationTask, gate: str) -> str:
    """The route waypoint where the leg that ends at [gate] begins: the waypoint before it that is neither a hidden gate nor a
    point of a curve. Raises SyntheticFlightError when the leg to [gate] has no curve."""
    waypoints = [waypoint for waypoint in task.route.waypoints if waypoint.type != "dummy"]
    names = [waypoint.name for waypoint in waypoints]
    if gate not in names:
        raise SyntheticFlightError(f"--paths: the route has no gate {gate!r}.")
    curved = False
    for waypoint in reversed(waypoints[: names.index(gate)]):
        if getattr(waypoint, "on_curved_segment", False):
            curved = True
            continue
        if waypoint.type == "secret":
            continue
        if not curved:
            raise SyntheticFlightError(f"--paths: the leg to {gate!r} is not curved, so there is nothing to cut.")
        return waypoint.name
    raise SyntheticFlightError(f"--paths: no waypoint before {gate!r} to fly straight from.")


def parse_places(text: Optional[str], option: str = "--skip-procedure-turns") -> frozenset[int]:
    """The pilots of --skip-procedure-turns (or of [option]): places among the pilots made (1 = the first), separated by ','. Raises
    FlightsError for what it cannot read."""
    places = set()
    for item in (text or "").split(","):
        if not item.strip():
            continue
        if not item.strip().isdigit() or int(item) < 1:
            raise FlightsError(f"{option}: {item.strip()!r} is not a pilot's place (1 is the first pilot).")
        places.add(int(item))
    return frozenset(places)


def parse_skip_gates(text: Optional[str]) -> dict[int, list[str]]:
    """The gates of --skip-gates: pilots separated by ';', each "<place>:<gate>[,<gate>...]" (the place among the pilots made, 1 = the
    first). Raises FlightsError for what it cannot read."""
    skips: dict[int, list[str]] = {}
    for item in (text or "").split(";"):
        if not item.strip():
            continue
        place, separator, gates = item.partition(":")
        names = [gate.strip() for gate in gates.split(",") if gate.strip()]
        if not separator or not place.strip().isdigit() or int(place) < 1 or not names:
            raise FlightsError(f"--skip-gates: {item.strip()!r} is not <place>:<gate>[,<gate>] (for example '2:WP 3').")
        skips.setdefault(int(place), []).extend(names)
    return skips


def parse_fuel_endurance(text: Optional[str]) -> dict[int, int]:
    """The declarations of --fuel-endurance: "<place>:<minutes>" separated by ',' or ';' (the place among the pilots made, 1 = the
    first). Raises FlightsError for what it cannot read."""
    minutes: dict[int, int] = {}
    for item in re.split(r"[;,]", text or ""):
        if not item.strip():
            continue
        place, separator, raw = item.partition(":")
        if not separator or not place.strip().isdigit() or int(place) < 1 or not raw.strip().isdigit() or int(raw) < 1:
            raise FlightsError(f"--fuel-endurance: {item.strip()!r} is not <place>:<minutes> (for example '3:9').")
        minutes[int(place)] = int(raw)
    return minutes


def declare_hunt_round(
    contestant,
    *,
    reverse: bool,
    fuel_minutes: Optional[int],
    targets: Sequence[str],
    seed: int,
    declare_sequence: bool = False,
):
    """Saves for a turnpoint hunt [contestant] the declaration the generator would make (a time at each compulsory point, in the
    order of the shortest round, with the targets put on the way), but with the round flown the other way when [reverse], the
    fuel endurance [fuel_minutes] (2.B2) when given, and the sequence flown also in 2.B2 when [declare_sequence] (2.A6 always
    declares it). The flight generated afterwards flies this declaration. Returns the contestant read again."""
    from display.utilities.task_types import TURNPOINT_HUNT, stored_task_type

    definition = stored_task_type(contestant.navigation_task)
    if fuel_minutes is not None and not definition.has_fuel_deadline:
        raise SyntheticFlightError("--fuel-endurance is for the limited fuel turnpoint hunt (2.B2) only.")
    contestant = _fresh(contestant)
    projector = contestant.navigation_task.get_projector()
    compulsory, available = _hunt_points(contestant, projector)
    if len(compulsory) != 3:
        raise SyntheticFlightError(f"The task needs three compulsory timed points, it has {len(compulsory)}.")
    rng = random.Random(seed * 1000 + contestant.contestant_number)
    shortest, _ = _choose_hunt_order(compulsory, {}, 0, rng)
    if reverse:
        shortest = list(reversed(shortest))
    # The targets go where they add least to the round, as the generator puts them
    from display.services.synthetic_flight_choices import _insert_targets

    positions = {**compulsory, **available}
    order, _ = _insert_targets(shortest, positions, sorted(available), len(targets) or 2, rng, targets)
    speed = float(contestant.air_speed) * 1852.0 / 3600.0
    start = contestant.takeoff_time + datetime.timedelta(minutes=contestant.minutes_to_starting_point)
    flown = 0.0
    times: dict[str, datetime.datetime] = {}
    for index, name in enumerate(order):
        if index:
            flown += _distance(positions[order[index - 1]], positions[name])
        if name in compulsory:
            times[name] = start + datetime.timedelta(seconds=_whole_seconds(flown / speed))
    declaration: dict = {"compulsory_point_times": {name: _isoformat_utc(time) for name, time in times.items()}}
    if definition.key == TURNPOINT_HUNT or declare_sequence:
        declaration["declared_sequence"] = order
    if fuel_minutes is not None:
        declaration["fuel_metadata"] = {"declared_endurance_minutes": fuel_minutes}
    _declare(contestant, declaration)
    return _fresh(contestant)


def declare_start_point_first(contestant):
    """Saves a contract navigation (2.A3) declaration again with SP first in its sequence, as the pilot's declaration page saves
    it. The generator (as the API's declared_before_mp/declared_after_mp input) saves the sequence without SP, and the pilot's page
    then shows the points before MP as left out and those after MP as before it (finding 2026-12-28). The compiled route does not change: the
    compiler skips SP in the sequence. Nothing is done when the sequence already starts with SP."""
    declaration = _stored_declaration(contestant)
    sequence = list(declaration.get("declared_sequence") or [])
    if sequence and sequence[0] != "SP":
        _declare(contestant, {**declaration, "declared_sequence": ["SP", *sequence]})


def parse_declare_times(text: Optional[str]) -> dict[int, dict[str, float]]:
    """The declarations of --declare-times: pilots separated by ';', each "<place>:<gate>:<seconds>s[,<gate>:<seconds>s]" (the place
    among the pilots made, 1 = the first; the seconds added to the gate's calculated time, negative: earlier). Raises FlightsError
    for what it cannot read."""
    declared: dict[int, dict[str, float]] = {}
    for pilot in (text or "").split(";"):
        if not pilot.strip():
            continue
        place, separator, items = pilot.partition(":")
        times: dict[str, float] = {}
        for item in items.split(","):
            gate, colon, raw = item.rpartition(":")
            raw = raw.strip().lower()
            try:
                seconds = float(raw[:-1]) if raw.endswith("s") else None
            except ValueError:
                seconds = None
            if not colon or not gate.strip() or seconds is None or seconds != seconds or abs(seconds) == float("inf"):
                times = {}
                break
            times[gate.strip()] = seconds
        if not separator or not place.strip().isdigit() or int(place) < 1 or not times:
            raise FlightsError(
                f"--declare-times: {pilot.strip()!r} is not <place>:<gate>:<seconds>s[,<gate>:<seconds>s] "
                "(for example '2:WP 3:40s')."
            )
        declared.setdefault(int(place), {}).update(times)
    return declared


def declare_shifted_times(contestant, shifts: dict[str, float]):
    """Saves for [contestant] the declaration of times its task asks for (2.A1, 2.A2: every point; 2.A4: single turn points), as the
    pilot's declaration page would, in seconds after the start point: each gate of [shifts] at its calculated time plus that many
    seconds, and for a task that needs a time at every point the other points at their calculated times. The flight generated
    afterwards flies to the declared times. Returns the contestant read again."""
    from display.services.contestant_task_compiler import (
        TIME_REFERENCE,
        TIME_REFERENCE_START_POINT,
        ContestantTaskCompiler,
    )
    from display.utilities.task_types import stored_task_type

    definition = stored_task_type(contestant.navigation_task)
    key = definition.absolute_time_declaration_key
    points = ContestantTaskCompiler(contestant).declaration_form().get("time_points", []) if key else []
    if not points:
        raise SyntheticFlightError("--declare-times: this task has no times at turn points to declare.")
    unknown = [gate for gate in shifts if gate not in points]
    if unknown:
        raise SyntheticFlightError(
            f"--declare-times: {unknown[0]!r} is not a point with a declared time (they are {', '.join(points)})."
        )
    contestant = _fresh(contestant)
    scheduled = contestant.gate_times
    anchor = contestant.gate_time_anchor()
    names = points if definition.declaration_required else list(shifts)
    seconds = {name: (scheduled[name] - anchor).total_seconds() + shifts.get(name, 0.0) for name in names}
    _declare(contestant, {TIME_REFERENCE: TIME_REFERENCE_START_POINT, key: seconds})
    return _fresh(contestant)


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


def _reversed_flight(flight):
    """[flight] flown the other way round: the same path from its end to its start, at the same times (the positions are evenly
    spaced in time), so a poker run's gates are passed from the last to the first."""
    positions = list(flight.positions)
    flight.positions = [
        dataclasses.replace(position, time=original.time, course=(position.course + 180.0) % 360.0)
        for position, original in zip(reversed(positions), positions)
    ]
    return flight


def _fly_family(
    contestant,
    plan: Plan,
    seed: int,
    family: str,
    clean_seen: int,
    skip_gates: Sequence[str] = (),
    reverse: bool = False,
    path: Optional[list[tuple[str, object]]] = None,
    targets: Sequence[str] = (),
    fuel_minutes: Optional[int] = None,
    declare_sequence: bool = False,
):
    """The flight of a pilot of a family other than the gate-timed one: the errors of family_errors, and when the generator
    refuses them for this route, the mild ones (timing), and then none. The plan says what was flown. [skip_gates] (poker run):
    gates this pilot leaves out as well, asked for by name, which are never dropped; [reverse] (poker run): the gates are flown from
    the last to the first. [path] (contract, hunts; the recipe `paths`): this pilot's errors instead, flown as asked or not at all.
    [targets] (contract, hunts): catalogue points every pilot declares and flies (more may be chosen besides). In a turnpoint hunt
    [reverse] flies the round the other way, [fuel_minutes] (2.B2) declares that fuel endurance and [declare_sequence] (2.B2)
    declares the sequence flown (declare_hunt_round)."""
    task = contestant.navigation_task
    number = contestant.contestant_number
    if family == HUNT and (reverse or fuel_minutes is not None or declare_sequence):
        contestant = declare_hunt_round(
            contestant,
            reverse=reverse,
            fuel_minutes=fuel_minutes,
            targets=targets,
            seed=seed,
            declare_sequence=declare_sequence,
        )
        reverse = False
    elif fuel_minutes is not None or declare_sequence:
        raise SyntheticFlightError("--fuel-endurance and --declare-sequence are for the turnpoint hunts only.")
    if path is not None:
        return _fly_family_path(contestant, plan, seed, family, path, targets)
    rng = random.Random(seed * 1000 + number)
    errors = family_errors(task, family, plan.role, rng, clean_seen, contestant)
    if skip_gates or reverse:
        if family != POKER_FAMILY:
            raise SyntheticFlightError(
                "--skip-gates is for a poker run only, --reverse-gates for a poker run and the turnpoint hunts."
            )
        every = gate_names(task, family)["gates"]
        unknown = [gate for gate in skip_gates if gate not in every]
        if unknown:
            raise SyntheticFlightError(
                f"--skip-gates: the route has no gate {unknown[0]!r} (it has {', '.join(every)})."
            )
        asked = [{"key": "skipped_gate", "gate": gate} for gate in dict.fromkeys(skip_gates)]
        if asked:
            # What was asked for is flown or the command fails: no fallback to a flight without it
            errors = asked
            chosen = _translate_errors(task, errors)
            options: dict = {"seed": seed + number, **chosen.options}
            flight = synthetic_flight_for(contestant, **options)
            plan.deviations = []
            plan.extra = [describe_error(error) for error in errors]
            if reverse:
                flight = _reversed_flight(flight)
                plan.extra.append("gates flown from the last to the first")
            return flight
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
            if targets:
                options["include_points"] = list(targets)
            chosen = None
            if attempt:
                chosen = _translate_errors(task, attempt)
                options.update(chosen.options)
                options.update(
                    deviations=chosen.deviations, include_points=list(dict.fromkeys([*targets, *chosen.include_points]))
                )
            flight = synthetic_flight_for(contestant, **options)
        except (SyntheticFlightError, ValidationError) as error:
            last_error = error
            continue
        plan.deviations = list(chosen.deviations) if chosen else []
        # What the deviations list does not say (the others are described from the Deviation objects)
        plan.extra = [describe_error(error) for error in attempt if error["key"] not in DEVIATION_KEYS]
        if attempt != errors:
            plan.extra.append(f"(the errors planned could not be flown on this route: {last_error})")
        if reverse:
            flight = _reversed_flight(flight)
            plan.extra.append("gates flown from the last to the first")
        return flight
    raise SyntheticFlightError(str(last_error))


def _fly_family_path(
    contestant, plan: Plan, seed: int, family: str, path: list[tuple[str, object]], targets: Sequence[str]
):
    """A contract or hunt pilot's flight with exactly the errors of [path] (the recipe `paths`): "<gate>:<seconds>s" late at a
    timed point, "<point>:skip" a declared catalogue point not flown, "<gate>:<metres>" wide of a gate. No fallback: a path that
    cannot be flown fails the command rather than become another flight unseen."""
    if family not in (CONTRACT, HUNT, CIRCLE_FAMILY, DURATION_FAMILY):
        raise SyntheticFlightError(
            "--paths is for gate-timed tasks, contract navigation, the turnpoint hunts, the circle and the duration task, not for "
            "this task type."
        )
    errors: list[dict] = []
    for gate, value in path:
        if family == DURATION_FAMILY:
            if gate == PATH_DURATION_AIRBORNE and isinstance(value, float) and value > 0:
                errors.append({"key": "short_flight", "minutes": value})
            elif gate == PATH_DURATION_LANDING and value == PATH_OUTSIDE:
                errors.append({"key": "landing_outside_area"})
            else:
                raise SyntheticFlightError(
                    "--paths: the duration task's items are 'airborne:<minutes>' and 'landing:outside', "
                    f"e.g. 'airborne:6;landing:outside', not {gate!r}."
                )
            continue
        if family == CIRCLE_FAMILY:
            if gate == PATH_CIRCLE_RADIUS and isinstance(value, PathRange):
                errors.append({"key": "radius_varies", "rmin_m": value.low, "rmax_m": value.high})
            elif gate == PATH_CIRCLE_BESIDE and isinstance(value, float) and value > 0:
                errors.append({"key": "circle_beside_centre", "metres": value})
            else:
                raise SyntheticFlightError(
                    "--paths: the circle's items are 'radius:<Rmin>-<Rmax>' and 'beside:<metres>', "
                    f"e.g. 'radius:450-550;beside:1200', not {gate!r}."
                )
            continue
        if isinstance(value, PathRange):
            raise SyntheticFlightError("--paths: '<low>-<high>' is only for the circle's 'radius:<Rmin>-<Rmax>'.")
        if value == PATH_OUTSIDE:
            raise SyntheticFlightError("--paths: 'landing:outside' is for the duration task.")
        if value == PATH_SKIP:
            errors.append({"key": "skipped_point", "point": gate})
        elif value == PATH_CUT:
            raise SyntheticFlightError("--paths: '<gate>:cut' is for a curved leg of a gate-timed task.")
        elif isinstance(value, PathSeconds):
            errors.append({"key": "time_offset", "gate": gate, "seconds": value.seconds})
        else:
            errors.append({"key": "wide_of_gate", "gate": gate, "metres": value})
    try:
        chosen = _translate_errors(contestant.navigation_task, errors)
    except ValidationError as error:
        raise SyntheticFlightError(f"--paths: {' '.join(error.messages)}") from error
    flight = synthetic_flight_for(
        contestant,
        seed=seed + contestant.contestant_number,
        deviations=chosen.deviations,
        include_points=list(dict.fromkeys([*targets, *chosen.include_points])),
        **chosen.options,
    )
    plan.deviations = list(chosen.deviations)
    plan.extra = [describe_error(error) for error in errors if error["key"] not in DEVIATION_KEYS]
    return flight


def make_flight(
    recipe_roles: dict[int, str],
    wide_gate: Optional[str] = None,
    wide_metres: float = DEFAULT_WIDE_METRES,
    paths: Optional[list[list[tuple[str, object]]]] = None,
    skip_procedure_turns: frozenset[int] = frozenset(),
    skip_gates: Optional[dict[int, list[str]]] = None,
    reverse_gates: frozenset[int] = frozenset(),
    declare_times: Optional[dict[int, dict[str, float]]] = None,
    targets: Sequence[str] = (),
    fuel_endurance: Optional[dict[int, int]] = None,
    declare_sequence: bool = False,
):
    """The function that makes a pilot's flight on the route of the contestant's own task: the errors of the plan's role on the
    gates the route has (not the demonstration route's), by the family of the task type (see the module text).
    [recipe_roles]: the role each contestant number flies. [wide_gate]: the gate a wide turn is flown at (the seed chooses one of the
    gates between the first and the last otherwise), [wide_metres]: how far to the side of it. [paths]: the recipe `paths`: the
    offsets each pilot who is not clean flies, in the order of the contestant numbers (and nothing else is wrong with the flight).
    Every pilot flies the procedure turns the route asks for (gate-timed tasks), as a pilot of the task would; the pilots whose
    place among the pilots made (1 = the first) is in [skip_procedure_turns] fly straight on at them instead (a missed procedure
    turn). [declare_times]: the pilots (by place) who declare a time at single gates before they fly, as seconds added to the
    calculated time (declare_shifted_times); the flight then flies to the declared time. [targets] (contract, hunts): catalogue points
    every pilot declares and flies, so that the pilots fly the same targets (the generator otherwise picks two or three at random)."""

    first_clean = min((number for number, role in recipe_roles.items() if role == ROLE_CLEAN), default=None)

    def fly(contestant, plan: Plan, seed: int):
        number = contestant.contestant_number
        # The first clean flight is the perfect one; the later clean ones are a second or two off
        clean_seen = 0 if plan.role == ROLE_CLEAN and number == first_clean else 1
        family = error_family(contestant.navigation_task)
        place = sorted(recipe_roles).index(number) + 1 if number in recipe_roles else 1
        if family != GATE_TIMED:
            path = None
            if paths and plan.role == ROLE_WIDE_TURN:
                rank = sorted(n for n, role in recipe_roles.items() if role == ROLE_WIDE_TURN).index(number)
                path = paths[rank % len(paths)]
            fuel_minutes = (fuel_endurance or {}).get(place)
            flight = _fly_family(
                contestant,
                plan,
                seed,
                family,
                clean_seen,
                skip_gates=(skip_gates or {}).get(place, ()),
                reverse=place in reverse_gates,
                path=path,
                targets=targets,
                fuel_minutes=fuel_minutes,
                declare_sequence=declare_sequence,
            )
            if family == HUNT and place in reverse_gates:
                plan.extra = [*plan.extra, "the round of compulsory points flown the other way"]
            if fuel_minutes is not None:
                plan.extra = [*plan.extra, f"fuel endurance of {fuel_minutes} min declared"]
            if family == CONTRACT:
                declare_start_point_first(contestant)
            return flight
        if fuel_endurance or declare_sequence:
            raise SyntheticFlightError("--fuel-endurance and --declare-sequence are for the turnpoint hunts only.")
        if targets:
            raise SyntheticFlightError("--targets is for contract navigation and the turnpoint hunts.")
        if (skip_gates or reverse_gates) and family == GATE_TIMED:
            raise SyntheticFlightError("--skip-gates and --reverse-gates are for a poker run only.")
        declared = (declare_times or {}).get(place)
        if declared:
            contestant = declare_shifted_times(contestant, declared)
        names = _gate_names(contestant)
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
            late_start = 0.0
            for gate, value in paths[rank % len(paths)]:
                if gate == PATH_LATE_START:
                    if not isinstance(value, PathSeconds):
                        raise SyntheticFlightError("--paths: 'late' takes seconds, for example 'late:120s'.")
                    late_start += value.seconds
                    continue
                if gate not in every_gate:
                    raise SyntheticFlightError(
                        f"--paths: the route has no gate {gate!r} (it has {', '.join(every_gate)})."
                    )
                if value == PATH_SKIP:
                    raise SyntheticFlightError(
                        "--paths: '<point>:skip' is for contract navigation and the turnpoint hunts."
                    )
                if value == PATH_OUTSIDE:
                    raise SyntheticFlightError("--paths: 'landing:outside' is for the duration task.")
                if value == PATH_CUT:
                    deviations.append(CutCurve(gate, _gate_before_curve(contestant.navigation_task, gate)))
                elif isinstance(value, PathSeconds):
                    deviations.append(TimeOffset(gate, value.seconds))
                else:
                    deviations.append(LateralOffset(gate, value))
            # No fallback: a path that cannot be flown must not become a perfect flight unseen
            flight = synthetic_flight_for(contestant, seed=seed + number, deviations=deviations + turns)
            plan.deviations = list(deviations + turns)
            if late_start:
                shift = datetime.timedelta(seconds=late_start)
                flight.positions = [
                    dataclasses.replace(position, time=position.time + shift) for position in flight.positions
                ]
                plan.extra = [*plan.extra, f"the whole flight {late_start:+g} s (a late start)"]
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


@contextmanager
def seeded_cards(seed: int):
    """A poker run's cards dealt from the seed, so that the same command deals the same hands every time (a video can then say
    which hand wins). The site deals at random from a set, whose order changes from one process to the next
    (PlayingCard.get_random_unique_card); here the cards left are sorted and one is chosen with a generator of the seed."""
    from display.models import PlayingCard
    from display.poker.poker_cards import PLAYING_CARDS

    rng = random.Random(seed)

    def deal(cls, contestant) -> str:
        existing = set(contestant.playingcard_set.values_list("card", flat=True))
        left = sorted(card for card, _ in PLAYING_CARDS if card not in existing)
        if not left:
            raise ValueError("There are no cards left to deal.")
        return rng.choice(left)

    with patch.object(PlayingCard, "get_random_unique_card", classmethod(deal)):
        yield


def time_cards_at_crossings(task: NavigationTask) -> int:
    """A poker run's card entries (the score log's "Received card ..." and the map's annotation of each) given the time of the
    position the card was dealt at, for every contestant of [task]. The site stamps a card with the clock of the machine that
    scored it (PlayingCard.add_contestant_card), which in a live flight is the moment of the crossing, but in a flight scored
    afterwards (an uploaded GPX track, a recalculation, these generated flights) is when it was scored: the replay would then
    show no card dealt during the flight and a score of 0 to the end. The position is the one the annotation is placed at (the
    calculator's position when it found the crossing). Returns how many entries were changed."""
    from display.models import ScoreLogEntry, TrackAnnotation
    from display.models.contestant_utility_models import ContestantReceivedPosition

    changed = 0
    if error_family(task) != POKER_FAMILY:
        return changed
    for entry in ScoreLogEntry.objects.filter(contestant__navigation_task=task, message__startswith="Received card"):
        annotation = TrackAnnotation.objects.filter(score_log_entry=entry).first()
        if annotation is None:
            continue
        position = (
            ContestantReceivedPosition.objects.filter(
                contestant_id=entry.contestant_id, latitude=annotation.latitude, longitude=annotation.longitude
            )
            .order_by("time")
            .first()
        )
        if position is None:
            # An interpolated position is not stored: the stored one nearest to it
            nearby = ContestantReceivedPosition.objects.filter(
                contestant_id=entry.contestant_id,
                latitude__range=(annotation.latitude - 0.01, annotation.latitude + 0.01),
                longitude__range=(annotation.longitude - 0.02, annotation.longitude + 0.02),
            )
            position = min(
                nearby,
                key=lambda p: (
                    (p.latitude - annotation.latitude) ** 2 + ((p.longitude - annotation.longitude) * 0.5) ** 2
                ),
                default=None,
            )
        if position is None:
            continue
        ScoreLogEntry.objects.filter(pk=entry.pk).update(time=position.time)
        TrackAnnotation.objects.filter(pk=annotation.pk).update(time=position.time)
        changed += 1
    return changed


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
    paths: Optional[list[list[tuple[str, object]]]] = None,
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
            time_cards_at_crossings(task)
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
    paths: Optional[list[list[tuple[str, object]]]] = None,
    skip_procedure_turns: frozenset[int] = frozenset(),
    skip_gates: Optional[dict[int, list[str]]] = None,
    reverse_gates: frozenset[int] = frozenset(),
    declare_times: Optional[dict[int, dict[str, float]]] = None,
    targets: Sequence[str] = (),
    fuel_endurance: Optional[dict[int, int]] = None,
    declare_sequence: bool = False,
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
    if contestant_id is not None and (
        skip_procedure_turns or skip_gates or reverse_gates or declare_times or fuel_endurance
    ):
        raise FlightsError(
            "--skip-procedure-turns, --skip-gates, --reverse-gates, --declare-times and --fuel-endurance choose among the pilots "
            "made: they cannot be combined with --contestant."
        )
    beyond = [
        place
        for place in [*(skip_gates or {}), *reverse_gates, *(declare_times or {}), *(fuel_endurance or {})]
        if place > flights
    ]
    if beyond:
        raise FlightsError(
            f"--skip-gates/--reverse-gates/--declare-times/--fuel-endurance: pilot {beyond[0]} is not made "
            f"(--flights is {flights})."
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
            with seeded_cards(seed):
                result.flights, result.scoring_seconds = fly_and_score(
                    contestants, seed, make_flight(
                        roles,
                        wide_gate,
                        wide_metres,
                        paths,
                        skip_procedure_turns,
                        skip_gates,
                        reverse_gates,
                        declare_times,
                        targets,
                        fuel_endurance,
                        declare_sequence,
                    )
                )
            time_cards_at_crossings(task)
        except SyntheticFlightError as error:
            remove_flights(owner, task)
            raise FlightsError(f"No flight could be made for the task {task.name!r}: {error}") from error
        except Exception:
            remove_flights(owner, task)
            raise
    result.busy = busy_window(result.flights)
    result.seconds = time.monotonic() - started
    return result
