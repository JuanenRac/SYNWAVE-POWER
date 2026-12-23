# =============================================================================
# SYNWAVE - tools/power_model.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# CERN-OHL-S-2.0 - see LICENSE
# =============================================================================
"""Model of the power-up order and the limits of the supply rails.

A host model, not a design: the order, the windows and the limits come from data/sequence_model.json and none of them is an approved value; the rail
map itself is still open. The sequencer only returns what it would command; it drives nothing. Any rail that goes over its current limit or over its voltage window,
leaves its window once up or stops reporting makes the whole supply fall to a latched fault that switches every rail off, last one first.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "data" / "sequence_model.json"
# The rails of a unit: a file of the same shape, kept outside the repository.
MODEL_VARIABLE = "SYNWAVE_POWER_MODEL"

OFF, STARTING, ON, FAULT = "off", "starting", "on", "fault"


@dataclass(frozen=True)
class Rail:
    name: str
    nominal_v: float
    tolerance_pct: float
    current_limit_a: float
    delay_ms: int
    timeout_ms: int

    @property
    def window_v(self) -> tuple[float, float]:
        spread = self.nominal_v * self.tolerance_pct / 100
        return self.nominal_v - spread, self.nominal_v + spread

    @property
    def peak_w(self) -> float:
        return self.nominal_v * self.current_limit_a


@dataclass(frozen=True)
class Config:
    supply_limit_w: float
    rails: tuple[Rail, ...]

    def budget_w(self) -> float:
        """Sum of the power every rail would draw at its current limit."""
        return sum(rail.peak_w for rail in self.rails)


def parse_config(raw: dict) -> Config:
    try:
        rails = tuple(Rail(str(r["rail"]), float(r["nominal_v"]), float(r["tolerance_pct"]), float(r["current_limit_a"]),
                           int(r["delay_ms"]), int(r["timeout_ms"])) for r in raw["sequence"])
        config = Config(float(raw["supply_limit_w"]), rails)
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"power model configuration is incomplete: {error}") from error
    if not rails:
        raise ValueError("the sequence has no rail")
    if len({r.name for r in rails}) != len(rails):
        raise ValueError("a rail appears twice in the sequence")
    for r in rails:
        if not (0 < r.nominal_v < math.inf and 0 < r.current_limit_a < math.inf and 0 < r.tolerance_pct < 100 and r.delay_ms >= 0 and r.timeout_ms > 0):
            raise ValueError(f"rail {r.name} has a limit that is not allowed")
    if not (0 < config.supply_limit_w < math.inf and config.budget_w() <= config.supply_limit_w):
        raise ValueError("the rails at their current limits need more than the supply can give")
    return config


def load_config(path: Path = DEFAULT_CONFIG) -> Config:
    return parse_config(json.loads(Path(path).read_text(encoding="utf-8")))


def operating_sequencer(path: str | Path | None = None) -> Sequencer:
    """The sequencer with the rails of this unit, from `path` or the file named by SYNWAVE_POWER_MODEL.

    Without a file it never starts. A file that is there but wrong raises ValueError.
    """
    path = path or os.environ.get(MODEL_VARIABLE)
    if not path or not Path(path).is_file():
        return Sequencer(None)
    return Sequencer(load_config(Path(path)))


Reading = tuple[float, float]  # volts, amps
Action = tuple[str, str]  # ("enable" | "disable", rail)


class Sequencer:
    def __init__(self, config: Config | None):
        self.config = config
        self.state = OFF
        self.reason = ""
        self._enabled: list[str] = []
        self._enabled_at: dict[str, int] = {}
        self._good_at: dict[str, int] = {}

    @property
    def enabled(self) -> tuple[str, ...]:
        return tuple(self._enabled)

    def request_on(self) -> None:
        """Start the power-up. Ignored without a model or unless the supply is off; a fault needs reset() first."""
        if self.state == OFF and self.config is not None:
            self.state = STARTING

    def request_off(self) -> list[Action]:
        """Switch every enabled rail off, last one first."""
        if self.state == FAULT:
            return []
        self.state = OFF
        return self._disable_all()

    def reset(self) -> bool:
        """Leave a fault. Only possible once every rail is off."""
        if self.state != FAULT or self._enabled:
            return False
        self.state, self.reason = OFF, ""
        return True

    def _disable_all(self) -> list[Action]:
        actions = [("disable", name) for name in reversed(self._enabled)]
        self._enabled, self._enabled_at, self._good_at = [], {}, {}
        return actions

    def _fault(self, reason: str) -> list[Action]:
        self.state, self.reason = FAULT, reason
        return self._disable_all()

    def _check(self, rail: Rail, reading: Reading | None) -> str:
        """'good', 'over current', 'over voltage' or 'waiting' for a rail that has been enabled."""
        if reading is None or any(math.isnan(v) for v in reading):
            return "waiting"
        volts, amps = reading
        low, high = rail.window_v
        if amps > rail.current_limit_a:
            return "over current"
        if volts > high:
            return "over voltage"
        return "good" if low <= volts else "waiting"

    def tick(self, now_ms: int, readings: dict[str, Reading | None]) -> list[Action]:
        """Advance the model to now_ms with the latest reading of every rail; returns the commands it would issue."""
        if self.state not in (STARTING, ON):
            return []
        by_name = {rail.name: rail for rail in self.config.rails}
        for name in self._good_at:
            rail, reading = by_name[name], readings.get(name)
            if reading is None or any(math.isnan(v) for v in reading):
                return self._fault(f"rail {name} stopped reporting")
            if reading[1] > rail.current_limit_a:
                return self._fault(f"rail {name} is over its current limit")
            if not rail.window_v[0] <= reading[0] <= rail.window_v[1]:
                return self._fault(f"rail {name} left its voltage window")
        actions: list[Action] = []
        for rail in self.config.rails:
            if rail.name in self._good_at:
                continue
            if rail.name in self._enabled:
                verdict = self._check(rail, readings.get(rail.name))
                if verdict == "over current":
                    return self._fault(f"rail {rail.name} is over its current limit")
                if verdict == "over voltage":
                    return self._fault(f"rail {rail.name} is over its voltage window")
                if verdict == "good":
                    self._good_at[rail.name] = now_ms
                elif now_ms - self._enabled_at[rail.name] > rail.timeout_ms:
                    return self._fault(f"rail {rail.name} did not come up in time")
                else:
                    break
            if rail.name not in self._enabled:
                index = self.config.rails.index(rail)
                ready_since = self._good_at[self.config.rails[index - 1].name] if index else 0
                if index == 0 or now_ms - ready_since >= rail.delay_ms:
                    self._enabled.append(rail.name)
                    self._enabled_at[rail.name] = now_ms
                    actions.append(("enable", rail.name))
                break
        if len(self._good_at) == len(self.config.rails):
            self.state = ON
        return actions
