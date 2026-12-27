"""
Development only: stop the route list thumbnail of the tutorial account's routes from being drawn.

Saving a route queues `display.tasks.generate_editable_route_thumbnail`. For a route without a route path (2.A6 and 2.B2
turnpoint hunts, 2.A7 circle, 2.B3 duration) nothing is plotted, so the thumbnail's map has the whole world as its extent
and `ax.add_image(imagery, 11)` fetches the world's tiles at zoom 11: the task runs for as long as it is left and takes
gigabytes, and the Celery worker (one process) makes nothing else meanwhile, flight orders included (found 2026-12-27,
making task2.a6). A tutorial that saves such a route runs this straight afterwards, in a hidden part, so that the flight
order it generates later is made: the queued or running thumbnail task of each named route of the account is revoked (a
running one is killed: it does not stop on SIGTERM, and the worker starts a new process in its place). The route keeps no thumbnail; nothing else is touched.
"""

import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

THUMBNAIL_TASK = "display.tasks.generate_editable_route_thumbnail"


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("--owner", required=True, help="E-mail address of the tutorial account.")
        parser.add_argument("--route", action="append", default=[], help="Name of a route of the account (repeatable).")
        parser.add_argument(
            "--route-id", action="append", type=int, default=[], help="Id of a route, also one that no longer exists."
        )
        parser.add_argument("--json", action="store_true", help="Print only a JSON object on stdout.")

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("tutorial_skip_thumbnail only runs in development (MODE=dev). Nothing was changed.")
        from display.models import EditableRoute, MyUser
        from live_tracking_map.celery import app

        owner = MyUser.objects.filter(email__iexact=options["owner"].strip()).first()
        if owner is None:
            raise CommandError(f"There is no user {options['owner']!r}.")
        route_ids = set(options["route_id"])
        if options["route"]:
            from guardian.shortcuts import get_objects_for_user

            own = get_objects_for_user(
                owner, "display.change_editableroute", klass=EditableRoute, accept_global_perms=False
            )
            route_ids.update(own.filter(name__in=options["route"]).values_list("pk", flat=True))
        revoked = []
        inspector = app.control.inspect(timeout=2.0)
        for kind, terminate in (("active", True), ("reserved", False), ("scheduled", False)):
            listing = getattr(inspector, kind)() or {}
            for tasks in listing.values():
                for task in tasks:
                    request = task.get("request", task)
                    if request.get("name") != THUMBNAIL_TASK:
                        continue
                    args = request.get("args") or []
                    if not args or args[0] not in route_ids:
                        continue
                    # SIGKILL: the drawing does not stop on SIGTERM; the worker replaces the process it kills
                    app.control.revoke(request["id"], terminate=terminate, signal="SIGKILL")
                    revoked.append({"id": request["id"], "route_id": args[0], "state": kind})
        result = {"route_ids": sorted(route_ids), "revoked": revoked}
        if options["json"]:
            self.stdout.write(json.dumps(result))
        else:
            self.stdout.write(f"Routes {sorted(route_ids)}: revoked {len(revoked)} thumbnail task(s).")
