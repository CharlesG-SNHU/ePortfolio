"""Interfaces the main loop depends on.

The Pi hardware in pi.py provides these methods. The tests provide stand-in
versions, so the main loop can be tested on a computer with no GPIO.
"""

from enum import Enum
from queue import Queue
from typing import Protocol

from ..core.settings import Mode


class ButtonEvent(Enum):
    MODE = "mode"
    UP = "up"
    DOWN = "down"


class Sensor(Protocol):
    def read_f(self) -> float | None:
        """Temperature in Fahrenheit, or None if the read failed."""


class Display(Protocol):
    def show(self, line1: str, line2: str) -> None: ...
    def close(self) -> None: ...


class Outputs(Protocol):
    def update(self, mode: Mode, heat: bool, cool: bool, fan: bool) -> None: ...
    def all_off(self) -> None: ...


class StatusLink(Protocol):
    def send(self, line: str) -> None: ...
    def close(self) -> None: ...


class Hardware:
    """Bundle of devices plus the queue that button callbacks write to."""

    def __init__(self, sensor: Sensor, display: Display, outputs: Outputs,
                 status_link: StatusLink, events: Queue) -> None:
        self.sensor = sensor
        self.display = display
        self.outputs = outputs
        self.status_link = status_link
        self.events = events

    def close(self) -> None:
        self.outputs.all_off()
        self.display.close()
        self.status_link.close()
