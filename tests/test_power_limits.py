# =============================================================================
# SYNWAVE - tests/test_power_limits.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# CERN-OHL-S-2.0 - see LICENSE
# =============================================================================
"""Limits and failures of the power-up model: readings exactly on a limit, readings that are not numbers, and configuration that is not usable."""
import copy
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import power_model as pm  # noqa: E402

RAW = json.loads(pm.DEFAULT_CONFIG.read_text(encoding="utf-8"))
GOOD = {"clocks": (3.3, 0.2), "converters": (1.8, 1.0), "carrier": (24.0, 1.0), "amplifier": (48.0, 5.0)}
ORDER = ("clocks", "converters", "carrier", "amplifier")


def started() -> pm.Sequencer:
    s = pm.Sequencer(pm.load_config())
    s.request_on()
    return s


def powered() -> pm.Sequencer:
    s = started()
    for now, up in ((0, ()), (5, ORDER[:1]), (15, ORDER[:1]), (20, ORDER[:2]), (30, ORDER[:2]), (40, ORDER[:3]), (140, ORDER[:3]), (150, ORDER)):
        s.tick(now, {k: GOOD[k] for k in up})
    assert s.state == pm.ON
    return s


def with_converters_enabled() -> pm.Sequencer:
    """Clocks are good and the converters were switched on at 15 ms."""
    s = started()
    s.tick(0, {})
    s.tick(5, {"clocks": GOOD["clocks"]})
    s.tick(15, {"clocks": GOOD["clocks"]})
    assert s.enabled == ("clocks", "converters")
    return s


class ConfigurationFailureTest(unittest.TestCase):
    def broken(self, change):
        raw = copy.deepcopy(RAW)
        change(raw)
        with self.assertRaises(ValueError):
            pm.parse_config(raw)

    def test_rejects_values_that_are_not_numbers(self):
        self.broken(lambda r: r.update(supply_limit_w=math.nan))
        for key in ("nominal_v", "current_limit_a", "tolerance_pct"):
            self.broken(lambda r, key=key: r["sequence"][0].update({key: math.nan}))

    def test_rejects_infinite_values(self):
        self.broken(lambda r: r.update(supply_limit_w=math.inf))
        self.broken(lambda r: r["sequence"][0].update(nominal_v=math.inf))
        self.broken(lambda r: r["sequence"][0].update(current_limit_a=math.inf))
        self.broken(lambda r: r["sequence"][0].update(delay_ms=math.inf))
        self.broken(lambda r: r["sequence"][0].update(timeout_ms=math.inf))

    def test_rejects_negative_and_zero_limits(self):
        self.broken(lambda r: r["sequence"][0].update(nominal_v=-3.3))
        self.broken(lambda r: r["sequence"][0].update(current_limit_a=0))
        self.broken(lambda r: r["sequence"][0].update(tolerance_pct=0))
        self.broken(lambda r: r["sequence"][0].update(tolerance_pct=-5))
        self.broken(lambda r: r["sequence"][0].update(timeout_ms=-1))
        self.broken(lambda r: r.update(supply_limit_w=0))
        self.broken(lambda r: r.update(supply_limit_w=-1200.0))

    def test_rejects_text_and_wrong_shapes(self):
        self.broken(lambda r: r["sequence"][0].update(nominal_v="high"))
        self.broken(lambda r: r["sequence"][0].update(delay_ms="soon"))
        self.broken(lambda r: r.update(sequence={"clocks": 1}))
        self.broken(lambda r: r.update(sequence=[1, 2]))
        self.broken(lambda r: r.update(sequence=None))
        self.broken(lambda r: r["sequence"][0].pop("rail"))
        self.broken(lambda r: r["sequence"][0].pop("delay_ms"))

    def test_a_budget_exactly_at_the_supply_limit_is_accepted(self):
        raw = copy.deepcopy(RAW)
        raw["supply_limit_w"] = pm.load_config().budget_w()
        self.assertEqual(len(pm.parse_config(raw).rails), 4)

    def test_a_budget_just_over_the_supply_limit_is_refused(self):
        raw = copy.deepcopy(RAW)
        raw["supply_limit_w"] = pm.load_config().budget_w() - 0.001
        with self.assertRaises(ValueError):
            pm.parse_config(raw)

    def test_a_tolerance_just_inside_the_range_is_accepted(self):
        raw = copy.deepcopy(RAW)
        raw["sequence"][0]["tolerance_pct"] = 99.999
        raw["sequence"][1]["tolerance_pct"] = 0.001
        self.assertEqual(len(pm.parse_config(raw).rails), 4)

    def test_a_file_that_is_not_an_object_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            for text in ("[]", "42", '"text"', "null"):
                path = Path(folder) / "sequence_model.json"
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError, msg=text):
                    pm.load_config(path)

    def test_a_file_with_an_infinite_number_is_refused(self):
        raw = copy.deepcopy(RAW)
        raw["sequence"][0]["delay_ms"] = math.inf
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sequence_model.json"
            path.write_text(json.dumps(raw), encoding="utf-8")  # writes the word Infinity
            with self.assertRaises(ValueError):
                pm.load_config(path)

    def test_a_file_that_is_not_json_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sequence_model.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ValueError):
                pm.load_config(path)


