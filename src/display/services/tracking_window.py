"""
When a flight's tracking window opens and closes, worked out the same way wherever a flight is made (the scheduler, Quick
Add, a pilot booking a flight).

The window opens a lead time before take-off, so the tracker is on and positions are in before the aircraft moves. It closes
a margin after the planned landing. The calculator keeps scoring until ``finished_by_time`` and then stops, so a flight that
is still airborne at that moment is cut off: the margin is the allowance for a flight that runs late, and must not be taken
out because the landing itself is already in the planned duration (the route's duration includes the task's "minutes to
landing"; do not add that again).

Both times are whole seconds, as every flight's times are (the scheduler's, the contestant form's): a planned landing worked out
from gate times or a fractional flight time carries fractional seconds, and a stored time with them is not the one the
contestant form sends back (seconds only), so a later save would take it for a time the organiser typed. The start is cut
down to the second and the finish rounded up, so the window only ever grows by the rounding and no position is lost.
"""

import datetime
from typing import Optional

# Where nothing else says (the scheduler's form has its own lead time, with this as its default).
DEFAULT_TRACKER_LEAD_MINUTES = 15
# After the planned landing. The calculator also ends a flight early, once it has passed a gate and landed.
FINISH_MARGIN_MINUTES = 5


def tracker_start_time(takeoff_time: datetime.datetime, lead_minutes: Optional[float] = None) -> datetime.datetime:
    lead = DEFAULT_TRACKER_LEAD_MINUTES if lead_minutes is None else lead_minutes
    return whole_seconds(takeoff_time - datetime.timedelta(minutes=lead))


def finished_by_time(planned_landing: datetime.datetime) -> datetime.datetime:
    return whole_seconds_up(planned_landing + datetime.timedelta(minutes=FINISH_MARGIN_MINUTES))


def whole_seconds(moment: datetime.datetime) -> datetime.datetime:
    """The moment cut down to the second: how a take-off or a tracker start is stored."""
    return moment.replace(microsecond=0)


def whole_seconds_up(moment: datetime.datetime) -> datetime.datetime:
    """The moment rounded up to the second: how a finish is stored, so the tracking window never closes early."""
    floored = moment.replace(microsecond=0)
    return floored if floored == moment else floored + datetime.timedelta(seconds=1)
