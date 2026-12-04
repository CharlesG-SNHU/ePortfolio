"""Integration tests: the full main loop on test hardware with a test clock."""

import tempfile
import time
import unittest
from pathlib import Path

from thermostat.app import Thermostat
from thermostat.core.controller import ControllerConfig
from thermostat.core.settings import Mode
from thermostat.hal.base import ButtonEvent
from thermostat.hal.settings_store import SettingsStore
from thermostat.hal.watchdog import Watchdog

from .test_hardware import TestRoom, create_test_hardware

CONFIG = ControllerConfig(min_on_s=15, min_off_s=20)


class TestClock:
    def __init__(self) -> None:
        self.t = 1000.0
        self.minute = 12 * 60   # noon, Day period (heat 64)


class AppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "settings.json"
        self.clock = TestClock()

    def tearDown(self):
        self.tmp.cleanup()

    def start(self, room_temp=58.0):
        self.room = TestRoom(temp_f=room_temp)
        self.hw = create_test_hardware(self.room)
        self.app = Thermostat(self.hw, SettingsStore(self.path), CONFIG,
                              now=lambda: self.clock.t,
                              minute_of_day=lambda: self.clock.minute)
        return self.app

    def press(self, *events):
        for event in events:
            self.hw.events.put(event)

    def run_for(self, seconds):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.clock.t += 0.5
            self.room.step(0.5)
            self.app.step()

    def test_heats_room_to_setpoint(self):
        self.start()
        self.press(ButtonEvent.MODE)   # Heat
        self.run_for(3 * 3600)
        self.assertAlmostEqual(self.room.temp_f, 64.0, delta=1.5)

    def test_sensor_failure_turns_heat_off(self):
        self.start()
        self.press(ButtonEvent.MODE)
        self.run_for(30)
        self.assertTrue(self.room.heating)
        self.room.sensor_failed = True
        self.run_for(8)                # three failed reads, 2 s apart
        self.assertFalse(self.room.heating)
        self.assertEqual(self.hw.display.lines[1], "SENSOR FAULT")

    def test_settings_survive_restart(self):
        self.start()
        self.press(ButtonEvent.MODE, ButtonEvent.UP, ButtonEvent.UP)
        self.run_for(5)                # past the save delay
        restarted = self.start()
        self.assertEqual(restarted.setpoints.mode, Mode.HEAT)
        self.assertEqual(restarted.setpoints.active_setpoint, 66.0)

    def test_shutdown_turns_outputs_off(self):
        self.start()
        self.press(ButtonEvent.MODE)
        self.run_for(30)
        self.assertTrue(self.room.heating)
        self.app.shutdown()
        self.assertFalse(self.room.heating or self.room.fan)

    def test_watchdog_stops_hung_loop(self):
        events = []
        dog = Watchdog(0.2, on_timeout=lambda: events.append("off"),
                       exit_program=lambda code: events.append(code))
        dog.start()
        time.sleep(0.5)                # no kicks: the loop has hung
        self.assertEqual(events, ["off", 1])


if __name__ == "__main__":
    unittest.main()
