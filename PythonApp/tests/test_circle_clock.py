import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from navapp.circle import CircleManager

class CircleClockTests(unittest.TestCase):
    def test_kivy_interval_argument_runs_idle_poll(self):
        manager=SimpleNamespace(closed=False,clock=lambda:20,last_retry=0,
                                retry_outbox=Mock(),active_circle=None)
        CircleManager.poll(manager,5.0)
        manager.retry_outbox.assert_called_once_with()
        self.assertEqual(manager.last_retry,20)
