import ast
import inspect
import time
from unittest.mock import patch

from django.core.cache import cache

import position_processor
from display.utilities.calculator_running_utilities import (
    calculator_dispatch_pending,
    calculator_is_alive,
    calculator_is_terminated,
    is_calculator_running,
    is_dispatch_pending,
)
from display.utilities.calculator_termination_utilities import (
    cancel_termination_request,
    is_termination_requested,
    request_termination,
)
from position_processor_process import LAST_DEBUG_KEY

PK = 90_000_201
LAST_SEEN_KEY = f"last_seen_{PK}"
OTHER_PROCESS_KEY = f"test_position_processor_startup_other_{PK}"


def _cleanup():
    calculator_is_terminated(PK)
    cancel_termination_request(PK)
    cache.delete_many([f"CALCULATOR_DISPATCH_PENDING_{PK}", LAST_SEEN_KEY, OTHER_PROCESS_KEY])


def setup_function():
    _cleanup()


def teardown_function():
    _cleanup()


@patch("position_processor.connections")
def test_startup_keeps_calculator_state_and_other_entries(mock_connections):
    # A processor restart (deploy, Spot preemption) while calculators are running: their state must survive it, or
    # the pool scaler sees nothing running and shrinks the pool under them.
    calculator_is_alive(PK, 30)
    calculator_dispatch_pending(PK, 30)
    request_termination(PK)
    cache.set(LAST_SEEN_KEY, "2026-12-23T10:00:00Z")
    cache.set(OTHER_PROCESS_KEY, "kept")  # stands in for contest_list_version and every other process's entries

    position_processor.reset_startup_state()

    assert is_calculator_running(PK)
    assert is_dispatch_pending(PK)
    assert is_termination_requested(PK) is not None
    assert cache.get(LAST_SEEN_KEY) == "2026-12-23T10:00:00Z"
    assert cache.get(OTHER_PROCESS_KEY) == "kept"
    mock_connections.close_all.assert_called_once()


@patch("position_processor.connections")
def test_startup_resets_the_processor_heartbeat(mock_connections):
    cache.set(LAST_DEBUG_KEY, time.time() - 3600, 600)
    before = time.time()

    position_processor.reset_startup_state()

    assert cache.get(LAST_DEBUG_KEY) >= before


def test_processor_never_clears_the_whole_cache():
    tree = ast.parse(inspect.getsource(position_processor))
    clear_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "clear"
    ]
    assert clear_calls == []
