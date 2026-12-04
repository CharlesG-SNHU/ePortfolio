"""Raspberry Pi hardware: AHT20 sensor, 16x2 LCD, PWM LEDs, buttons, UART.

Pi specific libraries are imported here only, so the rest of the program
(and its tests) runs on any computer.

Button presses arrive on gpiozero's callback thread. The callbacks only put
an event on a queue. The main loop takes events off the queue and makes
every state change itself, so no locks are needed. The original code
changed thermostat state directly from the callbacks while a display
thread read the same state, which required a lock around the sensor.
"""

import logging
from queue import Queue

import adafruit_ahtx0
import adafruit_character_lcd.character_lcd as characterlcd
import board
import digitalio
import serial
from gpiozero import LED, PWMLED, Button

from .. import config
from ..core.settings import Mode
from .base import ButtonEvent, Hardware

log = logging.getLogger(__name__)


class AhtSensor:
    def __init__(self) -> None:
        self._sensor = adafruit_ahtx0.AHTx0(board.I2C())

    def read_f(self) -> float | None:
        try:
            return self._sensor.temperature * 9 / 5 + 32
        except (OSError, RuntimeError, ValueError) as error:
            log.debug("sensor read failed: %s", error)
            return None  # TempFilter decides when failures become a fault


class LcdDisplay:
    """Rewrites a line only when its text changes, which avoids the flicker of
    clearing the whole screen every second the way the original did."""

    def __init__(self) -> None:
        self._pins = [digitalio.DigitalInOut(getattr(board, f"D{config.LCD_PINS[name]}"))
                      for name in ("rs", "en", "d4", "d5", "d6", "d7")]
        self._lcd = characterlcd.Character_LCD_Mono(*self._pins, config.LCD_COLUMNS,
                                                     config.LCD_ROWS)
        self._lcd.clear()
        self._lines = ["", ""]

    def show(self, line1: str, line2: str) -> None:
        for row, text in enumerate((line1, line2)):
            padded = text[:config.LCD_COLUMNS].ljust(config.LCD_COLUMNS)
            if padded != self._lines[row]:
                self._lcd.cursor_position(0, row)
                self._lcd.message = padded
                self._lines[row] = padded

    def close(self) -> None:
        self._lcd.clear()
        for pin in self._pins:
            pin.deinit()


class LedOutputs:
    """LEDs stand in for the heat, cooling, and fan relays. Heat and cool behave
    like the original: pulsing while equipment runs, solid while idle in that
    mode. The fan LED is on while the fan runs."""

    def __init__(self) -> None:
        self._heat = PWMLED(config.PIN_LED_HEAT)
        self._cool = PWMLED(config.PIN_LED_COOL)
        self._fan = LED(config.PIN_LED_FAN)
        self._state = {"heat": "off", "cool": "off"}

    def _set(self, name: str, led: PWMLED, state: str) -> None:
        if self._state[name] == state:
            return  # calling pulse() again would restart the animation
        self._state[name] = state
        if state == "pulse":
            led.pulse()
        elif state == "on":
            led.on()
        else:
            led.off()

    def update(self, mode: Mode, heat: bool, cool: bool, fan: bool) -> None:
        self._set("heat", self._heat,
                  "pulse" if heat else "on" if mode == Mode.HEAT else "off")
        self._set("cool", self._cool,
                  "pulse" if cool else "on" if mode == Mode.COOL else "off")
        self._fan.value = fan

    def all_off(self) -> None:
        self._set("heat", self._heat, "off")
        self._set("cool", self._cool, "off")
        self._fan.off()


class SerialLink:
    def __init__(self) -> None:
        self._port = serial.Serial(port=config.SERIAL_PORT, baudrate=config.SERIAL_BAUD,
                                   parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_ONE,
                                   bytesize=serial.EIGHTBITS, timeout=1)

    def send(self, line: str) -> None:
        try:
            self._port.write(line.encode())
        except serial.SerialException as error:
            # A disconnected server must not stop temperature control.
            log.warning("status send failed: %s", error)

    def close(self) -> None:
        self._port.close()


def create_pi_hardware() -> Hardware:
    events: Queue = Queue()
    buttons = []
    for pin, event in ((config.PIN_BUTTON_MODE, ButtonEvent.MODE),
                       (config.PIN_BUTTON_UP, ButtonEvent.UP),
                       (config.PIN_BUTTON_DOWN, ButtonEvent.DOWN)):
        button = Button(pin, bounce_time=config.BUTTON_BOUNCE_S)
        button.when_pressed = lambda e=event: events.put(e)
        buttons.append(button)

    hardware = Hardware(AhtSensor(), LcdDisplay(), LedOutputs(), SerialLink(), events)
    hardware.buttons = buttons  # keep references so callbacks stay registered
    return hardware
