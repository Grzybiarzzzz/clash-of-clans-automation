"""The simulated game: a set of screens, and the mouse and keyboard that lead from one to the next."""

import json
import os
from collections import namedtuple
from dataclasses import dataclass, field

from PIL import Image

SIZE = (2560, 1440)
CLICK_TOLERANCE = 10  # pixels the pointer may move between press and release and still click
CAPTURE_SECONDS = 0.03  # what one screen capture costs in virtual time
MAX_TIMED_CHANGES = 1000  # in one go; more means the timers of the scenario run in circles

Point = namedtuple("Point", "x y")


class ScenarioError(ValueError):
    """The scenario file is wrong; the message says where."""


@dataclass
class Transition:
    """Leads to another scene on a click inside ``click``, on ``key``, or ``after`` some seconds."""

    go: str
    click: tuple = None
    key: str = None
    after: float = None


@dataclass
class Scene:
    image: Image.Image
    transitions: list = field(default_factory=list)


@dataclass
class Event:
    """Something the bot did (click, drag, key, scroll), said (log), or that happened to it (scene)."""

    time: float
    kind: str
    detail: str
    scene: str
    leads_to: str = None


@dataclass
class Scenario:
    scenes: dict
    start: str
    profile: str = "Custom"
    settings: dict = field(default_factory=dict)
    attacks: int = 1  # stop after this many completed attacks
    time_limit: float = 900.0  # virtual seconds
    seed: int = 1

    def __post_init__(self):
        if self.start not in self.scenes:
            raise ScenarioError(f"start: there is no scene '{self.start}'")
        for name, scene in self.scenes.items():
            if scene.image.size != SIZE:
                raise ScenarioError(f"scene '{name}': the screen must be {SIZE[0]}x{SIZE[1]}, not {scene.image.size}")
            for transition in scene.transitions:
                if transition.go not in self.scenes:
                    raise ScenarioError(f"scene '{name}': leads to an unknown scene '{transition.go}'")
                triggers = [t for t in (transition.click, transition.key, transition.after) if t is not None]
                if len(triggers) != 1:
                    raise ScenarioError(f"scene '{name}': a transition needs exactly one of click, key and after")
                if transition.after is not None and transition.after <= 0:
                    raise ScenarioError(f"scene '{name}': 'after' must be more than 0 seconds")


def load_scenario(path):
    """Read a scenario file. Its format is described in tools/sim/README.md."""
    folder = os.path.dirname(os.path.abspath(path))
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    scenes = {}
    for name, scene in _take(data, "scenes", path).items():
        transitions = []
        for entry in scene.pop("on", []):
            click = entry.pop("click", None)
            transitions.append(
                Transition(
                    go=_take(entry, "go", f"scene '{name}'"),
                    click=None if click is None else _region(click, name),
                    key=entry.pop("key", None),
                    after=entry.pop("after", None),
                )
            )
            _reject_leftovers(entry, f"scene '{name}'")
        scenes[name] = Scene(_compose(scene, folder, name), transitions)
        _reject_leftovers(scene, f"scene '{name}'")
    known = {key: data.pop(key) for key in list(data) if key in Scenario.__dataclass_fields__}
    data.pop("description", None)
    _reject_leftovers(data, path)
    if "start" not in known:
        raise ScenarioError(f"{path}: 'start' is missing")
    return Scenario(scenes=scenes, **known)


def _take(data, key, where):
    if key not in data:
        raise ScenarioError(f"{where}: '{key}' is missing")
    return data.pop(key)


def _reject_leftovers(data, where):
    if data:
        raise ScenarioError(f"{where}: unknown entry {', '.join(map(repr, data))}")


def _region(values, name):
    if len(values) != 4 or values[0] > values[2] or values[1] > values[3]:
        raise ScenarioError(f"scene '{name}': a click region is [left, top, right, bottom], not {values}")
    return tuple(values)


def _compose(scene, folder, name):
    """The screen of a scene: a screenshot, or a plain background, with optional patches on top."""

    def open_image(path):
        try:
            with Image.open(os.path.join(folder, path)) as image:
                return image.convert("RGB")
        except OSError as e:
            raise ScenarioError(f"scene '{name}': {e}") from e

    screen = open_image(scene.pop("image")) if "image" in scene else Image.new("RGB", SIZE, (90, 120, 70))
    for patch in scene.pop("patches", []):
        if "fill" in patch:
            region = _region(_take(patch, "region", f"scene '{name}'"), name)
            screen.paste(tuple(patch.pop("fill")), region)
        else:
            screen.paste(open_image(_take(patch, "image", f"scene '{name}'")), tuple(_take(patch, "at", name)))
        _reject_leftovers(patch, f"scene '{name}'")
    return screen


