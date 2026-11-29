import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from display.services import tutorial_flights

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

Recipes (--recipe): clean (no errors, or a second or two), typical (timing errors of 3 to 9 seconds at three or four gates),
mixed (the default: from four flights a missed gate, from eight a wide turn, one in five clean, the rest typical).
--json prints only a JSON object (ids and names of the contest and the task, the live map path, the replay path, the contestants with
ids, scores and flight order download paths).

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
        parser.add_argument("--remove", action="store_true", help="Only remove the pilots made for the task earlier.")
        parser.add_argument("--json", action="store_true", help="Print only a JSON object on stdout.")

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "tutorial_flights only runs in development (MODE=dev, so DEBUG is on): it makes fictional pilots and "
                "changes the access enforcement mode of its process. Nothing was changed."
            )
        try:
            result = tutorial_flights.add_flights(
                options["owner"],
                options["task"],
                contest_name=options["contest"],
                flights=options["flights"],
                seed=options["seed"],
                recipe=options["recipe"],
                remove_only=options["remove"],
            )
        except tutorial_flights.FlightsError as error:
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
        write(f"Flights on {result.flight_day}, recipe {result.recipe}:")
        for flight in result.flights:
            score = "not scored" if flight.score is None else f"{flight.score:g}"
            detail = f"  [{flight.role}: {', '.join(flight.deviations) or 'no errors'}]"
            write(
                f"  #{flight.number:<2} {flight.name:<22} {flight.registration:<14} {flight.air_speed:>5g} kt  take-off "
                f"{flight.takeoff_time:%H:%M}Z  score {score:>7}  ({flight.positions} positions){detail}"
            )
        write(f"Scoring took {result.scoring_seconds:.1f} s. Finished in {result.seconds:.1f} s.")
