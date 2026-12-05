import math

import requests
from django.core.management.base import BaseCommand, CommandError

from display.models import Contestant
from display.services.synthetic_flight import LateralOffset, MissGate, SkipGate, TimeOffset
from display.services.synthetic_flight_choices import (
    SyntheticFlightError,
    contestant_has_track,
    positions_to_gpx,
    score_flight,
    synthetic_flight_for,
)

HELP = """Make a synthetic flight for a contestant of any navigation task, write it as a GPX file and, if asked, score it.

The flight is chosen from the contestant's task type and is the flight a perfect pilot would fly: every gate at its
expected time at the contestant's air speed (wind is not taken into account). What is flown depends on the task:

  Gate-timed tasks (precision, ANR, Air Sports Race, Air Sports Challenge, CIMA 2.A1, 2.A2, 2.A4, 2.A5, 2.A8, and a task
    without a task type): every gate of the route at its expected time. 2.A1 and 2.A2 are not scored without the
    times the crew predicted: with none, the scheduled times are declared.
  Contract navigation (2.A3): with no declaration, two or three random catalogue turn points are declared, before and
    after MP, ordered for the shortest path, with the period T from the path and the air speed. An existing
    declaration is flown as it is.
  Turnpoint hunt (2.A6) and limited fuel hunt (2.B2): with no declaration, the times of the three compulsory points
    and (2.A6) a sequence with two or three random free targets are declared; the targets are placed between the
    compulsory points where they add least to the path.
  Circle (2.A7): the circle of --radius (default 500 m, kept within the scorecard's radius limits) to --direction
    (default left) over the route's start, centre and exit markers, at constant altitude.
  Duration (2.B3): --airborne-minutes between take-off and landing (default: 10, or less if the scorecard's maximum
    task duration is shorter). The flight crosses the route's take-off and landing gates if it has them, and lands in
    the landing area.
  Poker run: through every gate of the route in route order (a card is given at every gate the aircraft gets within
    the gate's radius of).
  Landing: --rounds approaches to the landing gate (default 1); every crossing counts.

A declaration is only ever created when the contestant has none; --redeclare replaces an existing one. The same --seed
gives the same flight and declaration. What was chosen is printed.

Deviations from the perfect flight (gate-timed, contract and hunt tasks only; GATE is the name of a gate of the flight,
and an unknown name lists the valid ones):
  --late GATE=SECONDS   cross the gate that many seconds late (negative: early)
  --miss GATE           pass the gate outside the end of its gate line
  --skip GATE           fly past without visiting the gate
  --offset GATE=METRES  cross the gate that many metres to the right of its centre (negative: left)

--output PATH writes the GPX file (default synthetic_<contestant_pk>.gpx in the current directory). The file is accepted
unchanged by the upload of a GPX track for a contestant.

--score also scores the flight for the contestant, in this process, through the code of the GPX upload (it does not go
through Celery). That REPLACES the contestant's existing track, scores and playing cards, and they are NOT restored if
the scoring fails (as with an uploaded GPX file); what can be checked beforehand is checked before anything is
replaced. When the contestant already has a track the command asks for confirmation, or give --yes. The upload also
shortens the contestant's finished-by time to now if it is in the future, as the upload does.
"""


def _split(value: str, option: str) -> tuple[str, str]:
    name, separator, amount = value.partition("=")
    if not separator or not name or not amount:
        raise CommandError(f"{option} needs GATE=NUMBER, got {value!r}.")
    return name, amount


def _number(text: str, option: str) -> float:
    try:
        number = float(text)
    except ValueError:
        raise CommandError(f"{option} needs a number, got {text!r}.") from None
    if not math.isfinite(number):
        raise CommandError(f"{option} needs a finite number, got {text!r}.")
    return number


