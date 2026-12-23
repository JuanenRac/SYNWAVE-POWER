# =============================================================================
# SYNWAVE - tools/pa_supply.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# CERN-OHL-S-2.0 - see LICENSE
# =============================================================================
"""Model of the supervision of the supply of the power amplifier.

A host model: it drives nothing and every limit comes from a file (data/supply_model.json holds invented examples). The output is enabled only by an
order, with the interlock closed. Any doubt switches it off and latches the first cause: no telemetry or old telemetry, over or under voltage, over
current, over temperature, an open interlock or an output that does not come up in time. It never comes back on its own. A failed fan is reported and
does not switch off: the temperature limit does that.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

from supply_input import DEFAULT_CONFIG, MODEL_VARIABLE

OFF, STARTING, ON, FAULT = "off", "starting", "on", "fault"


@dataclass(frozen=True)
class SupplyLimits:
    min_v: float
    max_v: float
    max_a: float
    max_temp_c: float
    stale_after_ms: int
    start_timeout_ms: int


@dataclass(frozen=True)
class Telemetry:
    at_ms: int
    volts: float
    amps: float
    temp_c: float
    fan_ok: bool = True


def parse_limits(raw: dict) -> SupplyLimits:
    try:
        section = raw["pa_supply"]
        limits = SupplyLimits(float(section["min_v"]), float(section["max_v"]), float(section["max_a"]), float(section["max_temp_c"]),
                              int(section["stale_after_ms"]), int(section["start_timeout_ms"]))
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"supply model configuration is incomplete: {error}") from error
    if not (0 < limits.min_v < limits.max_v < math.inf and 0 < limits.max_a < math.inf and -math.inf < limits.max_temp_c < math.inf
            and limits.stale_after_ms > 0 and limits.start_timeout_ms > 0):
        raise ValueError("a limit of the supply is not allowed")
    return limits


class PaSupply:
    def __init__(self, limits: SupplyLimits | None):
        self.limits = limits
        self.state = OFF
        self.cause = ""
        self.fan_warning = False
        self._ordered_at = 0

    @property
    def enable(self) -> bool:
        """What the model would command."""
        return self.state in (STARTING, ON)

    def request_on(self, now_ms: int, interlock_closed: bool) -> bool:
        if self.limits is None or self.state != OFF or not interlock_closed:
            return False
        self.state, self._ordered_at = STARTING, now_ms
        return True

    def request_off(self) -> None:
        if self.state != FAULT:
            self.state = OFF

    def tick(self, now_ms: int, telemetry: Telemetry | None, interlock_closed: bool) -> str:
        if self.state not in (STARTING, ON):
            return self.state
        if not interlock_closed:
            return self._fault("interlock open")
        cause = self._doubt(now_ms, telemetry)
        if cause:
            return self._fault(cause)
        assert telemetry is not None
        self.fan_warning = not telemetry.fan_ok
        inside = telemetry.volts >= self.limits.min_v
        if self.state == ON and not inside:
            return self._fault("under voltage")
        if self.state == STARTING:
            if inside:
                self.state = ON
            elif now_ms - self._ordered_at > self.limits.start_timeout_ms:
                return self._fault("did not come up in time")
        return self.state

    def reset(self, now_ms: int, telemetry: Telemetry | None, interlock_closed: bool) -> bool:
        """Leave a fault to off, only with fresh readings inside the limits and the interlock closed. It does not switch on."""
        if self.state != FAULT or not interlock_closed or self._doubt(now_ms, telemetry):
            return False
        self.state, self.cause = OFF, ""
        return True

    def _doubt(self, now_ms: int, telemetry: Telemetry | None) -> str:
        c = self.limits
        if telemetry is None or not 0 <= now_ms - telemetry.at_ms <= c.stale_after_ms:
            return "no recent telemetry"
        if not all(math.isfinite(v) for v in (telemetry.volts, telemetry.amps, telemetry.temp_c)) or telemetry.volts < 0 or telemetry.amps < 0:
            return "impossible reading"
        if telemetry.volts > c.max_v:
            return "over voltage"
        if telemetry.amps > c.max_a:
            return "over current"
        if telemetry.temp_c >= c.max_temp_c:
            return "over temperature"
        return ""

    def _fault(self, cause: str) -> str:
        self.state, self.cause = FAULT, cause
        return self.state


def operating_supply(path: str | Path | None = None) -> PaSupply:
    """The supply with the limits of this unit, from `path` or SYNWAVE_SUPPLY_MODEL; without a file it never starts."""
    path = path or os.environ.get(MODEL_VARIABLE)
    if not path or not Path(path).is_file():
        return PaSupply(None)
    return PaSupply(parse_limits(json.loads(Path(path).read_text(encoding="utf-8"))))


__all__ = ["DEFAULT_CONFIG", "PaSupply", "SupplyLimits", "Telemetry", "operating_supply", "parse_limits"]
