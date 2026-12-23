# =============================================================================
# SYNWAVE - tests/test_power_model.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# CERN-OHL-S-2.0 - see LICENSE
# =============================================================================
import copy
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import power_model as pm  # noqa: E402

RAW = json.loads(pm.DEFAULT_CONFIG.read_text(encoding="utf-8"))
GOOD = {"clocks": (3.3, 0.2), "converters": (1.8, 1.0), "carrier": (5.0, 1.0), "amplifier": (48.0, 5.0)}


def started() -> pm.Sequencer:
    s = pm.Sequencer(pm.load_config())
    s.request_on()
    return s


def powered() -> pm.Sequencer:
    """A sequencer that has gone through the whole happy path."""
    s = started()
    s.tick(0, {})
    s.tick(5, {"clocks": GOOD["clocks"]})
    s.tick(15, {"clocks": GOOD["clocks"]})
    s.tick(20, {k: GOOD[k] for k in ("clocks", "converters")})
    s.tick(30, {k: GOOD[k] for k in ("clocks", "converters")})
    s.tick(40, {k: GOOD[k] for k in ("clocks", "converters", "carrier")})
    s.tick(140, {k: GOOD[k] for k in ("clocks", "converters", "carrier")})
    s.tick(150, GOOD)
    return s


class ConfigTest(unittest.TestCase):
    def test_shipped_model(self):
        c = pm.load_config()
        self.assertEqual([r.name for r in c.rails], ["clocks", "converters", "carrier", "amplifier"])
        self.assertAlmostEqual(c.budget_w(), 3.3 + 5.4 + 20.0 + 960.0)
        low, high = c.rails[3].window_v
        self.assertAlmostEqual(low, 45.6)
        self.assertAlmostEqual(high, 50.4)

    def test_names_match_the_rail_map(self):
        mapped = {r["name"] for r in json.loads((ROOT / "data" / "rail_map.json").read_text(encoding="utf-8"))["rails"]}
        self.assertEqual({r.name for r in pm.load_config().rails}, mapped)

    def test_rejects_bad_models(self):
        def broken(change):
            raw = copy.deepcopy(RAW)
            change(raw)
            with self.assertRaises(ValueError):
                pm.parse_config(raw)
        broken(lambda r: r.update(sequence=[]))
        broken(lambda r: r["sequence"].append(dict(r["sequence"][0])))
        broken(lambda r: r["sequence"][0].update(nominal_v=0))
        broken(lambda r: r["sequence"][0].update(tolerance_pct=100))
        broken(lambda r: r["sequence"][1].update(timeout_ms=0))
        broken(lambda r: r["sequence"][1].update(delay_ms=-1))
        broken(lambda r: r.update(supply_limit_w=900.0))
        broken(lambda r: r.pop("supply_limit_w"))
        broken(lambda r: r["sequence"][2].pop("current_limit_a"))


