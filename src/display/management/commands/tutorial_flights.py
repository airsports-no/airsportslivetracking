import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from display.services import tutorial_flights
from display.services.tutorial_seed import SeedError, parse_spacing

HELP = """Add fictional pilots with generated, scored flights to a navigation task that already exists.

Development only (refuses unless the site runs with MODE=dev).

For the tutorial videos: the video makes a route and a task through the website, and this gives the task a field to show on the
live map and in the results. The flights are generated for the task's own route (any task type the synthetic flight generator
supports; where a type needs a declaration, one is made) and scored by the real calculators in this process: no Celery worker,
no Traccar. The pilots are fictional (tutorial-pilot-<owner id>-<task id>-NN@demo.invalid, aeroplanes LN-TP<owner id>-<task id>-n),
numbered after the contestants the task already has, and placed in the past (from 15 minutes after the start of the task, or the
day before when that is too late for the flights to be over).

Running it again for the same task replaces the pilots it made for that task and nothing else. --remove only removes them. The
persons of deleted tasks that it made earlier are removed too. See display/services/tutorial_flights.py for how it recognises its own.

Recipes (--recipe): wide (the first pilot is perfect and every other one flies --wide-metres, 700 by default, to the side of one gate,
--wide-gate or one the seed chooses: for a corridor, a flight that leaves it where it is narrow; gate-timed task types),
clean (no errors, or a second or two), typical (timing errors of 3 to 9 seconds at three or four gates),
mixed (the default: from four flights a missed gate, from eight a wide turn, one in five clean, the rest typical),
paths (the first pilot is perfect, every later pilot flies the path of --paths: lateral offsets at gates, for a flight through, beside or
round a zone, seconds late at a gate ('WP 2:14s'), or a curved leg cut by its chord ('WP 3:cut'); no other error).
--spacing-seconds MIN[-MAX] sets the seconds between take-offs (default 3, 4 or 5 minutes; at least 5: closer and the aircraft lie on
top of each other on the map). The errors depend on the task type: late or early at gates, a missed gate or a declared point not
flown (gate-timed, contract and hunts), a circle's radius or centre, a short flight or a landing outside the area (duration), gates
left out (poker run); see display/services/tutorial_flights.py. For a poker run, --skip-gates and --reverse-gates choose who leaves which
gate out and who flies the gates from the last to the first.
--json prints only a JSON object (ids and names of the contest and the task, the live map path, the replay path, `busy_window`: the
time in which most of the field is airborne together, with `replay_path_busy`, the replay address that starts there, the
contestants with ids, scores and flight order download paths).

--contestant ID flies an existing contestant of the task instead (the pilot a video has added through the website: Register my team, Quick Add):
a generated, scored flight at the contestant's own times, with the recipe's errors of one pilot, replacing the contestant's own track and
score. Nothing is made, and nothing else is touched. The contestant's times are not changed, so the flight must be over already (its tracking
window ended): otherwise the command stops before changing anything and says so. Not combined with --flights, --spacing-seconds or --remove.
The --json result has that contestant, with its flight order path, as before.

Example: python manage.py tutorial_flights --owner tutorials@demo.invalid --task "Task 2.A5 Unknown legs" --flights 2 --json
"""


