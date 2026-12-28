"""
Development only: make the flight order of one contestant of a tutorial task in this command's own process.

The site makes a flight order on the Celery worker (`display.tasks.generate_and_maybe_notify_flight_order`). A development
worker keeps the code it was started with: its main process imports the site once and every task process is forked from
it, so after a change to the flight order code (2026-12-27: flight orders for routes without a route path, #908) the worker
goes on making the old flight order, or failing, until the container is restarted. This runs the same task function here,
with the code on disk, and stores the result where the site keeps it (the contestant's e-mail map link and the task's
flight order status), so the tool's `flightOrder()` finds it complete and the download address serves it. Nothing is
e-mailed. Only for a task of the tutorial account (`--owner`), and only in development.
"""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("--owner", required=True, help="E-mail address of the tutorial account.")
        parser.add_argument("--contestant", required=True, type=int, help="Id of the contestant.")
        parser.add_argument("--json", action="store_true", help="Print only a JSON object on stdout.")

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("tutorial_flight_order only runs in development (MODE=dev). Nothing was changed.")
        from guardian.shortcuts import get_objects_for_user

        from display.models import Contestant, MyUser, NavigationTask
        from display.tasks import generate_and_maybe_notify_flight_order

        owner = MyUser.objects.filter(email__iexact=options["owner"].strip()).first()
        if owner is None:
            raise CommandError(f"There is no user {options['owner']!r}.")
        contestant = Contestant.objects.filter(pk=options["contestant"]).select_related("navigation_task").first()
        if contestant is None:
            raise CommandError(f"There is no contestant {options['contestant']}.")
        own_tasks = get_objects_for_user(
            owner,
            "display.change_contest",
            klass=contestant.navigation_task.contest.__class__,
            accept_global_perms=False,
        )
        if not own_tasks.filter(pk=contestant.navigation_task.contest_id).exists():
            raise CommandError(f"The contestant's contest is not one {owner.email} may change. Nothing was changed.")
        task: NavigationTask = contestant.navigation_task
        # The task function itself, called here rather than queued: it records the status and stores the PDF as on the worker
        generate_and_maybe_notify_flight_order(contestant.pk, "", "", False)
        stored = contestant.emailmaplink_set.order_by("-pk").first()
        if stored is None:
            raise CommandError("The flight order was not stored (see the log above).")
        result = {
            "task": task.pk,
            "contestant": contestant.pk,
            "bytes": len(stored.orders),
            "path": f"/display/navigationtask/{task.pk}/downloadflightorders/?contestant_pks={contestant.pk}",
        }
        if options["json"]:
            self.stdout.write(json.dumps(result))
        else:
            self.stdout.write(
                f"Flight order of contestant {contestant.pk} made: {result['bytes']} bytes, {result['path']}"
            )
