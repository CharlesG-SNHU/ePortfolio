"""Test hardware: stand-ins for the Pi devices, used only by the tests.

TestRoom is a simple model that warms when heat runs, cools when cooling runs, and
drifts toward the outdoor temperature otherwise. The test devices record
what the thermostat sent to them so the tests can check it.
"""

from queue import Queue

from thermostat.core.settings import Mode
from thermostat.hal.base import Hardware


class TestRoom:
    def __init__(self, temp_f: float = 66.0, outdoor_f: float = 45.0) -> None:
        self.temp_f = temp_f
        self.outdoor_f = outdoor_f
        self.heating = False
        self.cooling = False
        self.fan = False
        self.sensor_failed = False

    def step(self, dt: float) -> None:
        drift = (self.outdoor_f - self.temp_f) * 0.0002 * dt
        if self.heating:
            drift += 0.012 * dt
        if self.cooling:
            drift -= 0.012 * dt
        self.temp_f += drift


class TestSensor:
    def __init__(self, room: TestRoom) -> None:
        self._room = room

    def read_f(self) -> float | None:
        return None if self._room.sensor_failed else self._room.temp_f


class TestDisplay:
    def __init__(self) -> None:
        self.lines = ("", "")

    def show(self, line1: str, line2: str) -> None:
        self.lines = (line1[:16], line2[:16])

    def close(self) -> None:
        pass


class TestOutputs:
    def __init__(self, room: TestRoom) -> None:
        self._room = room

    def update(self, mode: Mode, heat: bool, cool: bool, fan: bool) -> None:
        self._room.heating = heat
        self._room.cooling = cool
        self._room.fan = fan

    def all_off(self) -> None:
        self._room.heating = False
        self._room.cooling = False
        self._room.fan = False


class TestStatusLink:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def send(self, line: str) -> None:
        self.sent.append(line)

    def close(self) -> None:
        pass


def create_test_hardware(room: TestRoom) -> Hardware:
    return Hardware(TestSensor(room), TestDisplay(), TestOutputs(room),
                    TestStatusLink(), Queue())
