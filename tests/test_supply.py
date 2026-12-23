# =============================================================================
# SYNWAVE - tests/test_supply.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# CERN-OHL-S-2.0 - see LICENSE
# =============================================================================
"""The DC input window and the supervision of the amplifier supply, on the invented example values."""
import json
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import pa_supply as s  # noqa: E402
import supply_input as i  # noqa: E402

RAW = json.loads(i.DEFAULT_CONFIG.read_text(encoding="utf-8"))


def monitor() -> i.InputMonitor:
    return i.InputMonitor(i.parse_limits(RAW))


def running() -> i.InputMonitor:
    m = monitor()
    m.sample(0, 24.0)
    m.sample(80, 24.0)
    return m


def good(now: int, **changes) -> s.Telemetry:
    values = dict(at_ms=now, volts=42.0, amps=5.0, temp_c=40.0)
    values.update(changes)
    return s.Telemetry(**values)


def on() -> s.PaSupply:
    supply = s.PaSupply(s.parse_limits(RAW))
    supply.request_on(0, True)
    supply.tick(10, good(10), True)
    return supply


class InputTest(unittest.TestCase):
    def test_runs_only_after_the_voltage_holds(self):
        m = monitor()
        self.assertEqual(m.sample(0, 24.0), i.ABSENT)
        self.assertEqual(m.sample(79, 24.0), i.ABSENT)
        self.assertEqual(m.sample(80, 24.0), i.RUNNING)

    def test_a_dip_restarts_the_hold_time(self):
        m = monitor()
        m.sample(0, 24.0)
        m.sample(50, 20.0)
        self.assertEqual(m.sample(90, 24.0), i.ABSENT)

    def test_hysteresis_between_stop_and_start(self):
        m = running()
        self.assertEqual(m.sample(100, 18.0), i.RUNNING)
        self.assertEqual(m.sample(110, 16.9), i.ABSENT)
        self.assertEqual(m.losses, 1)
        self.assertEqual(m.sample(300, 20.0), i.ABSENT)

    def test_a_missing_reading_drops_the_input(self):
        for reading in (None, math.nan):
            m = running()
            self.assertEqual(m.sample(100, reading), i.ABSENT)

    def test_over_voltage_latches_until_reset(self):
        m = running()
        self.assertEqual(m.sample(100, 36.0), i.OVERVOLTAGE)
        self.assertEqual(m.sample(200, 24.0), i.OVERVOLTAGE)
        self.assertFalse(m.reset(34.0))
        self.assertFalse(m.reset(None))
        self.assertTrue(m.reset(24.0))
        self.assertFalse(m.run_allowed)

    def test_without_a_file_it_never_runs(self):
        m = i.operating_monitor("")
        m.sample(0, 24.0)
        self.assertEqual(m.sample(10000, 24.0), i.ABSENT)

    def test_thresholds_out_of_order_are_refused(self):
        with self.assertRaises(ValueError):
            i.parse_limits({"input": dict(RAW["input"], stop_below_v=22.0)})


class PaSupplyTest(unittest.TestCase):
    def test_starts_only_by_order_with_the_interlock_closed(self):
        supply = s.PaSupply(s.parse_limits(RAW))
        self.assertFalse(supply.enable)
        self.assertEqual(supply.tick(0, good(0), True), s.OFF)
        self.assertFalse(supply.request_on(0, False))
        self.assertTrue(supply.request_on(0, True))
        self.assertEqual(supply.tick(10, good(10, volts=10.0), True), s.STARTING)
        self.assertEqual(supply.tick(20, good(20), True), s.ON)

    def test_every_doubt_switches_off_and_latches(self):
        cases = {"no recent telemetry": None, "over voltage": good(20, volts=45.0), "over current": good(20, amps=11.0),
                 "over temperature": good(20, temp_c=75.0), "impossible reading": good(20, amps=math.nan), "under voltage": good(20, volts=30.0)}
        for cause, reading in cases.items():
            supply = on()
            self.assertEqual(supply.tick(20, reading, True), s.FAULT, cause)
            self.assertEqual(supply.cause, cause)
            self.assertFalse(supply.enable)
            self.assertFalse(supply.request_on(30, True))

    def test_old_telemetry_and_open_interlock(self):
        supply = on()
        self.assertEqual(supply.tick(500, good(10), True), s.FAULT)
        supply = on()
        self.assertEqual(supply.tick(20, good(20), False), s.FAULT)
        self.assertEqual(supply.cause, "interlock open")

    def test_not_coming_up_in_time(self):
        supply = s.PaSupply(s.parse_limits(RAW))
        supply.request_on(0, True)
        self.assertEqual(supply.tick(901, good(901, volts=0.0), True), s.FAULT)

    def test_reset_leaves_it_off(self):
        supply = on()
        supply.tick(20, None, True)
        self.assertFalse(supply.reset(30, None, True))
        self.assertFalse(supply.reset(30, good(30), False))
        self.assertTrue(supply.reset(30, good(30), True))
        self.assertEqual(supply.state, s.OFF)
        self.assertFalse(supply.enable)

    def test_a_failed_fan_is_reported_and_does_not_switch_off(self):
        supply = on()
        self.assertEqual(supply.tick(20, good(20, fan_ok=False), True), s.ON)
        self.assertTrue(supply.fan_warning)

    def test_without_a_file_it_never_starts(self):
        self.assertFalse(s.operating_supply("").request_on(0, True))


if __name__ == "__main__":
    unittest.main()
