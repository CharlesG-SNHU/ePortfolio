"""User settings that survive a restart: mode, daily schedule, and any hold.

Settings are stored as JSON with a version number and a SHA 256 checksum.
decode() returns None for anything missing, corrupted, outdated, or out of
range, and the caller falls back to defaults. The original thermostat lost
its mode and setpoint every time it restarted.
"""

import hashlib
import json
import math
from dataclasses import dataclass, replace
from enum import Enum

SETTINGS_VERSION = 1
MIN_SETPOINT_F = 55.0     # user input is bounded to this range
MAX_SETPOINT_F = 85.0
DEADBAND_F = 2.0          # heat setpoint must stay this far below cool
FALLBACK_HEAT_F = 68.0    # used when the time of day is unknown
FALLBACK_COOL_F = 76.0


class Mode(Enum):
    OFF = "off"
    HEAT = "heat"
    COOL = "cool"


@dataclass(frozen=True)
class SchedulePeriod:
    name: str
    start_hour: int
    start_minute: int
    heat_f: float
    cool_f: float

    @property
    def start(self) -> int:
        return self.start_hour * 60 + self.start_minute


@dataclass(frozen=True)
class Hold:
    period: int       # schedule period the hold was set in
    heat_f: float
    cool_f: float


@dataclass(frozen=True)
class Settings:
    mode: Mode
    periods: tuple[SchedulePeriod, ...]
    hold: Hold | None = None

    def with_changes(self, **changes) -> "Settings":
        return replace(self, **changes)


def default_settings() -> Settings:
    return Settings(
        mode=Mode.OFF,
        periods=(
            SchedulePeriod("Wake", 6, 0, 70.0, 75.0),
            SchedulePeriod("Day", 8, 0, 64.0, 80.0),
            SchedulePeriod("Evening", 17, 0, 70.0, 75.0),
            SchedulePeriod("Sleep", 22, 0, 66.0, 78.0),
        ),
    )


def clamp_setpoint(value_f: float) -> float:
    return max(MIN_SETPOINT_F, min(MAX_SETPOINT_F, value_f))


def setpoints_valid(heat_f: float, cool_f: float) -> bool:
    for value in (heat_f, cool_f):
        if not isinstance(value, (int, float)) or math.isnan(value):
            return False
        if not MIN_SETPOINT_F <= value <= MAX_SETPOINT_F:
            return False
    return heat_f + DEADBAND_F <= cool_f


def validate(settings: Settings) -> bool:
    if not settings.periods:
        return False
    previous_start = -1
    for period in settings.periods:
        if not (0 <= period.start_hour <= 23 and 0 <= period.start_minute <= 59):
            return False
        if period.start <= previous_start:
            return False  # periods must be in increasing order
        previous_start = period.start
        if not setpoints_valid(period.heat_f, period.cool_f):
            return False
    if settings.hold is not None:
        if not 0 <= settings.hold.period < len(settings.periods):
            return False
        if not setpoints_valid(settings.hold.heat_f, settings.hold.cool_f):
            return False
    return True


def _payload(settings: Settings) -> dict:
    return {
        "mode": settings.mode.value,
        "periods": [
            {"name": p.name, "start_hour": p.start_hour, "start_minute": p.start_minute,
             "heat_f": p.heat_f, "cool_f": p.cool_f}
            for p in settings.periods
        ],
        "hold": None if settings.hold is None else {
            "period": settings.hold.period,
            "heat_f": settings.hold.heat_f,
            "cool_f": settings.hold.cool_f,
        },
    }


def _checksum(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def encode(settings: Settings) -> str:
    payload = _payload(settings)
    document = {"version": SETTINGS_VERSION, "settings": payload,
                "checksum": _checksum(payload)}
    return json.dumps(document, indent=2)


def decode(text: str) -> Settings | None:
    """Parse saved settings. Returns None if anything is wrong."""
    try:
        document = json.loads(text)
        if document.get("version") != SETTINGS_VERSION:
            return None
        payload = document["settings"]
        if document.get("checksum") != _checksum(payload):
            return None
        hold_data = payload["hold"]
        settings = Settings(
            mode=Mode(payload["mode"]),
            periods=tuple(
                SchedulePeriod(str(p["name"]), int(p["start_hour"]), int(p["start_minute"]),
                               float(p["heat_f"]), float(p["cool_f"]))
                for p in payload["periods"]
            ),
            hold=None if hold_data is None else Hold(
                int(hold_data["period"]), float(hold_data["heat_f"]), float(hold_data["cool_f"])),
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return settings if validate(settings) else None
