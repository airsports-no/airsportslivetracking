import os, sys, time, datetime, random
sys.path.insert(0, "/workspace/.claude/worktrees/agent-a3431b835efb5922c/src")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "live_tracking_map.settings")
import django
django.setup()
from display.contestant_scheduling.contestant_scheduler import TeamDefinition, Solver


def make(n, seed=0, shared=0.3, current=None):
    r = random.Random(seed)
    teams = []
    for i in range(n):
        ac = f"ac{r.randrange(max(1, int(n * (1 - shared))))}"
        m1 = r.randrange(int(n * 1.5))
        m2 = n * 2 + i
        teams.append(TeamDefinition(i, r.choice([60, 70, 80, 90, 100]), f"t{i}", "traccar", ac, m1, m2, False, None,
                                    air_speed=r.choice([70, 80, 90, 100]),
                                    hint_start_time=None if current is None else current.get(i)))
    return teams


now = datetime.datetime(2026, 1, 1, 10, tzinfo=datetime.timezone.utc)
n = int(sys.argv[1])
s = Solver(now, make(n), 5, 2, 30, 15, 15, 15)
res = s.schedule_teams()
first = {x.pk: x.start_slot for x in res}
l1 = max(x.start_slot + x.flight_time for x in res)
cur = {pk: now + datetime.timedelta(minutes=sl) for pk, sl in first.items()}
s2 = Solver(now, make(n, current=cur), 5, 2, 30, 15, 15, 15)
res = s2.schedule_teams()
l2 = max(x.start_slot + x.flight_time for x in res)
moved = sum(1 for x in res if first[x.pk] != x.start_slot)
print("first length", l1, "rerun length", l2, "phase1 of rerun", s2.objective_value, "moved", moved, flush=True)