class World:
    """Which scene is on screen, and everything that happened so far."""

    def __init__(self, scenario, clock):
        self.scenario = scenario
        self.clock = clock
        self.scene = scenario.start
        self.entered = 0.0
        self.events = []

    def record(self, kind, detail, leads_to=None):
        self.events.append(Event(round(self.clock.now, 3), kind, detail, self.scene, leads_to))

    def _enter(self, scene, at):
        self.scene = scene
        self.entered = at

    def _transitions(self):
        return self.scenario.scenes[self.scene].transitions

    def update(self):
        """Follow the timed transitions that are due."""
        for _ in range(MAX_TIMED_CHANGES):
            timed = [t for t in self._transitions() if t.after is not None]
            due = min(timed, key=lambda t: t.after, default=None)
            if due is None or self.entered + due.after > self.clock.now:
                return
            at = self.entered + due.after
            self.events.append(Event(round(at, 3), "scene", f"after {due.after:g} s", self.scene, due.go))
            self._enter(due.go, at)
        raise ScenarioError(f"scene '{self.scene}': the timed transitions run in circles")

    def _act(self, kind, detail, matches):
        self.update()
        target = next((t.go for t in self._transitions() if matches(t)), None)
        self.record(kind, detail, target)
        if target is not None:
            self._enter(target, self.clock.now)

    def click(self, x, y):
        def hit(transition):
            region = transition.click
            return region is not None and region[0] <= x <= region[2] and region[1] <= y <= region[3]

        self._act("click", f"({x}, {y})", hit)

    def press(self, key):
        self._act("key", str(key), lambda transition: transition.key == str(key))

    def note(self, kind, detail):
        self.update()
        self.record(kind, detail)

    def grab(self, region=None):
        """Screen source for ``coc_bot.vision.capture``."""
        self.clock.sleep(CAPTURE_SECONDS)
        self.update()
        image = self.scenario.scenes[self.scene].image
        return image.crop(tuple(region)) if region else image.copy()


class Keyboard:
    """Stands in for the ``keyboard`` module."""

    def __init__(self, world):
        self._world = world

    def send(self, key):
        self._world.press(key)

    def unhook_all(self):
        pass


class Mouse:
    """Stands in for the ``pyautogui`` module and the SendInput clicks, with pyautogui's own timing."""

    PAUSE = 0.1  # pyautogui waits this long after every call
    MINIMUM_DURATION = 0.1  # and treats shorter movements as jumps
    FAILSAFE = False

    class FailSafeException(Exception):
        pass

    def __init__(self, world):
        self._world = world
        self._at = Point(SIZE[0] // 2, SIZE[1] // 2)
        self._path = None  # positions since the button went down

    # --- the parts of pyautogui the bot uses ---

    def position(self):
        return self._at

    def moveTo(self, x, y, duration=0.0, tween=None):
        if duration > self.MINIMUM_DURATION:
            self._world.clock.sleep(duration)
        self._move(x, y)
        self._pause()

    def click(self, x=None, y=None):
        if x is not None:
            self._move(x, y)
        self._world.click(*self._at)
        self._pause()

    def mouseDown(self):
        self._path = [self._at]
        self._pause()

    def mouseUp(self):
        self._release()
        self._pause()

    def drag(self, dx, dy, duration=0.0, button="left"):
        self._path = [self._at]
        if duration > self.MINIMUM_DURATION:
            self._world.clock.sleep(duration)
        self._move(self._at.x + dx, self._at.y + dy)
        self._release()
        self._pause()

    def scroll(self, clicks):
        self._world.note("scroll", f"{clicks} at ({self._at.x}, {self._at.y})")
        self._pause()

    def screenshot(self, region=None):
        if region:  # pyautogui takes left, top, width, height
            region = (region[0], region[1], region[0] + region[2], region[1] + region[3])
        return self._world.grab(region)

    def keyUp(self, key):
        self._pause()

    @staticmethod
    def easeOutQuad(n):
        return n

    easeInOutQuad = easeOutQuad

    # --- coc_bot.input.win32, which has no pauses of its own ---

    def turbo_move_cursor(self, x, y):
        self._move(x, y)

    def turbo_fast_click(self):
        self._world.click(*self._at)

    # ---

    def _pause(self):
        self._world.clock.sleep(self.PAUSE)

    def _move(self, x, y):
        self._at = Point(int(x), int(y))
        if self._path is not None:
            self._path.append(self._at)

    def _release(self):
        if self._path is None:
            return  # a release without a press, as after an interrupted routine
        path, self._path = self._path, None
        start = path[0]
        if all(abs(p.x - start.x) <= CLICK_TOLERANCE and abs(p.y - start.y) <= CLICK_TOLERANCE for p in path):
            self._world.click(*self._at)
        else:
            via = f" through {len(path) - 2} points" if len(path) > 2 else ""
            self._world.note("drag", f"({start.x}, {start.y}) to ({self._at.x}, {self._at.y}){via}")
