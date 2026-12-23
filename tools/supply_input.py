# =============================================================================
# SYNWAVE - tools/supply_input.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# CERN-OHL-S-2.0 - see LICENSE
# =============================================================================
"""Model of the DC input of a unit: when it may run, when it has to stop.

A host model, not a design. The thresholds come from a file; data/supply_model.json holds invented examples. The input starts to be used above the start
threshold, held for a time, and is dropped below the stop threshold: the gap between the two avoids going on and off on a sagging line. Over the trip
voltage it latches until a deliberate reset with the voltage back down. A reading that is missing or not a number drops the input. The model only says
what it sees: coming back never orders anything to run or to transmit.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "data" / "supply_model.json"
# The thresholds of a unit: a file of the same shape, kept outside the repository.
MODEL_VARIABLE = "SYNWAVE_SUPPLY_MODEL"

ABSENT, RUNNING, OVERVOLTAGE = "absent", "running", "overvoltage"


@dataclass(frozen=True)
class InputLimits:
    start_above_v: float
    stop_below_v: float
    trip_above_v: float
    reset_below_v: float
    start_hold_ms: int


def parse_limits(raw: dict) -> InputLimits:
    try:
        section = raw["input"]
        limits = InputLimits(float(section["start_above_v"]), float(section["stop_below_v"]), float(section["trip_above_v"]),
                             float(section["reset_below_v"]), int(section["start_hold_ms"]))
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"input model configuration is incomplete: {error}") from error
    if not (0 < limits.stop_below_v < limits.start_above_v < limits.reset_below_v <= limits.trip_above_v < math.inf and limits.start_hold_ms >= 0):
        raise ValueError("the thresholds must satisfy 0 < stop < start < reset <= trip")
    return limits


class InputMonitor:
    def __init__(self, limits: InputLimits | None):
        self.limits = limits
        self.state = ABSENT
        self.losses = 0
        self._good_since: int | None = None

    @property
    def run_allowed(self) -> bool:
        return self.state == RUNNING

    def sample(self, now_ms: int, volts: float | None) -> str:
        """Advance with one reading and return the state."""
        c = self.limits
        if c is None:
            return self.state
        known = volts is not None and not math.isnan(volts)
        if known and volts > c.trip_above_v:
            self._drop(OVERVOLTAGE)
        elif self.state == RUNNING:
            if not known or volts < c.stop_below_v:
                self._drop(ABSENT)
        elif self.state == ABSENT:
            if not known or not c.start_above_v <= volts <= c.reset_below_v:
                self._good_since = None
            else:
                if self._good_since is None:
                    self._good_since = now_ms
                if now_ms - self._good_since >= c.start_hold_ms:
                    self.state = RUNNING
        return self.state

    def reset(self, volts: float | None) -> bool:
        """Leave the over-voltage latch, only with a reading at or below the reset threshold."""
        if self.state != OVERVOLTAGE or volts is None or not volts <= self.limits.reset_below_v:
            return False
        self.state = ABSENT
        return True

    def _drop(self, state: str) -> None:
        if self.state == RUNNING:
            self.losses += 1
        self.state, self._good_since = state, None


def operating_monitor(path: str | Path | None = None) -> InputMonitor:
    """The monitor with the thresholds of this unit, from `path` or SYNWAVE_SUPPLY_MODEL; without a file it never runs."""
    path = path or os.environ.get(MODEL_VARIABLE)
    if not path or not Path(path).is_file():
        return InputMonitor(None)
    return InputMonitor(parse_limits(json.loads(Path(path).read_text(encoding="utf-8"))))
