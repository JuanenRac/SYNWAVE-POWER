# =============================================================================
# SYNWAVE - tests/test_rail_map.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# CERN-OHL-S-2.0 - see LICENSE
# =============================================================================
import json
import unittest
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "rail_map.json"


class RailMapTest(unittest.TestCase):
    def test_every_value_is_still_to_be_decided(self):
        rails = json.loads(DATA.read_text(encoding="utf-8"))["rails"]
        self.assertTrue(rails)
        self.assertEqual(len({rail["name"] for rail in rails}), len(rails))
        for rail in rails:
            self.assertEqual({rail["volts"], rail["amps"], rail["source"]}, {"tbd"})


if __name__ == "__main__":
    unittest.main()
