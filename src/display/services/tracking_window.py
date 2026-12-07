"""
When a flight's tracking window opens and closes, worked out the same way wherever a flight is made (the scheduler, Quick
Add, a pilot booking a flight).

The window opens a lead time before take-off, so the tracker is on and positions are in before the aircraft moves. It closes
a margin after the planned landing. The calculator keeps scoring until ``finished_by_time`` and then stops, so a flight that
is still airborne at that moment is cut off: the margin is the allowance for a flight that runs late, and must not be taken
out because the landing itself is already in the planned duration (the route's duration includes the task's "minutes to
landing"; do not add that again).
"""

import datetime
from typing import Optional

# Where nothing else says (the scheduler's form has its own lead time, with this as its default).
DEFAULT_TRACKER_LEAD_MINUTES = 15
# After the planned landing. The calculator also ends a flight early, once it has passed a gate and landed.
FINISH_MARGIN_MINUTES = 5


def tracker_start_time(takeoff_time: datetime.datetime, lead_minutes: Optional[float] = None) -> datetime.datetime:
    lead = DEFAULT_TRACKER_LEAD_MINUTES if lead_minutes is None else lead_minutes
    return takeoff_time - datetime.timedelta(minutes=lead)


def finished_by_time(planned_landing: datetime.datetime) -> datetime.datetime:
    return planned_landing + datetime.timedelta(minutes=FINISH_MARGIN_MINUTES)