class LimitValuesTest(unittest.TestCase):
    def test_a_current_exactly_at_the_limit_is_good(self):
        s = powered()
        self.assertEqual(s.tick(300, dict(GOOD, amplifier=(48.0, 20.0))), [])
        self.assertEqual(s.state, pm.ON)

    def test_a_current_just_over_the_limit_is_a_fault(self):
        s = powered()
        self.assertEqual(len(s.tick(300, dict(GOOD, amplifier=(48.0, 20.0001)))), 4)
        self.assertEqual((s.state, s.reason), (pm.FAULT, "rail amplifier is over its current limit"))

    def test_the_window_edges_are_good_and_just_beyond_them_is_a_fault(self):
        low, high = pm.load_config().rails[3].window_v
        for volts in (low, high):
            s = powered()
            self.assertEqual(s.tick(300, dict(GOOD, amplifier=(volts, 5.0))), [], volts)
            self.assertEqual(s.state, pm.ON)
        for volts in (math.nextafter(low, 0.0), math.nextafter(high, 100.0), 0.0, math.inf, -math.inf):
            s = powered()
            self.assertEqual(len(s.tick(300, dict(GOOD, amplifier=(volts, 5.0)))), 4, volts)
            self.assertEqual(s.reason, "rail amplifier left its voltage window")

    def test_a_not_a_number_current_alone_is_not_reporting(self):
        s = powered()
        s.tick(300, dict(GOOD, carrier=(24.0, math.nan)))
        self.assertEqual((s.state, s.reason), (pm.FAULT, "rail carrier stopped reporting"))

    def test_a_rail_that_is_not_in_the_readings_at_all_is_a_fault_once_good(self):
        s = powered()
        self.assertEqual(len(s.tick(300, {})), 4)
        self.assertEqual(s.reason, "rail clocks stopped reporting")

    def test_extra_readings_for_unknown_rails_are_ignored(self):
        s = powered()
        self.assertEqual(s.tick(300, dict(GOOD, spare=(12.0, 99.0))), [])
        self.assertEqual(s.state, pm.ON)

    def test_a_fault_while_on_reports_the_first_rail_in_the_order(self):
        s = powered()
        s.tick(300, dict(GOOD, clocks=(9.0, 0.2), amplifier=(60.0, 5.0)))
        self.assertEqual(s.reason, "rail clocks left its voltage window")


