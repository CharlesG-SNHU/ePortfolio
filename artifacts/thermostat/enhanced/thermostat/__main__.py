"""Entry point.

    python3 -m thermostat            run on the Raspberry Pi
    python3 -m thermostat --fast     short equipment timings for demonstrations
"""

import argparse
import logging
import signal
import threading
from pathlib import Path

from . import config
from .app import Thermostat
from .core.controller import ControllerConfig
from .hal.pi import create_pi_hardware
from .hal.settings_store import SettingsStore


def main() -> None:
    parser = argparse.ArgumentParser(description="Raspberry Pi smart thermostat")
    parser.add_argument("--fast", action="store_true",
                        help=f"minimum on/off of {config.FAST_MIN_ON_S}/{config.FAST_MIN_OFF_S} s")
    parser.add_argument("--settings", type=Path, default=config.SETTINGS_PATH,
                        help="settings file location")
    parser.add_argument("--debug", action="store_true", help="verbose logging")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    controller_config = ControllerConfig(
        min_on_s=config.FAST_MIN_ON_S if args.fast else config.MIN_ON_S,
        min_off_s=config.FAST_MIN_OFF_S if args.fast else config.MIN_OFF_S,
    )

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())   # Ctrl+C

    thermostat = Thermostat(create_pi_hardware(), SettingsStore(args.settings), controller_config)
    thermostat.run(stop.is_set)


if __name__ == "__main__":
    main()