class SequenceTest(unittest.TestCase):
    def test_nothing_happens_while_off(self):
        s = pm.Sequencer(pm.load_config())
        self.assertEqual(s.tick(0, {}), [])
        self.assertEqual(s.state, pm.OFF)

    def test_happy_path_in_order_with_delays(self):
        s = started()
        self.assertEqual(s.tick(0, {}), [("enable", "clocks")])
        self.assertEqual(s.tick(5, {"clocks": GOOD["clocks"]}), [])
        self.assertEqual(s.tick(14, {"clocks": GOOD["clocks"]}), [])
        self.assertEqual(s.tick(15, {"clocks": GOOD["clocks"]}), [("enable", "converters")])
        self.assertEqual(s.tick(20, {"clocks": GOOD["clocks"], "converters": GOOD["converters"]}), [])
        self.assertEqual(s.state, pm.STARTING)
        self.assertEqual(s.enabled, ("clocks", "converters"))

    def test_reaches_on_only_when_the_last_rail_is_good(self):
        s = powered()
        self.assertEqual((s.state, s.enabled), (pm.ON, ("clocks", "converters", "carrier", "amplifier")))
        self.assertEqual(s.tick(200, GOOD), [])

    def test_amplifier_waits_its_delay_after_the_carrier(self):
        s = started()
        s.tick(0, {})
        s.tick(5, {"clocks": GOOD["clocks"]})
        s.tick(15, {"clocks": GOOD["clocks"]})
        s.tick(20, {k: GOOD[k] for k in ("clocks", "converters")})
        s.tick(30, {k: GOOD[k] for k in ("clocks", "converters")})
        base = {k: GOOD[k] for k in ("clocks", "converters", "carrier")}
        self.assertEqual(s.tick(40, base), [])
        self.assertEqual(s.tick(139, base), [])
        self.assertEqual(s.tick(140, base), [("enable", "amplifier")])

    def test_timeout_is_a_fault(self):
        s = started()
        s.tick(0, {})
        self.assertEqual(s.tick(50, {}), [])
        self.assertEqual(s.state, pm.STARTING)
        self.assertEqual(s.tick(51, {}), [("disable", "clocks")])
        self.assertEqual((s.state, s.reason), (pm.FAULT, "rail clocks did not come up in time"))

    def test_over_current_while_enabling_is_a_fault(self):
        s = started()
        s.tick(0, {})
        self.assertEqual(s.tick(3, {"clocks": (3.3, 1.5)}), [("disable", "clocks")])
        self.assertEqual(s.state, pm.FAULT)

    def test_over_current_when_on_switches_off_last_first(self):
        s = powered()
        bad = dict(GOOD, carrier=(5.0, 4.5))
        self.assertEqual(s.tick(300, bad), [("disable", "amplifier"), ("disable", "carrier"), ("disable", "converters"), ("disable", "clocks")])
        self.assertEqual((s.state, s.reason, s.enabled), (pm.FAULT, "rail carrier is over its current limit", ()))

    def test_voltage_window_is_enforced_on_both_sides(self):
        for volts in (1.7, 1.9):
            s = powered()
            actions = s.tick(300, dict(GOOD, converters=(volts, 1.0)))
            self.assertEqual(len(actions), 4, volts)
            self.assertEqual(s.reason, "rail converters left its voltage window")

    def test_without_a_model_file_the_supply_never_starts(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            for path in (None, "no_such_power_model.json"):
                s = pm.operating_sequencer(path)
                s.request_on()
                self.assertEqual((s.state, s.tick(0, {}), s.enabled), (pm.OFF, [], ()))

    def test_the_rails_of_a_unit_come_from_the_named_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.json"
            path.write_text(json.dumps(RAW), encoding="utf-8")
            with mock.patch.dict(os.environ, {pm.MODEL_VARIABLE: str(path)}):
                s = pm.operating_sequencer()
            s.request_on()
            self.assertEqual(s.tick(0, {}), [("enable", "clocks")])

    def test_just_inside_the_window_is_good(self):
        s = powered()
        self.assertEqual(s.tick(300, dict(GOOD, amplifier=(50.39, 5.0))), [])
        self.assertEqual(s.state, pm.ON)

    def test_missing_or_nan_reading_of_a_good_rail_is_a_fault(self):
        for reading in (None, (math.nan, 1.0)):
            s = powered()
            s.tick(300, dict(GOOD, clocks=reading))
            self.assertEqual((s.state, s.reason), (pm.FAULT, "rail clocks stopped reporting"))
        s = powered()
        s.tick(300, {k: v for k, v in GOOD.items() if k != "amplifier"})
        self.assertEqual(s.state, pm.FAULT)

    def test_fault_is_latched_until_reset(self):
        s = powered()
        s.tick(300, dict(GOOD, carrier=(5.0, 4.5)))
        s.request_on()
        self.assertEqual((s.state, s.tick(310, GOOD)), (pm.FAULT, []))
        self.assertEqual(s.request_off(), [])
        self.assertTrue(s.reset())
        self.assertEqual((s.state, s.reason), (pm.OFF, ""))
        self.assertFalse(s.reset())
        s.request_on()
        self.assertEqual(s.tick(400, {}), [("enable", "clocks")])

    def test_request_off_switches_off_last_first(self):
        s = powered()
        self.assertEqual(s.request_off(), [("disable", "amplifier"), ("disable", "carrier"), ("disable", "converters"), ("disable", "clocks")])
        self.assertEqual((s.state, s.enabled), (pm.OFF, ()))
        self.assertEqual(s.request_off(), [])

    def test_request_off_while_starting_only_switches_off_what_was_enabled(self):
        s = started()
        s.tick(0, {})
        s.tick(5, {"clocks": GOOD["clocks"]})
        s.tick(15, {"clocks": GOOD["clocks"]})
        self.assertEqual(s.request_off(), [("disable", "converters"), ("disable", "clocks")])

    def test_same_run_same_actions(self):
        def run():
            s = started()
            out = [s.tick(t, GOOD) for t in (0, 5, 15, 20, 30, 40, 140, 150)]
            return out, s.state
        self.assertEqual(run(), run())


if __name__ == "__main__":
    unittest.main()
