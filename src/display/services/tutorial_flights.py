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
rest typical). Errors need gates with a time: for a task type whose flight has none (a hunt, a circle, a landing, ...)
every flight is the flight a perfect pilot would fly.
"""

import datetime
import random
import re
import time
from dataclasses import dataclass, field
from typing import Optional
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Q

from display.models import Contest, MyUser, NavigationTask, Person, Team
from display.services import tutorial_seed as seed_module
from display.services.synthetic_flight import Deviation
from display.services.synthetic_flight_choices import SyntheticFlightError, synthetic_flight_for
from display.services.test_flights import _remove_results_of_team
from display.services.tutorial_seed import (
    DEFAULT_SEED,
    EMAIL_DOMAIN,
    FINISHED_BY_MINUTES_AFTER_TAKE_OFF,
    MARGIN_BEFORE_NOW,
    MAXIMUM_FLIGHTS,
    ROLE_CLEAN,
    ROLE_TYPICAL,
    Plan,
    SeededFlight,
    SeedError,
    create_pilot_contestants,
    fly_and_score,
    make_plans,
    remove_person,
    role_deviations,
    seeding_environment,
)
from display.templatetags.frontend_urls import fe_url

DEFAULT_FLIGHTS = 3
# The first take-off is this long after the start of the task (the trackers start ten minutes before it)
FIRST_TAKE_OFF_MINUTES_AFTER_TASK_START = 15
RECIPE_CLEAN = "clean"
RECIPE_TYPICAL = "typical"
RECIPE_MIXED = "mixed"
RECIPES = (RECIPE_CLEAN, RECIPE_TYPICAL, RECIPE_MIXED)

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

    @property
    def live_map_path(self) -> str:
        return fe_url("COMPETITION_MAP_DETAIL", contestId=self.task.contest_id, navigationTaskId=self.task.pk)

    @property
    def replay_path(self) -> str:
        return f"{self.live_map_path}?mode=playback&autoplay=true"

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
        minutes=max(plan.minutes_after_first for plan in plans) + FINISHED_BY_MINUTES_AFTER_TAKE_OFF
    )
    days = 0
    while start - datetime.timedelta(days=days) + last + MARGIN_BEFORE_NOW > now:
        days += 1
    return start - datetime.timedelta(days=days), days


def _gate_names(contestant) -> list[str]:
    """The names of the gates the contestant's flight crosses at a time, in route order ([] when the task type has none)."""
    clean = synthetic_flight_for(contestant, seed=0)
    return list(clean.choices.get("gate_times", {}))


def make_flight(recipe_roles: dict[int, str]):
    """The function that makes a pilot's flight on the route of the contestant's own task: the errors of the plan's role on the
    gates the route has (not the demonstration route's). [recipe_roles]: the role each contestant number flies."""

    def fly(contestant, plan: Plan, seed: int):
        number = contestant.contestant_number
        names = _gate_names(contestant)
        deviations: list[Deviation] = []
        # SP is not the pilot's to be early at, and the last gate ends the flight: errors go on the gates between
        inner = names[1:-1]
        if len(names) >= 4:
            rng = random.Random(seed * 1000 + number)
            deviations = role_deviations(
                rng,
                plan.role,
                clean_seen=0 if plan.role == ROLE_CLEAN and number == min(recipe_roles) else 1,
                timed=names[1:],
                miss_candidates=inner,
                wide_candidates=inner,
            )
        plan.deviations = deviations
        return synthetic_flight_for(contestant, seed=seed + number, deviations=deviations)

    return fly


def add_flights(
    owner_email: str,
    task_name: str,
    *,
    contest_name: Optional[str] = None,
    flights: int = DEFAULT_FLIGHTS,
    seed: int = DEFAULT_SEED,
    recipe: str = RECIPE_MIXED,
    remove_only: bool = False,
) -> FlightsResult:
    """Replaces the pilots this made for the task with [flights] new ones with generated, scored flights (or, with
    [remove_only], only removes them). See the module text."""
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
    task = find_task(owner, task_name, contest_name)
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
        plans = make_plans(flights, seed)
        if recipe != RECIPE_MIXED:
            for plan in plans:
                plan.role = ROLE_CLEAN if recipe == RECIPE_CLEAN else ROLE_TYPICAL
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
            result.flights, result.scoring_seconds = fly_and_score(contestants, seed, make_flight(roles))
        except SyntheticFlightError as error:
            remove_flights(owner, task)
            raise FlightsError(f"No flight could be made for the task {task.name!r}: {error}") from error
        except Exception:
            remove_flights(owner, task)
            raise
    result.seconds = time.monotonic() - started
    return result
