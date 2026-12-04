"""Validates and smooths raw temperature readings before they reach the controller.

* Failed reads and values outside the plausible range are rejected.
* Accepted readings are smoothed with an exponential moving average.
* FAULT_AFTER consecutive failures latch a sensor fault. The fault clears
  only after RECOVER_AFTER consecutive good readings.

The original code read the sensor directly every time and, after three
failed retries, let the exception crash the display thread.
"""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class FilterConfig:
    alpha: float = 0.3          # weight of the newest reading
    min_valid_f: float = -20.0
    max_valid_f: float = 130.0
    fault_after: int = 3
    recover_after: int = 3


class TempFilter:
    def __init__(self, config: FilterConfig = FilterConfig()) -> None:
        self.cfg = config
        self.value: float | None = None
        self.faulted = False
        self._failures = 0
        self._goods = 0

    @property
    def valid(self) -> bool:
        return self.value is not None and not self.faulted

    def update(self, raw_f: float | None) -> None:
        """Feed one reading. None means the driver reported a failure."""
        if (raw_f is None or math.isnan(raw_f)
                or not self.cfg.min_valid_f <= raw_f <= self.cfg.max_valid_f):
            self._record_failure()
            return

        if self.value is None:
            self.value = raw_f
        else:
            self.value = self.cfg.alpha * raw_f + (1 - self.cfg.alpha) * self.value
        self._record_good()

    def _record_failure(self) -> None:
        self._goods = 0
        self._failures += 1
        if self._failures >= self.cfg.fault_after:
            self.faulted = True

    def _record_good(self) -> None:
        self._failures = 0
        if not self.faulted:
            return
        self._goods += 1
        if self._goods >= self.cfg.recover_after:
            self.faulted = False
            self._goods = 0
