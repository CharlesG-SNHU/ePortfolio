"""Every pin assignment, timing interval, and hardware setting in one place.

The original Thermostat.py had these values spread through the file. Moving
them here means the thermostat can be adapted to new wiring by editing one
module.
"""

from pathlib import Path

# ---- GPIO pins (BCM numbering, same circuit as CS 350) ----
PIN_BUTTON_MODE = 24      # green button: Off -> Heat -> Cool -> Off
PIN_BUTTON_UP = 25        # red button: raise setpoint
PIN_BUTTON_DOWN = 12      # blue button: lower setpoint
PIN_LED_HEAT = 18         # red LED stands in for the heat relay
PIN_LED_COOL = 23         # blue LED stands in for the cooling relay
PIN_LED_FAN = 16          # added LED stands in for the fan relay

# 16x2 character LCD in 4 bit parallel mode
LCD_PINS = {"rs": 17, "en": 27, "d4": 5, "d5": 6, "d6": 13, "d7": 26}
LCD_COLUMNS = 16
LCD_ROWS = 2

# ---- Serial link to the temperature server ----
SERIAL_PORT = "/dev/ttyS0"
SERIAL_BAUD = 115200
STATUS_INTERVAL_S = 30.0          # same 30 s as the original

# ---- Loop timing ----
LOOP_INTERVAL_S = 0.1
SENSOR_INTERVAL_S = 2.0
CONTROL_INTERVAL_S = 1.0
DISPLAY_INTERVAL_S = 1.0
DISPLAY_ALTERNATE_S = 5.0         # line 2 alternates every 5 s
SAVE_DELAY_S = 3.0                # batch button presses into one disk write
WATCHDOG_TIMEOUT_S = 10.0         # loop must check in this often or the program stops safely
BUTTON_BOUNCE_S = 0.05

# ---- Equipment protection (real HVAC values) ----
MIN_ON_S = 3 * 60
MIN_OFF_S = 5 * 60

# Shorter values used with --fast so behavior can be watched in seconds.
FAST_MIN_ON_S = 15
FAST_MIN_OFF_S = 20

# ---- Saved settings ----
SETTINGS_PATH = Path.home() / ".local" / "share" / "thermostat" / "settings.json"
