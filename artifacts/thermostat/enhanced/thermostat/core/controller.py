"""Turns the filtered temperature and active setpoint into equipment commands.

Heating and cooling equipment is either on or off, so the PID demand
(0 to 100 percent) becomes a run decision with two thresholds:

    start when demand >= demand_on, stop when demand <= demand_off

The gap between them keeps the equipment from flipping on and off around
the setpoint. The original code compared floor(temp) to the setpoint, so
it switched on and off at the same point.

Equipment protection:
  * min_off_s: equipment stays off this long after stopping, and after the
    program starts, to prevent short cycling.
  * min_on_s: once started, equipment runs at least this long unless the
    sensor fails or the mode changes.
Fan:
  * Runs whenever heat or cool runs.
Safety:
  * A sensor fault turns all equipment off immediately.
"""

from dataclasses import dataclass

from .pid import Pid
from .settings import Mode


@dataclass(frozen=True)
class ControllerConfig:
    kp: float = 20.0       # percent demand per degree F of error
    ki: float = 0.05       # percent per degree F second
    kd: float = 10.0       # percent per degree F per second
    demand_on: float = 60.0
    demand_off: float = 20.0
    min_on_s: float = 3 * 60
    min_off_s: float = 5 * 60


@dataclass
class ControlOutput:
    heat: bool = False
    cool: bool = False
    fan: bool = False
    demand: float = 0.0
    sensor_fault: bool = False
    waiting_min_off: bool = False   # demand exists but the lockout holds it off

    @property
    def equipment(self) -> str:
        if self.sensor_fault:
            return "FAULT"
        if self.heat or self.cool:
            return "RUN"
        if self.waiting_min_off:
            return "WAIT"
        return "IDLE"


class Controller:
    def __init__(self, config: ControllerConfig, start_time: float) -> None:
        self.cfg = config
        self.pid = Pid(config.kp, config.ki, config.kd, 0.0, 100.0)
        self.running = False
        self._changed_at = start_time   # start counts as a stop, so min off applies at power up
        self._last_mode = Mode.OFF
        self._last_setpoint: float | None = None
        self._last_update: float | None = None

    def _stop(self, now: float) -> None:
        if self.running:
            self.running = False
            self._changed_at = now

    def update(self, mode: Mode, temp_f: float | None, sensor_ok: bool,
               setpoint_f: float, now: float) -> ControlOutput:
        out = ControlOutput()
        dt = 0.0 if self._last_update is None else now - self._last_update
        self._last_update = now

        if mode != self._last_mode:
            # A mode change always stops the equipment and starts fresh.
            self._stop(now)
            self.pid.reset()
            self._last_mode = mode
            self._last_setpoint = setpoint_f
        elif setpoint_f != self._last_setpoint:
            self.pid.reset_derivative()
            self._last_setpoint = setpoint_f

        since_change = now - self._changed_at

        if not sensor_ok or temp_f is None:
            # Fail safe: never run equipment blind. Minimum run time is ignored.
            self._stop(now)
            self.pid.reset()
            out.sensor_fault = True
            return out

        if mode == Mode.OFF:
            self._stop(now)
        else:
            error = setpoint_f - temp_f if mode == Mode.HEAT else temp_f - setpoint_f
            out.demand = self.pid.update(error, dt)

            if self.running:
                if out.demand <= self.cfg.demand_off and since_change >= self.cfg.min_on_s:
                    self._stop(now)
            elif out.demand >= self.cfg.demand_on:
                if since_change >= self.cfg.min_off_s:
                    self.running = True
                    self._changed_at = now
                else:
                    out.waiting_min_off = True

        out.heat = self.running and mode == Mode.HEAT
        out.cool = self.running and mode == Mode.COOL
        out.fan = self.running
        return out
