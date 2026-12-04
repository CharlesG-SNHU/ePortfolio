"""The thermostat main loop.

Each pass follows the firmware flowchart:

    kick watchdog -> handle buttons -> read and filter temperature ->
    apply scheduled setpoint -> PID demand with short cycle protection ->
    drive outputs -> update display -> send status -> save settings

Everything runs on one thread in a non blocking loop. Each task runs on its
own interval, so a slow sensor read cannot delay a button press by more
than one pass. Time sources are passed in so tests can drive the loop with
a test clock.
"""

import logging
import time
from collections.abc import Callable
from queue import Empty

from . import config
from .core.controller import ControlOutput, Controller, ControllerConfig
from .core.setpoints import SetpointManager
from .core.status import format_status
from .core.temp_filter import TempFilter
from .hal.base import ButtonEvent, Hardware
from .hal.settings_store import SettingsStore
from .hal.watchdog import Watchdog

log = logging.getLogger(__name__)


def system_minute_of_day() -> int | None:
    now = time.localtime()
    return now.tm_hour * 60 + now.tm_min


class Thermostat:
    def __init__(self, hardware: Hardware, store: SettingsStore,
                 controller_config: ControllerConfig,
                 now: Callable[[], float] = time.monotonic,
                 minute_of_day: Callable[[], int | None] = system_minute_of_day,
                 watchdog: Watchdog | None = None) -> None:
        self.hw = hardware
        self.store = store
        self.now = now
        self.minute_of_day = minute_of_day
        self.watchdog = watchdog or Watchdog(config.WATCHDOG_TIMEOUT_S,
                                             on_timeout=hardware.outputs.all_off)

        settings, used_defaults = store.load()
        if used_defaults:
            log.warning("saved settings missing or invalid: defaults loaded")
            store.save(settings)
        else:
            log.info("saved settings loaded")

        start = now()
        self.setpoints = SetpointManager(settings)
        self.setpoints.tick(minute_of_day())
        self.filter = TempFilter()
        self.controller = Controller(controller_config, start)
        self.output = ControlOutput()

        self._last_sensor = start - config.SENSOR_INTERVAL_S
        self._last_control = start - config.CONTROL_INTERVAL_S
        self._last_display = start - config.DISPLAY_INTERVAL_S
        self._last_status = start
        self._save_requested: float | None = None
        self._was_faulted = False

    # ---- one pass of the loop ----

    def step(self) -> None:
        now = self.now()
        self.watchdog.kick()

        # The schedule must know the current period before a button press
        # creates a hold, or the hold would be tagged to the wrong period.
        self.setpoints.tick(self.minute_of_day())
        input_changed = self._handle_buttons()

        if now - self._last_sensor >= config.SENSOR_INTERVAL_S:
            self._last_sensor = now
            self._read_sensor()

        if input_changed or now - self._last_control >= config.CONTROL_INTERVAL_S:
            self._last_control = now
            self.output = self.controller.update(
                self.setpoints.mode, self.filter.value, self.filter.valid,
                self.setpoints.active_setpoint, now)

        self.hw.outputs.update(self.setpoints.mode, self.output.heat, self.output.cool,
                               self.output.fan)

        if input_changed or now - self._last_display >= config.DISPLAY_INTERVAL_S:
            self._last_display = now
            self.hw.display.show(*self.display_lines(now))

        if now - self._last_status >= config.STATUS_INTERVAL_S:
            self._last_status = now
            self.hw.status_link.send(self.status_line())

        self._handle_saving(now)

    def run(self, should_stop: Callable[[], bool]) -> None:
        self.watchdog.start()
        try:
            while not should_stop():
                self.step()
                time.sleep(config.LOOP_INTERVAL_S)
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        """Safe shutdown: equipment off, pending settings written, devices released."""
        self.watchdog.stop()
        if self.setpoints.dirty or self._save_requested is not None:
            self.store.save(self.setpoints.settings)
        self.hw.close()
        log.info("thermostat stopped, outputs off")

    # ---- tasks ----

    def _handle_buttons(self) -> bool:
        changed = False
        while True:
            try:
                event = self.hw.events.get_nowait()
            except Empty:
                return changed
            if event == ButtonEvent.MODE:
                self.setpoints.cycle_mode()
                log.info("mode -> %s", self.setpoints.mode.value)
                changed = True
            elif event == ButtonEvent.UP:
                changed |= self.setpoints.adjust(1.0)
            elif event == ButtonEvent.DOWN:
                changed |= self.setpoints.adjust(-1.0)

    def _read_sensor(self) -> None:
        self.filter.update(self.hw.sensor.read_f())
        if self.filter.faulted != self._was_faulted:
            self._was_faulted = self.filter.faulted
            if self.filter.faulted:
                log.error("sensor fault: equipment shut off")
            else:
                log.info("sensor recovered")

    def _handle_saving(self, now: float) -> None:
        # Each change restarts the delay, so a burst of presses is one write.
        if self.setpoints.dirty:
            self.setpoints.dirty = False
            self._save_requested = now
        if self._save_requested is not None and now - self._save_requested >= config.SAVE_DELAY_S:
            self._save_requested = None
            if self.store.save(self.setpoints.settings):
                log.info("settings saved")

    # ---- output formatting ----

    def display_lines(self, now: float) -> tuple[str, str]:
        minute = self.minute_of_day()
        clock = "--:--" if minute is None else f"{minute // 60:02d}:{minute % 60:02d}"
        hold_mark = "*" if self.setpoints.hold_active else ""
        line1 = (f"{clock} {self.setpoints.mode.value.upper():<4} "
                 f"{self.setpoints.active_setpoint:2.0f}F{hold_mark}")

        show_temp = int(now / config.DISPLAY_ALTERNATE_S) % 2 == 0
        if self.output.sensor_fault:
            line2 = "SENSOR FAULT"
        elif show_temp:
            state = {"RUN": "RUN", "WAIT": "WAIT"}.get(self.output.equipment, "")
            temp = "  --.-" if self.filter.value is None else f"{self.filter.value:5.1f}"
            line2 = f"Temp {temp}F {state}".rstrip()
        elif not self.setpoints.clock_known:
            line2 = "Clock error"
        elif self.setpoints.hold_active:
            line2 = f"Hold til {self.setpoints.next_period_name()}"
        else:
            line2 = f"Sched {self.setpoints.active_period_name()}"
        return line1, line2

    def status_line(self) -> str:
        return format_status(self.setpoints.mode, self.filter.value, self.filter.valid,
                             self.setpoints.active_setpoint, self.output,
                             self.setpoints.hold_active)
