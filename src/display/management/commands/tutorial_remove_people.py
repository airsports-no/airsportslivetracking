import json
from dataclasses import dataclass, field

from django.conf import settings
from django.core.management import BaseCommand, CommandError
from django.db import transaction
from django.db.models import ProtectedError, Q

from display.models import Aeroplane, Club, Contestant, ContestTeam, Crew, MyUser, Person, Team

FICTIONAL_DOMAIN = "demo.invalid"


@dataclass
class RemovalResult:
    removed: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"removed": self.removed, "kept": self.kept}


def _team_in_use(team: Team) -> bool:
    return ContestTeam.objects.filter(team=team).exists() or Contestant.objects.filter(team=team).exists()


def _delete(instance, label: str, result: RemovalResult) -> bool:
    """Deletes one row in its own savepoint; a row something else still protects is kept and reported."""
    try:
        with transaction.atomic():
            instance.delete()
    except ProtectedError:
        result.kept.append(f"{label} (still used)")
        return False
    result.removed.append(label)
    return True


def remove_people(emails: list[str], aeroplanes: list[str], clubs: list[str]) -> RemovalResult:
    """
    Removes what a tutorial video made through the site's team form: the people with exactly these fictional e-mail
    addresses, the teams and crews they are in, and the aeroplanes and clubs with exactly these names, but only where
    nothing is using them any more (a team still registered in a contest or flown on a task, an aeroplane or a club
    still on a team). A person that has an account is never removed. Anything else is never touched.
    """
    result = RemovalResult()
    for email in emails:
        email = email.strip().lower()
        if not email.endswith("@" + FICTIONAL_DOMAIN):
            raise CommandError(f"{email!r} is not a @{FICTIONAL_DOMAIN} address: nothing was removed.")
    for email in emails:
        email = email.strip().lower()
        person = Person.objects.filter(email__iexact=email).first()
        if person is None:
            continue
        if MyUser.objects.filter(email__iexact=email).exists():
            result.kept.append(f"{person} <{email}> (has an account)")
            continue
        teams = list(Team.objects.filter(Q(crew__member1=person) | Q(crew__member2=person)))
        if any(_team_in_use(team) for team in teams):
            result.kept.append(f"{person} <{email}> (their team is still in a contest)")
            continue
        for team in teams:
            _delete(team, f"team {team}", result)
        for crew in Crew.objects.filter(Q(member1=person) | Q(member2=person)):
            _delete(crew, f"crew {crew}", result)
        _delete(person, f"person {person} <{email}>", result)
    for registration in aeroplanes:
        aeroplane = Aeroplane.objects.filter(registration=registration).first()
        if aeroplane is None:
            continue
        # Teams that fly this exact fictional aeroplane (a pilot who registered themselves with it) go with it, when unused
        for team in Team.objects.filter(aeroplane=aeroplane):
            if _team_in_use(team):
                continue
            crew = team.crew
            if _delete(team, f"team {team}", result) and not Team.objects.filter(crew=crew).exists():
                _delete(crew, f"crew {crew}", result)
        if Team.objects.filter(aeroplane=aeroplane).exists():
            result.kept.append(f"aeroplane {registration} (on a team)")
            continue
        _delete(aeroplane, f"aeroplane {registration}", result)
    for name in clubs:
        club = Club.objects.filter(name=name).first()
        if club is None:
            continue
        if Team.objects.filter(club=club).exists():
            result.kept.append(f"club {name} (on a team)")
            continue
        _delete(club, f"club {name}", result)
    return result


class Command(BaseCommand):
    help = (
        "Development only. Removes the fictional people, aeroplanes and clubs a tutorial video made through the team form, "
        "named exactly, and only when nothing uses them any more. Run it after the tutorial's contest is deleted."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--email",
            action="append",
            default=[],
            help=f"A person's e-mail address (must end in @{FICTIONAL_DOMAIN}); repeat for more.",
        )
        parser.add_argument(
            "--aeroplane", action="append", default=[], help="An aeroplane registration, exactly; repeat for more."
        )
        parser.add_argument("--club", action="append", default=[], help="A club name, exactly; repeat for more.")
        parser.add_argument("--json", action="store_true", help="Print only a JSON object on stdout.")

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "tutorial_remove_people only runs in development (MODE=dev, so DEBUG is on). Nothing was removed."
            )
        result = remove_people(options["email"], options["aeroplane"], options["club"])
        if options["json"]:
            self.stdout.write(json.dumps(result.as_dict(), indent=2))
            return
        for item in result.removed:
            self.stdout.write(f"Removed: {item}")
        for item in result.kept:
            self.stdout.write(f"Kept: {item}")
