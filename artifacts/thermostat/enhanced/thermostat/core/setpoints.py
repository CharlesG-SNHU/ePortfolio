"""Decides which setpoint is active.

Normally the setpoint comes from the daily schedule. Pressing up or down
creates a temporary hold that lasts until the next schedule period begins.
If the time of day is unknown, the last known period (or fallback values)
is used and holds never expire.

Any change that should be saved sets the dirty flag. The caller owns the
actual disk write.
"""

from .settings import (DEADBAND_F, FALLBACK_COOL_F, FALLBACK_HEAT_F, MAX_SETPOINT_F,
                       MIN_SETPOINT_F, Hold, Mode, Settings, clamp_setpoint)

_NEXT_MODE = {Mode.OFF: Mode.HEAT, Mode.HEAT: Mode.COOL, Mode.COOL: Mode.OFF}


def period_for(settings: Settings, minute_of_day: int) -> int:
    """Index of the active period. Before the first start time, the last
    period from the previous day still applies."""
    active = len(settings.periods) - 1
    for index, period in enumerate(settings.periods):
        if minute_of_day >= period.start:
            active = index
    return active


class SetpointManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.active_period: int | None = None
        self.clock_known = False
        self.dirty = False

    @property
    def mode(self) -> Mode:
        return self.settings.mode

    @property
    def hold_active(self) -> bool:
        return self.settings.hold is not None

    def tick(self, minute_of_day: int | None) -> None:
        """Update the active period. None means the time of day is unknown."""
        if minute_of_day is None or not 0 <= minute_of_day < 24 * 60:
            self.clock_known = False
            return
        self.clock_known = True
        self.active_period = period_for(self.settings, minute_of_day)
        hold = self.settings.hold
        if hold is not None and hold.period != self.active_period:
            self.settings = self.settings.with_changes(hold=None)  # schedule resumes
            self.dirty = True

    def cycle_mode(self) -> None:
        self.settings = self.settings.with_changes(mode=_NEXT_MODE[self.mode])
        self.dirty = True

    @property
    def heat_setpoint(self) -> float:
        if self.settings.hold is not None:
            return self.settings.hold.heat_f
        if self.active_period is None:
            return FALLBACK_HEAT_F
        return self.settings.periods[self.active_period].heat_f

    @property
    def cool_setpoint(self) -> float:
        if self.settings.hold is not None:
            return self.settings.hold.cool_f
        if self.active_period is None:
            return FALLBACK_COOL_F
        return self.settings.periods[self.active_period].cool_f

    @property
    def active_setpoint(self) -> float:
        """Setpoint for the current mode. In Off mode, the heat setpoint is shown."""
        return self.cool_setpoint if self.mode == Mode.COOL else self.heat_setpoint

    def adjust(self, delta_f: float) -> bool:
        """Raise or lower the setpoint for the current mode within limits.
        Returns False when nothing changed (Off mode or already at a limit)."""
        if self.mode == Mode.OFF:
            return False

        heat_f = self.heat_setpoint
        cool_f = self.cool_setpoint
        if self.mode == Mode.HEAT:
            heat_f = min(clamp_setpoint(heat_f + delta_f), MAX_SETPOINT_F - DEADBAND_F)
            cool_f = max(cool_f, heat_f + DEADBAND_F)
        else:
            cool_f = max(clamp_setpoint(cool_f + delta_f), MIN_SETPOINT_F + DEADBAND_F)
            heat_f = min(heat_f, cool_f - DEADBAND_F)

        hold = self.settings.hold
        if hold is not None and hold.heat_f == heat_f and hold.cool_f == cool_f:
            return False

        period = self.active_period if self.active_period is not None else 0
        self.settings = self.settings.with_changes(hold=Hold(period, heat_f, cool_f))
        self.dirty = True
        return True

    def next_period_name(self) -> str:
        if self.active_period is None:
            return ""
        return self.settings.periods[(self.active_period + 1) % len(self.settings.periods)].name

    def active_period_name(self) -> str:
        if self.active_period is None:
            return ""
        return self.settings.periods[self.active_period].name
