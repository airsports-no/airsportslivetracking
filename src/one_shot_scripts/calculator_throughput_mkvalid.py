# Give local clone contestants the same task-configuration state as prod contestant 16100 (valid, legacy payload).
import json
import os
import sys

sys.path.insert(0, os.environ.get("SRC", "/src"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "live_tracking_map.settings")
import django

django.setup()
from display.models import Contestant, ContestantTaskConfiguration
from display.services.contestant_task_compiler import ContestantTaskCompiler

nt = json.load(open(sys.argv[1]))
src = [c for c in nt["contestant_set"] if c["id"] == 16100][0]
for pk in map(int, sys.argv[2:]):
    c = Contestant.objects.get(pk=pk)
    if not hasattr(c, "contestanttaskconfiguration"):
        ContestantTaskCompiler(c).compile(force=True)
        c = Contestant.objects.get(pk=pk)
    ContestantTaskConfiguration.objects.filter(contestant=c).update(
        is_valid=True,
        validation_errors=[],
        compiled_effective_route_payload=src["compiled_effective_route_payload"],
        compiled_gate_times_payload=src["gate_times"],
    )
    print(pk, "valid")
