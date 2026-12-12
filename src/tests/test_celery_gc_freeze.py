from unittest import TestCase
from unittest.mock import patch

from celery.signals import worker_before_create_process

from live_tracking_map import celery as celery_module


class CeleryGcFreezeTest(TestCase):
    def test_freeze_is_connected_to_the_pre_fork_signal(self):
        # Unless CELERY_GC_FREEZE=0 or CELERY_BEAT_ONLY is set in the test environment
        if not celery_module.GC_FREEZE or celery_module.BEAT_ONLY:
            self.skipTest("gc freeze switched off")
        with patch("live_tracking_map.celery.gc") as gc_mock:
            worker_before_create_process.send(sender=self)
        gc_mock.freeze.assert_called_once()

    def test_collects_before_freezing(self):
        calls = []
        with patch("live_tracking_map.celery.gc") as gc_mock:
            gc_mock.collect.side_effect = lambda: calls.append("collect")
            gc_mock.freeze.side_effect = lambda: calls.append("freeze")
            celery_module.freeze_gc_before_fork()
        self.assertEqual(calls, ["collect", "freeze"])
