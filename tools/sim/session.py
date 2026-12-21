"""Runs the unchanged bot loop against a scenario: no game, no Windows, no waiting."""

import json
import os
import random
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass

import numpy as np

import config
from coc_bot import discord_log, loop, records, runtime, settings_file, storages
from coc_bot.attacks import bb_elixir, bb_gold_battle, common
from coc_bot.bot_state import BotStateManager
from coc_bot.gui.settings_io import DEFAULT_CUSTOM_PROFILE, DEFAULT_SETTINGS
from coc_bot.settings_file import DEFAULT_STORAGE_PRESET
from coc_bot.vision import capture, ocr
from tools.sim.clock import VirtualClock, VirtualTime
from tools.sim.world import Keyboard, Mouse, World

PAUSED_SECONDS = 5  # a bot that stays paused this long will not go on by itself
MODES = {
    "derank_mode": "Derank",
    "sgoblin_farm_mode": "SGoblin Farm",
    "sbarb_farm_mode": "SBarb Farm",
    "bb_elixir_mode": "BB Elixir",
    "bb_gold_mode": "BB Gold",
    "achievement_farm_mode": "Achievement Farm",
}
_MISSING = object()


class SimulationEnd(BaseException):
    """Not an ``Exception``, so the bot's own error handling cannot swallow it."""


@dataclass
class Result:
    ended: str  # "completed", "paused" or "time limit"
    attacks: int
    skipped: int
    seconds: float  # virtual
    events: list
    looted: dict

    def of_kind(self, *kinds):
        return [event for event in self.events if event.kind in kinds]

    @property
    def scenes(self):
        """The scenes in the order they were on screen."""
        return [self.events[0].scene] + [e.leads_to for e in self.events if e.leads_to] if self.events else []


class _Value:
    """A Tk variable without Tk."""

    def __init__(self, value):
        self._value = value

    def get(self):
        return self._value

    def set(self, value):
        self._value = value


class _Label:
    def config(self, **options):
        pass


class HeadlessGui:
    """What the bot thread needs from BotGUI. Unknown attributes fail, so a new dependency is noticed."""

    def __init__(self, scenario, world, clock):
        self._world = world
        self._clock = clock
        self._scenario = scenario
        self.current_profile = scenario.profile
        self.profile_var = _Value(scenario.profile)
        self.profiles = {}
        self.bot_running = True
        self.bot_paused = False
        self.auto_pause_start_time = None
        self.overlay = None
        self.overlay_enabled = False
        self.gpu_scanning_var = _Value(False)
        self.status_label = self.quick_status_label = _Label()

    def get_settings(self):
        return {
            **DEFAULT_SETTINGS,
            **DEFAULT_STORAGE_PRESET,
            **DEFAULT_CUSTOM_PROFILE,
            "auto_pause_enabled": False,  # no scheduled breaks
            "auto_pause_mode": "manual",
            **self._scenario.settings,
            "current_profile": self.current_profile,
            **{flag: self.current_profile == profile for flag, profile in MODES.items()},
        }

    def apply_current_profile(self, silent=False):
        self.current_profile = self.profile_var.get()

    def log_message(self, message, level="INFO"):
        self._world.note("log", str(message))

    def update_loop_count(self, count):
        if count >= self._scenario.attacks:
            self.bot_running = False  # the loop ends before the next cycle

    def _ignore(self, *args, **kwargs):
        pass

    debug_message = ocr_log = _ignore
    update_bb_gold_state = update_loot_stats = update_skipped_stats = schedule_auto_resume = _ignore


class _Root:
    """``root.after`` without Tk: callbacks run on the bot thread at their virtual time."""

    def __init__(self, clock):
        self._clock = clock

    def after(self, milliseconds, callback):
        if milliseconds:
            self._clock.call_later(milliseconds / 1000, callback)
        else:
            callback()


@contextmanager
def _patched(changes):
    """Set attributes for the duration of the block: (object, name, value)."""
    previous = []
    try:
        for target, name, value in changes:
            previous.append((target, name, getattr(target, name, _MISSING)))
            setattr(target, name, value)
        yield
    finally:
        for target, name, value in reversed(previous):
            if value is _MISSING:
                delattr(target, name)
            else:
                setattr(target, name, value)


