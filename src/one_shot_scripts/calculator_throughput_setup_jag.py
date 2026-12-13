"""Create a local clone of prod task 3582 (route geometry, airsportchallenge scorecard) plus N contestants.
Usage: python setup_jag.py <nt.json> <n_contestants>  -> prints JSON {contest, task, contestants:[...]}
Delete with: python setup_jag.py --delete <contest_pk>"""

import datetime
import json
import os
import sys

sys.path.insert(0, os.environ.get("SRC", "/src"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "live_tracking_map.settings")
import django

django.setup()
from django.db import transaction
from django.utils.dateparse import parse_datetime

from display.models import Contest, Contestant, NavigationTask, Route, Scorecard, Team
from display.utilities.task_types import AIR_SPORT_CHALLENGE_2025_SCORECARD
from display.waypoint import Waypoint

PREFIX = "[CALCPERF] "

if sys.argv[1] == "--delete":
    c = Contest.objects.get(pk=int(sys.argv[2]), name__startswith=PREFIX)
    for t in NavigationTask.objects.filter(contest=c):
        rid = t.route_id
        sc = t.scorecard
        t.delete()
        Route.objects.filter(pk=rid).delete()
        if sc and sc.pk and sc.name.startswith(PREFIX):  # already gone with the task (navigation_task_override)
            sc.delete()
    c.delete()
    print("deleted")
    sys.exit()

nt = json.load(open(sys.argv[1]))
n = int(sys.argv[2])
r = nt["route"]


def wp(d):
    w = Waypoint(d["name"])
    for k, v in d.items():
        try:
            setattr(w, k, v)
        except AttributeError:
            pass
    return w


# Everything that can be missing is checked before the first write, and the writes are one transaction.
teams = list(Team.objects.all()[:n])
if not teams:
    sys.exit("No teams in the database: create one first")
orig = (
    Scorecard.objects.filter(shortcut_name=AIR_SPORT_CHALLENGE_2025_SCORECARD).first()
    or Scorecard.objects.filter(name=AIR_SPORT_CHALLENGE_2025_SCORECARD).first()
)
if orig is None:
    sys.exit(f"No scorecard {AIR_SPORT_CHALLENGE_2025_SCORECARD!r} in the database")
src_c = next((c for c in nt["contestant_set"] if c["id"] == 16100), None)
if src_c is None:
    sys.exit("Contestant 16100 is not in the task file")

with transaction.atomic():
    route = Route.objects.create(
        name=PREFIX + r["name"],
        use_procedure_turns=r["use_procedure_turns"],
        rounded_corners=r["rounded_corners"],
        corridor_width=r["corridor_width"],
        waypoints=[wp(x) for x in r["waypoints"]],
        takeoff_gates=[wp(x) for x in r["takeoff_gates"]],
        landing_gates=[wp(x) for x in r["landing_gates"]],
        corridor_polygon=r["corridor_polygon"],
    )
    contest = Contest.objects.create(
        name=PREFIX + "jag",
        time_zone=nt["time_zone"],
        start_time=parse_datetime(nt["start_time"]),
        finish_time=parse_datetime(nt["finish_time"]),
        is_public=False,
        is_featured=False,
    )
    sc = orig.copy(PREFIX + str(datetime.datetime.now().timestamp()))
    sc.name = PREFIX + "asc"
    sc.save()
    task = NavigationTask.objects.create(
        name=PREFIX + "task",
        contest=contest,
        route=route,
        original_scorecard=orig,
        scorecard=sc,
        start_time=parse_datetime(nt["start_time"]),
        finish_time=parse_datetime(nt["finish_time"]),
        is_public=False,
        is_featured=False,
        minutes_to_starting_point=nt["minutes_to_starting_point"],
        minutes_to_landing=nt["minutes_to_landing"],
        display_secrets=nt["display_secrets"],
        calculation_delay_minutes=0,
    )
    sc.navigation_task_override = task
    sc.save()
    out = []
    for i in range(n):
        c = Contestant.objects.create(
            team=teams[i % len(teams)],
            navigation_task=task,
            adaptive_start=src_c["adaptive_start"],
            takeoff_time=parse_datetime(src_c["takeoff_time"]),
            minutes_to_starting_point=src_c["minutes_to_starting_point"],
            finished_by_time=parse_datetime(src_c["finished_by_time"]),
            air_speed=src_c["air_speed"],
            contestant_number=9000 + i,
            tracking_service="traccar",
            tracking_device="device",
            tracker_device_id=f"calcperf-{i}",
            tracker_start_time=parse_datetime(src_c["tracker_start_time"]),
            wind_speed=0,
            wind_direction=0,
        )
        out.append(c.pk)
print(json.dumps({"contest": contest.pk, "task": task.pk, "contestants": out, "waypoints": len(route.waypoints)}))
