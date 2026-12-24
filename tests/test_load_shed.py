# =============================================================================
# SYNWAVE - tests/test_load_shed.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# CERN-OHL-S-2.0 - see LICENSE
# =============================================================================
"""The order in which loads are switched off and come back, on the invented example values."""
import json
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import load_shed as s  # noqa: E402

RAW = json.loads(s.DEFAULT_CONFIG.read_text(encoding="utf-8"))
BOTH = (s.SERVICE_USB, s.FRONT_LEDS)


def shedder() -> s.LoadShedder:
    return s.LoadShedder(s.parse_limits(RAW))


def all_off() -> s.LoadShedder:
    m = shedder()
    for now in (0, 300, 1200):
        m.sample(now, 18.0, 0.5)
    return m


class SheddingTest(unittest.TestCase):
    def test_a_sag_switches_the_usb_first_and_the_leds_later(self):
        m = shedder()
        self.assertEqual(m.sample(0, 18.0, 0.5), ())
        self.assertEqual(m.sample(299, 18.0, 0.5), ())
        self.assertEqual(m.sample(300, 18.0, 0.5), (s.SERVICE_USB,))
        self.assertEqual(m.sample(1199, 18.0, 0.5), (s.SERVICE_USB,))
        self.assertEqual(m.sample(1200, 18.0, 0.5), BOTH)
        self.assertEqual(m.sample(9000, 10.0, 2.0), BOTH)  # there is nothing else to switch off

    def test_a_busy_branch_does_it_too(self):
        m = shedder()
        m.sample(0, 24.0, 0.95)
        self.assertEqual(m.sample(1199, 24.0, 0.95), ())
        self.assertEqual(m.sample(1200, 24.0, 0.95), (s.SERVICE_USB,))

    def test_a_short_dip_does_nothing(self):
        m = shedder()
        m.sample(0, 18.0, 0.5)
        m.sample(200, 24.0, 0.5)
        self.assertEqual(m.sample(300, 18.0, 0.5), ())

    def test_a_copy_gets_a_limited_time(self):
        m = shedder()
        m.sample(0, 18.0, 0.5, copying=True)
        self.assertEqual(m.sample(300, 18.0, 0.5, copying=True), ())
        self.assertEqual(m.sample(999, 18.0, 0.5, copying=True), ())
        self.assertEqual(m.sample(1000, 18.0, 0.5, copying=True), (s.SERVICE_USB,))

    def test_they_come_back_one_at_a_time_in_reverse(self):
        m = all_off()
        m.sample(2000, 24.0, 0.3)
        self.assertEqual(m.sample(4499, 24.0, 0.3), BOTH)
        self.assertEqual(m.sample(4500, 24.0, 0.3), (s.SERVICE_USB,))
        self.assertEqual(m.sample(6999, 24.0, 0.3), (s.SERVICE_USB,))
        self.assertEqual(m.sample(7000, 24.0, 0.3), ())

    def test_between_the_thresholds_nothing_moves(self):
        m = all_off()
        for now in (2000, 8000, 20000):
            self.assertEqual(m.sample(now, 19.5, 0.3), BOTH)
            self.assertEqual(m.sample(now + 1, 24.0, 0.7), BOTH)

    def test_a_missing_reading_changes_nothing(self):
        for reading in ((None, None), (math.nan, math.nan), (24.0, None)):
            m = all_off()
            m.sample(2000, *reading)
            self.assertEqual(m.sample(60000, *reading), BOTH)
            fresh = shedder()
            fresh.sample(0, None, None)
            self.assertEqual(fresh.sample(60000, None, None), ())

    def test_without_the_file_of_the_unit_nothing_is_switched(self):
        m = s.operating_shedder(Path("no-such-file.json"))
        m.sample(0, 1.0, 9.0)
        self.assertEqual(m.sample(60000, 1.0, 9.0), ())

    def test_thresholds_without_a_gap_are_refused(self):
        for key, value in (("restore_above_v", 19.0), ("restore_below_load", 0.9), ("restore_hold_ms", -1), ("start_below_v", math.inf)):
            with self.assertRaises(ValueError):
                s.parse_limits({"load_shed": {**RAW["load_shed"], key: value}})
        with self.assertRaises(ValueError):
            s.parse_limits({})


if __name__ == "__main__":
    unittest.main()
