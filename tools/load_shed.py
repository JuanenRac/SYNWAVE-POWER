# =============================================================================
# SYNWAVE - tools/load_shed.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# CERN-OHL-S-2.0 - see LICENSE
# =============================================================================
"""Model of switching off, in order, what is not needed to stay on air when power runs short.

A host model, not a design. First the service USB, then the colour LEDs of the front; they come back one at a time, in the reverse order, after the
supply has been good for a while. The reference outputs are never among the loads. It only says which loads stay on: it switches nothing and it never
touches the transmission. It is for slow sags: a fast fall is left to the hardware. A missing reading changes nothing. The thresholds come from a
file; data/load_shed_model.json holds invented examples.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "data" / "load_shed_model.json"
# The thresholds of a unit: a file of the same shape, kept outside the repository.
MODEL_VARIABLE = "SYNWAVE_LOAD_SHED_MODEL"

SERVICE_USB, FRONT_LEDS = "service_usb", "front_leds"
# The order they are switched off in; the only loads this model may switch.
ORDER = (SERVICE_USB, FRONT_LEDS)


@dataclass(frozen=True)
class ShedLimits:
    start_below_v: float
    start_below_ms: int
    start_above_load: float  # part of the limit of a supply branch, 1.0 being the limit
    start_load_ms: int
    copy_wait_ms: int
    next_step_ms: int
    restore_above_v: float
    restore_below_load: float
    restore_hold_ms: int


def parse_limits(raw: dict) -> ShedLimits:
    try:
        s = raw["load_shed"]
        limits = ShedLimits(float(s["start_below_v"]), int(s["start_below_ms"]), float(s["start_above_load"]), int(s["start_load_ms"]),
                            int(s["copy_wait_ms"]), int(s["next_step_ms"]), float(s["restore_above_v"]), float(s["restore_below_load"]),
                            int(s["restore_hold_ms"]))
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"load shedding configuration is incomplete: {error}") from error
    times = (limits.start_below_ms, limits.start_load_ms, limits.copy_wait_ms, limits.next_step_ms, limits.restore_hold_ms)
    if not (0 < limits.start_below_v < limits.restore_above_v < math.inf and 0 < limits.restore_below_load < limits.start_above_load < math.inf
            and min(times) >= 0):
        raise ValueError("the thresholds need a gap between switching off and coming back, and times that are not negative")
    return limits


def _known(value: float | None) -> bool:
    return value is not None and math.isfinite(value)


class LoadShedder:
    def __init__(self, limits: ShedLimits | None):
        self.limits = limits
        self.shed = 0  # how many of ORDER are off
        self._low_since: int | None = None
        self._busy_since: int | None = None
        self._good_since: int | None = None
        self._copy_since: int | None = None
        self._stepped_at = 0

    @property
    def switched_off(self) -> tuple[str, ...]:
        return ORDER[:self.shed]

    def sample(self, now_ms: int, input_v: float | None, branch_load: float | None, copying: bool = False) -> tuple[str, ...]:
        """One reading: the input voltage and the busiest branch as a part of its limit. Returns the loads that are off."""
        c = self.limits
        if c is None:
            return self.switched_off
        low = _known(input_v) and input_v < c.start_below_v
        busy = _known(branch_load) and branch_load > c.start_above_load
        good = _known(input_v) and _known(branch_load) and input_v > c.restore_above_v and branch_load < c.restore_below_load
        self._low_since = (self._low_since if self._low_since is not None else now_ms) if low else None
        self._busy_since = (self._busy_since if self._busy_since is not None else now_ms) if busy else None
        self._good_since = (self._good_since if self._good_since is not None else now_ms) if good else None
        short = ((self._low_since is not None and now_ms - self._low_since >= c.start_below_ms)
                 or (self._busy_since is not None and now_ms - self._busy_since >= c.start_load_ms))
        if short and self.shed < len(ORDER):
            if self.shed == 0:
                # A copy being written to the service USB gets a limited time to finish.
                if copying:
                    if self._copy_since is None:
                        self._copy_since = now_ms
                    if now_ms - self._copy_since < c.copy_wait_ms:
                        return self.switched_off
                self._step(1, now_ms)
            elif now_ms - self._stepped_at >= c.next_step_ms:
                self._step(1, now_ms)
        else:
            if not short:
                self._copy_since = None
            if self.shed and self._good_since is not None and now_ms - max(self._good_since, self._stepped_at) >= c.restore_hold_ms:
                self._step(-1, now_ms)
        return self.switched_off

    def _step(self, by: int, now_ms: int) -> None:
        self.shed += by
        self._stepped_at, self._copy_since = now_ms, None


def operating_shedder(path: str | Path | None = None) -> LoadShedder:
    """The model with the thresholds of this unit, from `path` or SYNWAVE_LOAD_SHED_MODEL; without a file it switches nothing."""
    path = path or os.environ.get(MODEL_VARIABLE)
    if not path or not Path(path).is_file():
        return LoadShedder(None)
    return LoadShedder(parse_limits(json.loads(Path(path).read_text(encoding="utf-8"))))
