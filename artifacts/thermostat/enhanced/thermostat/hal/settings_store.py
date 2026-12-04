"""Loads and saves settings on disk.

Saves are atomic: the new file is written and flushed to a temporary file,
then renamed over the old one. A power loss in the middle of a save leaves
either the old file or the new file, never a half written one.
"""

import logging
import os
from pathlib import Path

from ..core.settings import Settings, decode, default_settings, encode

log = logging.getLogger(__name__)


class SettingsStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> tuple[Settings, bool]:
        """Return (settings, used_defaults)."""
        try:
            settings = decode(self.path.read_text())
        except OSError:
            settings = None
        if settings is None:
            return default_settings(), True
        return settings, False

    def save(self, settings: Settings) -> bool:
        temp_path = self.path.with_suffix(".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(temp_path, "w") as file:
                file.write(encode(settings))
                file.flush()
                os.fsync(file.fileno())
            os.replace(temp_path, self.path)
            return True
        except OSError as error:
            log.error("settings save failed: %s", error)
            return False
