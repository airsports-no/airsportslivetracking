import subprocess
import sys
import textwrap
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1]


def test_startup_does_not_import_heavy_optional_libraries():
    """nvector (pulls in scipy.interpolate) and the kubernetes client cost ~100 MB per process and are not needed at start-up."""
    code = textwrap.dedent(
        """
        import os, sys
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "live_tracking_map.settings")
        import django
        django.setup()
        import live_tracking_map.celery, display.tasks, display.flight_order_and_maps.user_uploaded_mbtiles_publish
        loaded = [m for m in ("nvector", "kubernetes") if m in sys.modules]
        print("LOADED=" + ",".join(loaded))
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=SRC_DIR,
        env={**__import__("os").environ, "PYTHONPATH": str(SRC_DIR)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "LOADED=\n" in result.stdout + "\n", result.stdout
