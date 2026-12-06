"""
Notices when one of position_processor.py's background child processes has died.

Without this the tracker-processor pod stays "healthy" (its liveness only reflects the Traccar
websocket and the initial processor's heartbeat) with, say, the outward traffic feed silently gone
for days. A dead child makes liveness fail, which makes Kubernetes restart the pod: a restart gives
clean state and is the mechanism this pod already uses for every other unhealthy condition.

Only children that are expected to run forever are registered. A child that may legitimately exit
(the calculator pool scaler when scaling is disabled) is simply never started, so it is never
registered; the per-contestant calculator processes in position_processor_process.py finish on
purpose and are not supervised.
"""

import logging
import os
from multiprocessing import Process
from typing import Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

RESTART_ENV = "PROCESSOR_RESTART_ON_DEAD_CHILD"

# name -> process, for every long-running child that has been started.
children: Dict[str, Process] = {}
_reported: Set[str] = set()


def restart_on_dead_child_enabled() -> bool:
    return os.environ.get(RESTART_ENV, "1").strip().lower() not in ("0", "false", "no", "off", "")


def start_child(name: str, process: Process) -> Process:
    """Start the process and remember it so a later death is noticed."""
    process.start()
    children[name] = process
    return process


def dead_children(processes: Dict[str, Process]) -> List[Tuple[str, Optional[int]]]:
    """(name, exitcode) of every started process that is no longer alive. Never started ones are ignored."""
    dead = []
    for name, process in processes.items():
        if process.pid is None:  # not started yet
            continue
        if not process.is_alive():
            dead.append((name, process.exitcode))
    return dead


def children_healthy(processes: Optional[Dict[str, Process]] = None) -> bool:
    """
    False once a child has died (and stays False: a dead child never comes back, only a pod restart
    helps). Each death is logged once, so Sentry gets one event rather than one per tick. When the
    switch PROCESSOR_RESTART_ON_DEAD_CHILD is off the death is only logged (as a warning) and the
    pod stays healthy.
    """
    processes = children if processes is None else processes
    dead = dead_children(processes)
    enabled = restart_on_dead_child_enabled()
    for name, exitcode in dead:
        if name in _reported:
            continue
        _reported.add(name)
        if enabled:
            logger.error(
                f"Background process {name} has died (exit code {exitcode}), setting liveness to false to force a restart"
            )
        else:
            logger.warning(
                f"Background process {name} has died (exit code {exitcode}); {RESTART_ENV} is off so the pod is not restarted"
            )
    return not (dead and enabled)
