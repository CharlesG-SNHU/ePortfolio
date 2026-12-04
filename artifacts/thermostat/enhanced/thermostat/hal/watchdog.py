"""Software watchdog for the main loop.

The main loop calls kick() on every pass. A background thread checks how
long it has been since the last kick. If the loop hangs for longer than the
timeout, the watchdog turns all equipment off and ends the program, so a
frozen thermostat can never leave the heat or cooling running.
"""

import logging
import os
import threading
import time
from collections.abc import Callable

log = logging.getLogger(__name__)


class Watchdog:
    def __init__(self, timeout_s: float, on_timeout: Callable[[], None],
                 exit_program: Callable[[int], None] = os._exit) -> None:
        self.timeout_s = timeout_s
        self._on_timeout = on_timeout
        self._exit = exit_program
        self._last_kick = time.monotonic()
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._last_kick = time.monotonic()
        self._thread = threading.Thread(target=self._watch, daemon=True)
        self._thread.start()

    def kick(self) -> None:
        self._last_kick = time.monotonic()

    def stop(self) -> None:
        self._stopped.set()

    def _watch(self) -> None:
        while not self._stopped.wait(self.timeout_s / 4):
            if time.monotonic() - self._last_kick > self.timeout_s:
                log.critical("main loop stopped responding: shutting off equipment")
                try:
                    self._on_timeout()
                finally:
                    self._exit(1)
                return
