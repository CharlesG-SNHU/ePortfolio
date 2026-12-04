# Raspberry Pi Smart Thermostat (CS 499 Enhancement One)

Enhanced version of the CS 350 thermostat (`original/Thermostat.py`). Same Raspberry Pi and circuit, rebuilt as a modular, tested Python package with real thermostat features.

## Run the tests (any computer, Python 3.10+)

```
python3 -m unittest -v
```

18 tests: unit tests for the control logic and integration tests that run the full main loop on test hardware with a test clock. No Pi is needed.

## Run on the Raspberry Pi

Wiring is the CS 350 circuit plus one fan LED: GPIO 16 to the LED anode, LED cathode through a 220 ohm resistor to ground (pins are listed in `thermostat/config.py`). Enable I2C and the serial port in `raspi-config`, then:

```
cd ~/thermostat-pi
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m thermostat --fast
```

`--fast` shortens the minimum on and off times to 15 and 20 seconds so the behavior can be watched quickly. Press Ctrl+C to stop. All outputs turn off and settings are saved.

## Controls

| Control | Action |
| --- | --- |
| Green button | Off, Heat, Cool, Off |
| Red / Blue buttons | Raise or lower the setpoint 1 degree F as a temporary hold until the next schedule period |
| Red / Blue LED | Pulses while heating or cooling runs, solid while idle in that mode |
| Fan LED (GPIO 16) | On while heat or cool runs |
| LCD line 1 | Time, mode, setpoint (`*` means a hold is active) |
| LCD line 2 | Alternates between temperature with RUN or WAIT and the schedule or hold status |

Serial status every 30 seconds: `mode,temp_f,setpoint_f,demand,equipment,hold,fault`. The first three fields match the original, so the existing server parser still works.

## Structure

```
thermostat/config.py          all pins, timings, and paths
thermostat/core/              hardware independent logic (no Pi imports)
  pid.py                      PID demand with anti windup
  temp_filter.py              range checks, smoothing, fault latch
  settings.py                 settings model, defaults, validation, checksummed JSON
  setpoints.py                schedule periods, temporary hold, bounded input
  controller.py               mode logic, run thresholds, short cycle protection, fail safe
  status.py                   serial status line
thermostat/hal/               hardware layer
  pi.py                       AHT20, LCD, LEDs, buttons, UART on the Pi
  settings_store.py           atomic save and load
  watchdog.py                 stops the program safely if the loop hangs
thermostat/app.py             main loop
thermostat/__main__.py        command line entry point
tests/                        unit and integration tests (test_hardware.py holds stand-ins for the Pi devices)
```

## What changed from the original

| Original | Enhanced |
| --- | --- |
| One 450 line file mixing hardware and logic | Core logic, hardware layer, and main loop in separate modules |
| Pins and timings hard coded throughout | One `config.py` |
| No tests, needs the Pi to run at all | 18 tests that run on any computer |
| On/off when `floor(temp)` crosses the setpoint | PID demand with separate start and stop thresholds |
| One fixed setpoint of 72, lost on restart | Four period daily schedule with temporary hold, saved to disk |
| Setpoint unbounded | 55 to 85 F with a 2 degree heat/cool deadband |
| Sensor read on every use, crash after 3 retries | Filtered readings with a fault latch |
| Equipment could restart immediately | Minimum on and off times |
| No fan control | Fan output while heat or cool runs |
| A hang leaves the LEDs in their last state | Watchdog turns outputs off and stops the program |
| Sensor failure ignored | Equipment off, `SENSOR FAULT` on the LCD |
| Serial errors could crash the display thread | Logged, control continues |
| Display thread, button callbacks, and a lock | Single loop, button callbacks only queue events |
| Ctrl+C could leave the display thread running | Ctrl+C turns outputs off and saves settings |
