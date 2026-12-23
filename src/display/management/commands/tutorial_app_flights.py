import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from display.services import tutorial_app_flights
from display.services.tutorial_seed import SeedError

HELP = """Give the tutorial account's own profile flights in a contest of its own, for filming the mobile app.

Development only (refuses unless the site runs with MODE=dev).

The fictional pilots of tutorial_seed_data and tutorial_flights are other people: the account the app is signed in as has no flights
of its own, so the app's screens are empty. This makes --past flights over (generated and scored by the real calculators in this
process, like tutorial_flights) for the account in the contest "Starmoen Club Day" (made on the first run, with a task of the same kind and
route as the demonstration contest's, recognised as the command's own by the same marker as the other seeded contests, so that
seed_tutorial_data --reset removes it) and, with --ahead-minutes, one
that takes off that many minutes from now: further than ten minutes away it is an upcoming flight, ten or less and the tracker
window is open (the flight is on: the app can track it). --gpx writes the GPX file of that flight, whose times are the flight's own,
to play into an emulator (the flight is not scored, so the live calculators can). The task gets "show live score in the app" switched on.

Running it again replaces what it made for the task earlier (teams with the aeroplane LN-TA<owner id>-<task id>-n); the account
is never changed. Earlier versions put the flights into the demonstration contest "Starmoen Open": every run removes the account's
own flights from there (and says so), and nothing else in it. --task (and --contest) name a task of another contest the account
manages instead of the account's own contest (never one of the demonstration contest). --remove only removes. --json prints
only a JSON object.

--open-club-flight does something else: it makes (or renews) the small club contest "Starmoen Flying Club" with a task named for the day ("Sunday
morning navigation") that is open for registration today, so that the app's "Register today" list has a flight the account can book (the account owns
the contest, which is enough to register in it, and has its team there with an aeroplane and the club; nothing is booked for it) and a few fictional
club pilots have flights ahead. With --as-pilot the account is an ordinary pilot of that club instead of its organiser: the contest and task are public
and the account keeps no right of an organiser in the contest, so that its pages show what a pilot sees (without the flag the contest is private and the account
manages it, as before). Every run removes the flights in that contest first and moves the window to the clock; with --remove it removes the
contest and the club pilots. Same marker, so seed_tutorial_data --reset removes it too. Nothing is e-mailed in development: see the notes of the command.

--task-type contract_navigation (with --open-club-flight) makes the club's task a contract navigation task (2.A3, "Saturday morning contract navigation") on a
route of SP, MP, FP and five free catalogue turn points instead of the precision task: booking it continues to the pilot's declaration page. A run
with the other value (the default, precision) puts the precision task back.

Example: python manage.py tutorial_app_flights --owner tutorials@demo.invalid --past 1 --ahead-minutes 20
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
        parser.add_argument("--owner", required=True, help="E-mail address of the account (it must manage the contest).")
        parser.add_argument("--task", help="Name of a navigation task of another contest (default: the account's own contest).")
        parser.add_argument("--contest", help="Name of the contest, when several contests have a task of that name.")
        parser.add_argument("--past", type=int, default=1, help="Flights that are over and scored (0 to 5, default 1).")
        parser.add_argument("--ahead-minutes", type=float, help="One more flight that takes off this many minutes from now.")
        parser.add_argument("--gpx", metavar="PATH", help="Write the GPX file of the flight that is ahead here.")
        parser.add_argument("--open-club-flight", action="store_true", help="Make (or renew) the club flight open for registration today.")
        parser.add_argument("--as-pilot", action="store_true", help="With --open-club-flight: the account is an ordinary pilot of the public club, not its organiser.")
        parser.add_argument(
            "--task-type",
            choices=tutorial_app_flights.TASK_TYPES,
            default=tutorial_app_flights.TASK_PRECISION,
            help="With --open-club-flight: the kind of task the club flies (default precision; contract_navigation is 2.A3, which asks for a declaration).",
        )
        parser.add_argument("--seed", type=int, default=7)
        parser.add_argument("--remove", action="store_true", help="Only remove what was made earlier.")
        parser.add_argument("--json", action="store_true", help="Print only a JSON object on stdout.")

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "tutorial_app_flights only runs in development (MODE=dev, so DEBUG is on): it makes flights and changes the "
                "access enforcement mode of its process. Nothing was changed."
            )
        if options["open_club_flight"]:
            try:
                club = tutorial_app_flights.open_club_flight(
                    options["owner"], remove_only=options["remove"], as_pilot=options["as_pilot"], task_type=options["task_type"]
                )
            except SeedError as error:
                raise CommandError(str(error)) from error
            if options["json"]:
                self.stdout.write(json.dumps(club.as_dict(), indent=2))
            elif club.removed:
                self.stdout.write("Removed the club contest and its pilots")
            else:
                self.stdout.write(f"Task {club.task_name!r} (id {club.task_id}) in {club.contest_name!r} (id {club.contest_id}), open until {club.window_end:%H:%M}Z")
                for pilot in club.pilots:
                    self.stdout.write(f"  club pilot {pilot}")
            return
        try:
            result = tutorial_app_flights.add_account_flights(
                options["owner"],
                options["task"],
                contest_name=options["contest"],
                past=options["past"],
                ahead_minutes=options["ahead_minutes"],
                gpx_path=options["gpx"],
                seed=options["seed"],
                remove_only=options["remove"],
            )
        except SeedError as error:  # FlightsError is one
            raise CommandError(str(error)) from error
        if options["json"]:
            self.stdout.write(json.dumps(result.as_dict(), indent=2))
            return
        if result.removed_from_demonstration:
            self.stdout.write(
                f"Removed {result.removed_from_demonstration} flight(s) of the account from the demonstration contest "
                "(where earlier versions put them)"
            )
        if not result.task_id:
            return
        self.stdout.write(f"Task {result.task_name!r} (id {result.task_id}) in {result.contest_name!r} (id {result.contest_id})")
        if result.removed:
            self.stdout.write(f"Removed {result.removed} earlier flight(s) of the account")
        for flight in result.flights:
            score = "" if flight.score is None else f", score {flight.score:g}"
            self.stdout.write(
                f"  #{flight.number} {flight.kind}: take-off {flight.takeoff_time:%H:%M}Z (tracker {flight.tracker_start_time:%H:%M}Z, "
                f"finished by {flight.finished_by_time:%H:%M}Z){score}"
                + (f", GPX {flight.gpx_path}" if flight.gpx_path else "")
            )