class StartingFailureTest(unittest.TestCase):
    def test_a_not_a_number_current_while_enabling_waits_and_then_times_out(self):
        s = started()
        s.tick(0, {})
        self.assertEqual(s.tick(3, {"clocks": (3.3, math.nan)}), [])
        self.assertEqual(s.tick(50, {"clocks": (math.nan, 0.2)}), [])
        self.assertEqual(s.state, pm.STARTING)
        self.assertEqual(s.tick(51, {"clocks": (3.3, math.nan)}), [("disable", "clocks")])
        self.assertEqual(s.reason, "rail clocks did not come up in time")

    def test_a_voltage_outside_the_window_while_enabling_waits_and_then_times_out(self):
        s = started()
        s.tick(0, {})
        self.assertEqual(s.tick(10, {"clocks": (3.0, 0.2)}), [])
        self.assertEqual(s.tick(51, {"clocks": (3.0, 0.2)}), [("disable", "clocks")])
        self.assertEqual(s.reason, "rail clocks did not come up in time")

    def test_an_over_voltage_while_enabling_is_an_immediate_fault(self):
        s = started()
        s.tick(0, {})
        self.assertEqual(s.tick(1, {"clocks": (3.6, 0.2)}), [("disable", "clocks")])
        self.assertEqual((s.state, s.reason), (pm.FAULT, "rail clocks is over its voltage window"))

    def test_over_current_beats_a_voltage_outside_the_window(self):
        s = started()
        s.tick(0, {})
        self.assertEqual(s.tick(1, {"clocks": (0.0, 1.5)}), [("disable", "clocks")])
        self.assertEqual(s.reason, "rail clocks is over its current limit")

    def test_the_second_rail_times_out_and_everything_goes_off_last_first(self):
        s = with_converters_enabled()
        self.assertEqual(s.tick(65, {"clocks": GOOD["clocks"]}), [])
        self.assertEqual(s.tick(66, {"clocks": GOOD["clocks"]}), [("disable", "converters"), ("disable", "clocks")])
        self.assertEqual((s.state, s.reason, s.enabled), (pm.FAULT, "rail converters did not come up in time", ()))

    def test_a_rail_that_is_already_good_failing_while_the_next_one_starts(self):
        s = with_converters_enabled()
        self.assertEqual(s.tick(16, {"clocks": (3.3, 1.5)}), [("disable", "converters"), ("disable", "clocks")])
        self.assertEqual((s.state, s.reason), (pm.FAULT, "rail clocks is over its current limit"))

    def test_a_good_rail_that_stops_reporting_while_the_next_one_starts(self):
        s = with_converters_enabled()
        self.assertEqual(len(s.tick(16, {})), 2)
        self.assertEqual(s.reason, "rail clocks stopped reporting")

    def test_nothing_is_switched_on_after_a_timeout_until_reset_and_a_new_request(self):
        s = started()
        s.tick(0, {})
        s.tick(51, {})
        self.assertEqual(s.tick(60, GOOD), [])
        self.assertEqual(s.enabled, ())
        self.assertFalse(s.reset() and s.reset())
        self.assertEqual(s.tick(70, GOOD), [])
        s.request_on()
        self.assertEqual(s.tick(80, {}), [("enable", "clocks")])

    def test_the_whole_sequence_restarts_from_the_first_rail_after_a_fault(self):
        s = powered()
        s.tick(300, dict(GOOD, amplifier=(60.0, 5.0)))
        self.assertTrue(s.reset())
        s.request_on()
        self.assertEqual(s.tick(1000, GOOD), [("enable", "clocks")])
        self.assertEqual(s.enabled, ("clocks",))


class RequestTest(unittest.TestCase):
    def test_a_second_request_on_changes_nothing(self):
        s = started()
        s.tick(0, {})
        s.request_on()
        self.assertEqual((s.state, s.enabled), (pm.STARTING, ("clocks",)))
        s = powered()
        s.request_on()
        self.assertEqual((s.state, len(s.enabled)), (pm.ON, 4))

    def test_request_off_when_already_off_does_nothing(self):
        s = pm.Sequencer(pm.load_config())
        self.assertEqual(s.request_off(), [])
        self.assertEqual(s.state, pm.OFF)

    def test_request_off_right_after_request_on_enables_nothing(self):
        s = started()
        self.assertEqual(s.request_off(), [])
        self.assertEqual((s.state, s.tick(0, {})), (pm.OFF, []))

    def test_a_reset_is_refused_unless_there_is_a_fault(self):
        for s in (pm.Sequencer(pm.load_config()), started(), powered()):
            before = s.state
            self.assertFalse(s.reset())
            self.assertEqual(s.state, before)

    def test_a_fault_keeps_its_reason_until_reset(self):
        s = powered()
        s.tick(300, dict(GOOD, carrier=(24.0, 4.5)))
        s.tick(310, dict(GOOD, clocks=(9.0, 0.2)))
        self.assertEqual(s.reason, "rail carrier is over its current limit")
        s.reset()
        self.assertEqual(s.reason, "")


if __name__ == "__main__":
    unittest.main()