def _device_changes(devices):
    """Replace the input and time modules wherever a bot module imported them."""
    for name, module in sorted(sys.modules.items()):
        if name.startswith("coc_bot.") and name != "coc_bot.input.win32":
            for attribute, device in devices.items():
                if attribute in vars(module):
                    yield module, attribute, device


def _isolation_changes(folder, settings_path):
    """Nothing is sent, the user's data/ is neither read nor written, and no earlier run leaks in."""
    return [
        (config, "DISCORD_WEBHOOK_URL", None),
        (config, "DISCORD_OCR_WEBHOOK_URL", None),
        (config, "OCR_CORPUS_DIR", os.path.join(folder, "ocr_corpus")),
        (discord_log, "DEBUG_LOG_ENABLED", False),
        (settings_file, "PATH", settings_path),
        (records, "LOOT_CSV", os.path.join(folder, "loot_tracking.csv")),
        (records, "SBARB_CSV", os.path.join(folder, "sbarb_time.csv")),
        (records, "BB_GOLD_CSV", os.path.join(folder, "bb_gold_time.csv")),
        (loop, "_save_error_screenshot", lambda: None),
        (storages, "last_3_resources", {"main_base": [], "builder_base": []}),
        (storages, "_previous_values", {"main_base": None, "builder_base": None}),
        (common, "_unreadable_bases", 0),
        (bb_elixir, "bb_elixir_attack_count", 0),
        (bb_gold_battle, "bb_gold_attack_count", 0),
        (ocr, "_corpus", None),
    ]


def _runtime_changes(gui, clock):
    values = {
        "gui": gui,
        "root": _Root(clock),
        "state_manager": BotStateManager(),
        "queue_manager": None,
        "running": True,
        "paused": False,
        "loop_count": 0,
        "skipped_bases": 0,
        "attacked_bases": 0,
        "break_time": None,
    }
    return [(runtime, name, value) for name, value in values.items()]


def run(scenario):
    """Run the bot's main loop on ``scenario`` and return what it did as a ``Result``."""
    paused_since = None

    def check_end():
        nonlocal paused_since
        if clock.now > scenario.time_limit:
            raise SimulationEnd("time limit")
        if not gui.bot_paused:
            paused_since = None
        elif paused_since is None:
            paused_since = clock.now
        elif clock.now - paused_since > PAUSED_SECONDS:
            raise SimulationEnd("paused")

    clock = VirtualClock(on_advance=check_end)
    world = World(scenario, clock)
    gui = HeadlessGui(scenario, world, clock)
    mouse = Mouse(world)
    devices = {
        "time": VirtualTime(clock),
        "pyautogui": mouse,
        "keyboard": Keyboard(world),
        "turbo_fast_click": mouse.turbo_fast_click,
        "turbo_move_cursor": mouse.turbo_move_cursor,
    }

    random_states = random.getstate(), np.random.get_state()
    random.seed(scenario.seed)
    np.random.seed(scenario.seed)
    previous_source = capture.set_source(world.grab)
    try:
        with tempfile.TemporaryDirectory() as folder:
            settings_path = os.path.join(folder, "user_settings.json")
            with open(settings_path, "w", encoding="utf-8") as f:
                json.dump(gui.get_settings(), f)
            changes = [
                *_device_changes(devices),
                *_isolation_changes(folder, settings_path),
                *_runtime_changes(gui, clock),
            ]
            with _patched(changes), clock:
                try:
                    loop.main_loop()
                    ended = "completed"
                except SimulationEnd as end:
                    ended = str(end)
                return Result(
                    ended=ended,
                    attacks=runtime.attacked_bases,
                    skipped=runtime.skipped_bases,
                    seconds=round(clock.now, 1),
                    events=world.events,
                    looted=records.loot_totals(),
                )
    finally:
        capture.set_source(previous_source)
        random.setstate(random_states[0])
        np.random.set_state(random_states[1])