class Command(BaseCommand):
    help = HELP

    def create_parser(self, *args, **kwargs):
        from django.core.management.base import DjangoHelpFormatter

        class Formatter(DjangoHelpFormatter):
            def _fill_text(self, text, width, indent):
                return "".join(indent + line for line in text.splitlines(keepends=True))

        kwargs["formatter_class"] = Formatter
        return super().create_parser(*args, **kwargs)

    def add_arguments(self, parser):
        parser.add_argument(
            "--owner", required=True, help="E-mail address of a user who manages the contest of the task."
        )
        parser.add_argument("--task", required=True, help="Name of the navigation task.")
        parser.add_argument("--contest", help="Name of the contest, when several contests have a task of that name.")
        parser.add_argument("--flights", type=int, default=tutorial_flights.DEFAULT_FLIGHTS, help="Number of pilots.")
        parser.add_argument("--seed", type=int, default=tutorial_flights.DEFAULT_SEED, help="Decides who flies how.")
        parser.add_argument("--recipe", choices=tutorial_flights.RECIPES, default=tutorial_flights.RECIPE_MIXED)
        parser.add_argument(
            "--spacing-seconds",
            metavar="MIN[-MAX]",
            help="Seconds between one take-off and the next, a number or a range such as 30-60 (at least 5): a close spacing "
            "puts most of the field in the air together early in the replay. Default: 3, 4 or 5 minutes.",
        )
        parser.add_argument(
            "--contestant",
            type=int,
            metavar="ID",
            help="Fly this existing contestant of the task (at its own times, which must be in the past) instead of adding pilots.",
        )
        parser.add_argument(
            "--wide-gate",
            metavar="GATE",
            help="With --recipe wide: the name of the gate the wide pilots fly to the side of (as the route names it, e.g. 'WP 4'). "
            "Default: one of the gates between the first and the last, chosen by the seed.",
        )
        parser.add_argument(
            "--wide-metres",
            type=float,
            default=tutorial_flights.DEFAULT_WIDE_METRES,
            help="With --recipe wide: how many metres to the side of the gate (default %(default)s).",
        )
        parser.add_argument(
            "--paths",
            metavar="PATHS",
            help="With --recipe paths: what each pilot after the first flies, as lateral offsets at gates: pilots separated by ';', the "
            "offsets of one pilot by ',', each '<gate>:<metres>' with the metres to the right of the gate (negative: to the left), "
            "e.g. 'WP 2:700,WP 3:700;WP 2:-700,WP 3:-700;WP 4:800'. The first pilot is perfect, the others have no other error. "
            "For flights that pass through a zone, beside it, or round it. An item can also be '<gate>:<seconds>s' (that many "
            "seconds late at the gate, negative: early) or '<gate>:cut' (the curved leg that ends at the gate flown straight, "
            "leaving out the curve and its hidden gates), e.g. 'WP 2:14s;WP 3:cut'. In contract navigation and the turnpoint hunts "
            "the items are '<gate>:<seconds>s' at a timed point, '<point>:skip' (a declared catalogue point not flown) and "
            "'<gate>:<metres>', e.g. 'CP 2:25s;TP 3:skip'. In the circle (2.A7) they are 'radius:<Rmin>-<Rmax>' (the radius varies "
            "between them) and 'beside:<metres>' (the circle flown round a point that far beyond CM), e.g. "
            "'radius:450-550;beside:1200'. In a gate-timed task 'late:<seconds>s' flies the pilot's whole flight that many seconds later "
            "than planned, every gate alike (a pilot held before take-off), e.g. 'late:120s'. In the duration task (2.B3) they are "
            "'airborne:<minutes>' (that many minutes in the air) and 'landing:outside' (comes to rest outside the landing area), e.g. "
            "'airborne:6;landing:outside'.",
        )
        parser.add_argument(
            "--targets",
            metavar="POINTS",
            help="Contract navigation and the turnpoint hunts: catalogue points that every pilot declares and flies, separated "
            "by ',', e.g. 'TP 1,TP 2,TP 3' (the generator otherwise picks two or three at random for each pilot).",
        )
        parser.add_argument(
            "--skip-procedure-turns",
            metavar="PILOTS",
            help="The pilots (by their place among the pilots made, 1 = the first; several separated by ',') who fly straight on "
            "where the route asks for a procedure turn, which the task scores as a missed procedure turn. Every other pilot flies "
            "the procedure turns.",
        )
        parser.add_argument(
            "--skip-gates",
            metavar="PILOTS",
            help="Poker run: gates the given pilots leave out (no card), as '<place>:<gate>[,<gate>]' with the place among the pilots "
            "made (1 = the first), several pilots separated by ';', e.g. '2:WP 3'. The flight passes outside each such gate's "
            "circle. Combine with --recipe clean so that nothing else is left out.",
        )
        parser.add_argument(
            "--reverse-gates",
            metavar="PILOTS",
            help="Poker run: the pilots (places among the pilots made, separated by ',') who fly the gates from the last to the first. "
            "Turnpoint hunts: the pilots who declare and fly the round of compulsory points the other way.",
        )
        parser.add_argument(
            "--fuel-endurance",
            metavar="PILOTS",
            help="Limited fuel turnpoint hunt (2.B2): the given pilots declare a fuel endurance before they fly, as '<place>:<minutes>' "
            "(minutes after take-off; several pilots separated by ','), e.g. '3:9'. Every gate crossed after it costs the "
            "scorecard's fuel deadline penalty.",
        )
        parser.add_argument(
            "--declare-sequence",
            action="store_true",
            help="Limited fuel turnpoint hunt (2.B2): every pilot also declares the sequence it flies (optional in 2.B2), so that "
            "each target's gate line lies across the pilot's way.",
        )
        parser.add_argument(
            "--declare-times",
            metavar="PILOTS",
            help="Gate-timed tasks with declared times (2.A1, 2.A2, 2.A4): the given pilots declare, before they fly, a time at "
            "single points as seconds after the calculated time, as '<place>:<gate>:<seconds>s[,<gate>:<seconds>s]' with the place "
            "among the pilots made (1 = the first), several pilots separated by ';', e.g. '2:WP 3:40s'. The declaration is saved "
            "as the pilot's declaration page saves it (in time after the start point), and the pilot flies to the declared time.",
        )
        parser.add_argument("--remove", action="store_true", help="Only remove the pilots made for the task earlier.")
        parser.add_argument("--json", action="store_true", help="Print only a JSON object on stdout.")

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "tutorial_flights only runs in development (MODE=dev, so DEBUG is on): it makes fictional pilots and "
                "changes the access enforcement mode of its process. Nothing was changed."
            )
        try:
            spacing = parse_spacing(options["spacing_seconds"])
            result = tutorial_flights.add_flights(
                options["owner"],
                options["task"],
                contest_name=options["contest"],
                flights=options["flights"],
                seed=options["seed"],
                recipe=options["recipe"],
                remove_only=options["remove"],
                spacing=spacing,
                contestant_id=options["contestant"],
                wide_gate=options["wide_gate"],
                wide_metres=options["wide_metres"],
                paths=tutorial_flights.parse_paths(options["paths"]),
                skip_procedure_turns=tutorial_flights.parse_places(options["skip_procedure_turns"]),
                skip_gates=tutorial_flights.parse_skip_gates(options["skip_gates"]),
                reverse_gates=tutorial_flights.parse_places(options["reverse_gates"], "--reverse-gates"),
                declare_times=tutorial_flights.parse_declare_times(options["declare_times"]),
                fuel_endurance=tutorial_flights.parse_fuel_endurance(options["fuel_endurance"]),
                declare_sequence=options["declare_sequence"],
                targets=[name.strip() for name in (options["targets"] or "").split(",") if name.strip()],
            )
        except SeedError as error:  # FlightsError is one
            raise CommandError(str(error)) from error
        if options["json"]:
            self.stdout.write(json.dumps(result.as_dict(), indent=2))
        else:
            self.report(result)

    def report(self, result: tutorial_flights.FlightsResult):
        write = self.stdout.write
        task = result.task
        write(f"Owner: {result.owner}")
        for item in result.removed:
            write(f"Removed: {item}")
        for note in result.notes:
            write(f"Note: {note}")
        write(f"Task: {task.name!r}, id {task.pk}, in {task.contest.name!r}, id {task.contest_id}")
        if not result.flights:
            write(f"Finished in {result.seconds:.1f} s.")
            return
        write(f"Live map: {result.live_map_path}")
        write(f"Replay: {result.replay_path}   (add &speed=8 for a faster replay, &contestant=<id> for one flight)")
        if result.busy:
            write(
                f"Busy from {result.busy['start']} to {result.busy['end']} ({result.busy['seconds']} s with "
                f"{result.busy['airborne']} of {result.busy['pilots']} pilots airborne): {result.replay_path_busy}"
            )
        else:
            write("Busy window: none (the first pilot has landed before most of the others have taken off)")
        write(f"Flights on {result.flight_day}, recipe {result.recipe}:")
        for flight in result.flights:
            score = "not scored" if flight.score is None else f"{flight.score:g}"
            detail = f"  [{flight.role}: {', '.join(flight.deviations) or 'no errors'}]"
            write(
                f"  #{flight.number:<2} {flight.name:<22} {flight.registration:<14} {flight.air_speed:>5g} kt  take-off "
                f"{flight.takeoff_time:%H:%M}Z  score {score:>7}  ({flight.positions} positions){detail}"
            )
        write(f"Scoring took {result.scoring_seconds:.1f} s. Finished in {result.seconds:.1f} s.")
