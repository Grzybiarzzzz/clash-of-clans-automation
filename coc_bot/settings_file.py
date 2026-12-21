"""The one place that reads and writes ``data/bot_settings.json``.

The GUI, the bot thread and the web server share this file. Writes replace it in one step,
so a reader never sees half of it, and ``edit()`` keeps two threads from overwriting each
other's changes.
"""

import json
import os
import threading
import time
from contextlib import contextmanager

PATH = os.path.join("data", "bot_settings.json")

# Storage capacities of an account, with the values used when nothing is configured
DEFAULT_STORAGE_PRESET = {
    "max_gold_storage": 18000000,
    "max_elixir_storage": 14000000,
    "max_dark_elixir_storage": 240000,
    "max_bb_gold_storage": 5000000,
    "max_bb_elixir_storage": 5000000,
}

_lock = threading.RLock()


def load():
    """The stored settings, or {} when there are none yet.

    A damaged file is moved aside to ``bot_settings.json.corrupt`` instead of being
    overwritten by the next save.
    """
    with _lock:
        try:
            with open(PATH, "r", encoding="utf-8") as f:
                settings = json.load(f)
            if not isinstance(settings, dict):
                raise ValueError("not a JSON object")
            return settings
        except FileNotFoundError:
            return {}
        except ValueError as e:  # includes JSONDecodeError and UnicodeDecodeError
            backup = PATH + ".corrupt"
            print(f"[SETTINGS] {PATH} is damaged ({e}) - moved to {backup}, using defaults")
            _replace(PATH, backup)
            return {}


def save(settings):
    """Replace the whole file with ``settings``."""
    with _lock:
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        temporary = PATH + ".tmp"
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
        _replace(temporary, PATH)


@contextmanager
def edit():
    """Change some settings and keep the rest: ``with edit() as settings: settings["x"] = 1``.

    Nothing is written when the block raises.
    """
    with _lock:
        settings = load()
        yield settings
        save(settings)


def activate_storage_preset(name):
    """Make the preset's capacities the active ones. Returns them, or None when there is no such preset."""
    with _lock:
        settings = load()
        preset = settings.get("storage_presets", {}).get(name)
        if preset is None:
            return None
        values = {key: preset.get(key, default) for key, default in DEFAULT_STORAGE_PRESET.items()}
        save({**settings, **values, "active_storage_preset": name})
        return values


def _replace(source, target, attempts=5):
    """``os.replace``, retried because Windows refuses it while another process has the file open."""
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05)
