import datetime
import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from display.services import tutorial_seed

HELP = """Make the data the tutorial videos and the advertisement footage need, the same every time.

Development only (refuses unless the site runs with MODE=dev).

Makes two contests for an existing user (--owner), who gets the rights the creator of a contest has:

  "Starmoen Training Day": nearly empty, near Hamar/Starmoen, a few fictional teams registered, for tutorials that add tasks.
  "Starmoen Open": one legacy precision task on a route with SP, six turn points, two hidden
    gates and FP, and --flights fictional pilots (default 10) whose generated flights are scored by the real calculators
    in this process (no Celery worker, no Traccar needed). Their live map shows the field, a leaderboard with a spread
    of scores, and replays.

Running it again changes nothing. --reset first removes what an earlier run made for this owner (and only that: the
contests with this command's marker for the owner, and the persons demo-pilot-<owner id>-NN@demo.invalid /
tutorial-team-<owner id>-N@demo.invalid with their teams and aeroplanes LN-DM<id>-n / LN-TT<id>-n) and makes it again.
Each owner has a set of their own. Contest names are unique: when a name is taken by a contest this command did not make
for the owner, theirs is called "<name> (<e-mail>)"; when that is taken as well, nothing is changed. The names can be
chosen with --tutorial-contest-name and --demo-contest-name. --json prints only a JSON object (ids, names, live map and
replay paths, `busy_window` (the time in which most of the field is airborne together) and `replay_path_busy` (the replay
address that starts there), contestants with scores).

--spacing-seconds MIN[-MAX] sets the seconds between take-offs (default 3, 4 or 5 minutes; at least 5): close take-offs put most of
the field in the air together early in the replay. The pilots are given generated profile pictures.

The flights are made from --seed (see display/services/tutorial_seed.py for the recipe) and are placed in the past: on
--date (default today, Europe/Oslo) from 10:00, or the day before when they would not be over yet.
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
        parser.add_argument("--owner", required=True, help="E-mail address of an existing user, who owns the contests.")
        parser.add_argument("--reset", action="store_true", help="Remove what an earlier run made first, and make it again.")
        parser.add_argument("--flights", type=int, default=tutorial_seed.DEFAULT_FLIGHTS, help="Pilots in the demonstration task.")
        parser.add_argument("--seed", type=int, default=tutorial_seed.DEFAULT_SEED, help="Decides who flies how.")
        parser.add_argument(
            "--spacing-seconds",
            metavar="MIN[-MAX]",
            help="Seconds between one take-off and the next, a number or a range such as 30-60 (at least 5). Default: 3, 4 or 5 minutes.",
        )
        parser.add_argument("--tutorial-contest-name", default=tutorial_seed.TUTORIAL_CONTEST_NAME)
        parser.add_argument("--demo-contest-name", default=tutorial_seed.DEMO_CONTEST_NAME)
        parser.add_argument("--json", action="store_true", help="Print only a JSON object on stdout.")
        parser.add_argument("--date", help="YYYY-MM-DD, the day the contests are on (default today).")

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "seed_tutorial_data only runs in development (MODE=dev, so DEBUG is on): it makes fictional contests and "
                "changes the access enforcement mode of its process. Nothing was changed."
            )
        day = None
        if options["date"]:
            try:
                day = datetime.date.fromisoformat(options["date"])
            except ValueError:
                raise CommandError(f"--date must be YYYY-MM-DD, got {options['date']!r}.") from None
        try:
            result = tutorial_seed.seed(
                options["owner"], reset=options["reset"], flights=options["flights"], seed=options["seed"], day=day,
                tutorial_name=options["tutorial_contest_name"], demo_name=options["demo_contest_name"],
                spacing=tutorial_seed.parse_spacing(options["spacing_seconds"]),
            )
        except tutorial_seed.SeedError as error:
            raise CommandError(str(error)) from error
        if options["json"]:
            self.stdout.write(json.dumps(result.as_dict(), indent=2))
        else:
            self.report(result)

    def report(self, result: tutorial_seed.SeedResult):
        write = self.stdout.write
        write(f"Owner: {result.owner}")
        for item in result.removed:
            write(f"Removed: {item}")
        for item in result.actions:
            write(f"Done: {item}")
        for note in result.notes:
            write(f"Note: {note}")
        tutorial = result.tutorial_contest
        write(f"Tutorial contest: {tutorial.name!r}, id {tutorial.pk}, {tutorial.contestteam_set.count()} teams registered")
        if result.demo_task is not None:
            contest, task = result.demo_contest, result.demo_task
            write(f"Demonstration contest: {contest.name!r}, id {contest.pk}")
            write(f"Demonstration task: {task.name!r}, id {task.pk}, flights on {result.flight_day}")
            write(f"Live map: {result.live_map_path}")
            write(f"Replay: {result.replay_path}   (add &speed=8 for a faster replay, &contestant=<id> for one flight)")
            if result.busy:
                write(
                    f"Busy from {result.busy['start']} to {result.busy['end']} ({result.busy['seconds']} s with "
                    f"{result.busy['airborne']} of {result.busy['pilots']} pilots airborne): {result.replay_path_busy}"
                )
            ranked = sorted(
                result.flights,
                key=lambda flight: (flight.score is None, flight.score if task.scorecard.score_sorting_direction == "asc" else -(flight.score or 0)),
            )
            write("Contestants, best first:")
            for flight in ranked:
                score = "not scored" if flight.score is None else f"{flight.score:g}"
                detail = f"  [{flight.role}: {', '.join(flight.deviations) or 'no errors'}]" if flight.role else ""
                write(
                    f"  #{flight.number:<2} {flight.name:<22} {flight.registration:<7} {flight.air_speed:>5g} kt  take-off "
                    f"{flight.takeoff_time:%H:%M}Z  score {score:>7}  ({flight.positions} positions){detail}"
                )
            if result.scoring_seconds:
                write(f"Scoring took {result.scoring_seconds:.1f} s for {len(result.flights)} flights.")
        write(f"Finished in {result.seconds:.1f} s.")