class Command(BaseCommand):
    help = HELP

    def create_parser(self, *args, **kwargs):
        from argparse import RawDescriptionHelpFormatter

        parser = super().create_parser(*args, **kwargs)
        parser.formatter_class = RawDescriptionHelpFormatter
        return parser

    def add_arguments(self, parser):
        parser.add_argument("contestant_pk", type=int, help="Primary key of the contestant to make the flight for.")
        parser.add_argument(
            "--output", metavar="PATH", help="Where to write the GPX file (default synthetic_<pk>.gpx)."
        )
        parser.add_argument(
            "--score",
            action="store_true",
            help="Also score the flight for the contestant (replaces its track and score, not restored if scoring fails).",
        )
        parser.add_argument("--yes", action="store_true", help="Do not ask before --score replaces an existing track.")
        parser.add_argument("--seed", type=int, help="Seed of the random choices: the same seed gives the same flight.")
        parser.add_argument("--redeclare", action="store_true", help="Replace an existing declaration with a new one.")
        parser.add_argument("--radius", type=float, metavar="M", help="Circle (2.A7): radius in metres (default 500).")
        parser.add_argument(
            "--direction", choices=("left", "right"), default="left", help="Circle (2.A7): turn direction."
        )
        parser.add_argument("--airborne-minutes", type=float, metavar="N", help="Duration (2.B3): minutes airborne.")
        parser.add_argument(
            "--rounds", type=int, default=1, metavar="N", help="Landing task: number of approaches (default 1)."
        )
        parser.add_argument(
            "--late", action="append", default=[], metavar="GATE=SECONDS", help="Cross GATE late (negative: early)."
        )
        parser.add_argument(
            "--miss", action="append", default=[], metavar="GATE", help="Miss GATE, passing outside its gate line."
        )
        parser.add_argument("--skip", action="append", default=[], metavar="GATE", help="Skip GATE altogether.")
        parser.add_argument(
            "--offset",
            action="append",
            default=[],
            metavar="GATE=METRES",
            help="Cross GATE to the right of its centre.",
        )

    def handle(self, *args, **options):
        try:
            contestant = Contestant.objects.get(pk=options["contestant_pk"])
        except Contestant.DoesNotExist:
            raise CommandError(f"There is no contestant {options['contestant_pk']}.") from None
        deviations = []
        for value in options["late"]:
            name, amount = _split(value, "--late")
            deviations.append(TimeOffset(name, _number(amount, "--late")))
        for name in options["miss"]:
            deviations.append(MissGate(name))
        for name in options["skip"]:
            deviations.append(SkipGate(name))
        for value in options["offset"]:
            name, amount = _split(value, "--offset")
            deviations.append(LateralOffset(name, _number(amount, "--offset")))
        try:
            flight = synthetic_flight_for(
                contestant,
                seed=options["seed"],
                deviations=deviations,
                redeclare=options["redeclare"],
                radius_m=options["radius"],
                direction=options["direction"],
                airborne_minutes=options["airborne_minutes"],
                rounds=options["rounds"],
            )
        except SyntheticFlightError as error:
            raise CommandError(str(error)) from error
        path = options["output"] or f"synthetic_{contestant.pk}.gpx"
        with open(path, "w", encoding="utf-8") as output:
            output.write(positions_to_gpx(flight.positions))
        for line in flight.lines():
            self.stdout.write(line)
        self.stdout.write(
            f"Wrote {len(flight.positions)} positions from {flight.positions[0].time:%Y-%m-%d %H:%M:%S} to "
            f"{flight.positions[-1].time:%H:%M:%S} UTC to {path}"
        )
        if options["score"]:
            self._score(contestant, flight, options)

    def _score(self, contestant, flight, options):
        if contestant_has_track(contestant) and not options["yes"]:
            self.stdout.write(
                f"Contestant {contestant.pk} already has a track. Scoring REPLACES the track, scores and cards, "
                "and they are not restored if the scoring fails."
            )
            try:
                answer = input("Replace it? [y/N] ").strip().lower()
            except EOFError:  # nobody to ask (a script, a closed stdin): that is a no
                answer = ""
            if answer not in ("y", "yes"):
                raise CommandError("Not scored: the existing track was kept. Use --yes to replace it without asking.")
        try:
            result = score_flight(contestant, flight.positions)
        except SyntheticFlightError as error:
            raise CommandError(str(error)) from error
        except requests.RequestException as error:
            raise CommandError(
                f"The tracking server (Traccar) could not be reached, so the flight was not scored: {error}"
            ) from error
        except Exception as error:
            if "Failed authenticating session" not in str(error):
                raise
            raise CommandError(
                "The tracking server (Traccar) refused the login (check TRACCAR_USERNAME and TRACCAR_PASSWORD of "
                f"this environment), so the flight was not scored: {error}"
            ) from error
        self.stdout.write(f"Scored: the contestant's score is now {result['score']}.")
