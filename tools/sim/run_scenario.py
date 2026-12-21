"""Run the bot against recorded screens instead of the game and list what it did.

    python tools/sim/run_scenario.py tools/sim/scenarios/derank.json
    python tools/sim/run_scenario.py my_scenario.json --bot-output bot.log --json result.json

Works on any system, needs no game and finishes in seconds. See tools/sim/README.md.
"""

import argparse
import contextlib
import ctypes
import dataclasses
import json
import os
import sys
from unittest.mock import MagicMock

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
MARKS = {"scene": "~", "log": " ", "click": ">", "drag": ">", "key": ">", "scroll": ">"}


def prepare_imports():
    """The bot imports Windows-only libraries. The simulator replaces them, so elsewhere a stub will do."""
    sys.path.insert(0, ROOT)
    for name in ("keyboard", "pyautogui"):
        try:
            __import__(name)
        except Exception:  # not installed, or no display
            sys.modules[name] = MagicMock(name=name)
    if not hasattr(ctypes, "windll"):
        ctypes.windll = MagicMock(name="windll")


def show(result, show_log):
    for event in result.events:
        if event.kind == "log" and not show_log:
            continue
        leads_to = f"  => {event.leads_to}" if event.leads_to else ""
        print(f"{event.time:9.2f}  {event.scene:<20.20} {MARKS[event.kind]} {event.kind:<6} {event.detail}{leads_to}")
    print(f"\nEnded: {result.ended} after {result.seconds:g} s of game time")
    print(f"Attacks: {result.attacks}, skipped bases: {result.skipped}")
    if any(result.looted.values()):
        print("Loot recorded: " + ", ".join(f"{name} {amount:,}" for name, amount in result.looted.items()))


def main():
    parser = argparse.ArgumentParser(description="Run the bot against recorded screens and list what it did.")
    parser.add_argument("scenario", help="path to a scenario file")
    parser.add_argument("--log", action="store_true", help="also show the messages the bot writes to its log")
    parser.add_argument("--bot-output", metavar="FILE", help="save everything the bot prints to FILE")
    parser.add_argument("--json", metavar="FILE", help="save the result to FILE as JSON")
    args = parser.parse_args()
    for name in ("scenario", "bot_output", "json"):  # before the working directory changes
        if getattr(args, name):
            setattr(args, name, os.path.abspath(getattr(args, name)))

    prepare_imports()
    os.chdir(ROOT)  # the bot loads its templates by relative path
    from tools.sim import session
    from tools.sim.world import ScenarioError, load_scenario

    try:
        scenario = load_scenario(args.scenario)
        with open(args.bot_output or os.devnull, "w", encoding="utf-8") as output:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                result = session.run(scenario)
    except (ScenarioError, OSError, json.JSONDecodeError) as e:
        sys.exit(f"Error: {e}")

    show(result, args.log)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(dataclasses.asdict(result), f, indent=2)
    return 0 if result.ended == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
