"""Unit tests for the core thermostat logic. Run: python3 -m unittest -v"""

import json
import unittest

from thermostat.core.controller import ControlOutput, Controller, ControllerConfig
from thermostat.core.pid import Pid
from thermostat.core.settings import (MAX_SETPOINT_F, Hold, Mode, decode, default_settings,
                                      encode)
from thermostat.core.setpoints import SetpointManager
from thermostat.core.status import format_status
from thermostat.core.temp_filter import TempFilter


class PidTests(unittest.TestCase):
    def test_output_is_proportional_and_clamped(self):
        pid = Pid(10, 0, 0)
        self.assertAlmostEqual(pid.update(2.0, 1.0), 20.0)
        self.assertEqual(pid.update(50.0, 1.0), 100.0)

    def test_integral_stops_while_saturated(self):
        pid = Pid(50, 1, 0)
        for _ in range(100):
            pid.update(5.0, 1.0)
        self.assertEqual(pid.integral, 0.0)


class TempFilterTests(unittest.TestCase):
    def test_smooths_readings(self):
        f = TempFilter()
        f.update(70.0)
        f.update(72.0)
        self.assertTrue(70.0 < f.value < 72.0)

    def test_three_failed_reads_cause_fault(self):
        f = TempFilter()
        f.update(70.0)
        f.update(None)
        f.update(None)
        self.assertFalse(f.faulted)
        f.update(None)
        self.assertTrue(f.faulted)


class SettingsTests(unittest.TestCase):
    def test_save_and_load_round_trip(self):
        s = default_settings().with_changes(mode=Mode.COOL, hold=Hold(1, 65.0, 78.0))
        self.assertEqual(decode(encode(s)), s)

    def test_tampered_file_is_rejected(self):
        document = json.loads(encode(default_settings()))
        document["settings"]["periods"][1]["heat_f"] = 70.0
        self.assertIsNone(decode(json.dumps(document)))


class SetpointTests(unittest.TestCase):
    def manager(self, mode=Mode.HEAT):
        m = SetpointManager(default_settings().with_changes(mode=mode))
        m.tick(12 * 60)  # noon, Day period: heat 64, cool 80
        return m

    def test_schedule_sets_setpoint(self):
        self.assertEqual(self.manager().active_setpoint, 64.0)

    def test_hold_lasts_until_next_period(self):
        m = self.manager()
        m.adjust(2.0)
        self.assertEqual(m.active_setpoint, 66.0)
        m.tick(17 * 60)  # Evening starts
        self.assertFalse(m.hold_active)
        self.assertEqual(m.active_setpoint, 70.0)

    def test_setpoint_stays_within_limits(self):
        m = self.manager(Mode.COOL)
        for _ in range(50):
            m.adjust(1.0)
        self.assertEqual(m.cool_setpoint, MAX_SETPOINT_F)


class ControllerTests(unittest.TestCase):
    CONFIG = ControllerConfig(kp=20, ki=0, kd=0, min_on_s=10, min_off_s=20)

    def test_waits_minimum_off_time_before_starting(self):
        c = Controller(self.CONFIG, 0.0)
        self.assertTrue(c.update(Mode.HEAT, 60.0, True, 70.0, 1.0).waiting_min_off)
        out = c.update(Mode.HEAT, 60.0, True, 70.0, 20.0)
        self.assertTrue(out.heat)
        self.assertTrue(out.fan)

    def test_runs_minimum_on_time_before_stopping(self):
        c = Controller(self.CONFIG, 0.0)
        c.update(Mode.HEAT, 60.0, True, 70.0, 30.0)
        self.assertTrue(c.update(Mode.HEAT, 75.0, True, 70.0, 35.0).heat)
        self.assertFalse(c.update(Mode.HEAT, 75.0, True, 70.0, 40.0).heat)

    def test_sensor_fault_shuts_everything_off(self):
        c = Controller(self.CONFIG, 0.0)
        c.update(Mode.HEAT, 60.0, True, 70.0, 30.0)
        out = c.update(Mode.HEAT, None, False, 70.0, 31.0)
        self.assertFalse(out.heat or out.fan)
        self.assertTrue(out.sensor_fault)


class StatusTests(unittest.TestCase):
    def test_original_fields_come_first(self):
        out = ControlOutput(heat=True, demand=85.0)
        self.assertEqual(format_status(Mode.HEAT, 70.44, True, 72.0, out, True),
                         "heat,70.4,72,85,RUN,1,0\n")


if __name__ == "__main__":
    unittest.main()
