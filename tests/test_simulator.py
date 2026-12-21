"""Whole attacks through the real main loop, played by the simulator in tools/sim."""

import json
import os
import threading

import pytest
from PIL import Image

import config
from coc_bot import records, runtime
from coc_bot.attacks import common
from coc_bot.vision import capture
from tests.bot_fakes import to_pil
from tests.ocr_synth import compose_for_region
from tools.sim import session
from tools.sim.clock import VirtualClock
from tools.sim.world import SIZE, Scenario, ScenarioError, Scene, Transition, load_scenario

DERANK = os.path.join("tools", "sim", "scenarios", "derank.json")
REFERENCE = os.path.join("screenshots", "reference")
RETURN_HOME = (1160, 1170, 1400, 1274)
END_BATTLE = (40, 1105, 245, 1151)
SKIP = (2284, 996, 2484, 1196)


def screen(*patches, numbers=()):
    """A plain screen with template images at positions and numbers in the regions the bot reads."""
    image = Image.new("RGB", SIZE, (70, 95, 60))
    for path, at in patches:
        image.paste(Image.open(path).convert("RGB"), at)
    for context, value, region in numbers:
        image.paste(to_pil(compose_for_region(context, value, region)), region[:2])
    return image


def opponent(gold, elixir, *patches):
    return screen(
        (f"{REFERENCE}/attack/end_battle.png", END_BATTLE[:2]),
        ("assets/alt_hotkey_template.png", (522, 1273)),
        *patches,
        numbers=[("attack_screen", gold, config.GOLD_REGION), ("attack_screen", elixir, config.ELIXIR_REGION)],
    )


def home_village(gold, elixir, dark_elixir, *transitions):
    image = screen(
        (f"{REFERENCE}/reinforcements/army_button.png", (60, 1080)),
        numbers=[
            ("base_screen", gold, config.BASE_GOLD_REGION),
            ("base_screen", elixir, config.BASE_ELIXIR_REGION),
            ("base_dark_elixir", dark_elixir, config.BASE_DARK_ELIXIR_REGION),
        ],
    )
    return Scene(image, list(transitions))


@pytest.fixture
def farming():
    """A poor base, then a rich one with an air defense, whose battle ends 40 seconds after it appears."""
    battle_end = screen((f"{REFERENCE}/builder_base/return_home.png", RETURN_HOME[:2]))
    battle_end.paste((0, 0, 0), config.BLACK_BAR_REGION)
    for value, region in (
        (812_345, config.LOOT_GOLD_REGION),
        (745_678, config.LOOT_ELIXIR_REGION),
        (4_321, config.LOOT_DARK_ELIXIR_REGION),
    ):
        battle_end.paste(to_pil(compose_for_region("loot_screen", value, region)), region[:2])

    air_defense = f"{REFERENCE}/air_defenses/air_defense_level_10.png"
    air_defenses = [(air_defense, at) for at in ((900, 500), (1500, 500), (900, 850), (1500, 850))]
    scenes = {
        "home": home_village(5_000_000, 6_000_000, 100_000, Transition("menu", click=config.OPEN_GUI_BUTTON)),
        "menu": Scene(screen(), [Transition("army", click=(283, 960, 483, 1060))]),
        "army": Scene(screen(), [Transition("poor base", click=(2000, 1170, 2320, 1290))]),
        "poor base": Scene(opponent(101_000, 98_000), [Transition("clouds", click=SKIP)]),
        "clouds": Scene(screen(), [Transition("rich base", after=2)]),
        "rich base": Scene(
            opponent(912_345, 845_678, *air_defenses),
            [Transition("battle end", after=40)],
        ),
        "battle end": Scene(battle_end, [Transition("home after", click=RETURN_HOME)]),
        "home after": home_village(5_812_345, 6_745_678, 104_321, Transition("menu", click=config.OPEN_GUI_BUTTON)),
    }
    settings = {
        "min_resources": 1_000_000,
        "max_th_level": 18,
        "attack_side_mode": "random",
        "troop_counts": [3, 2, 0, 0, 0, 0, 0],
        "queen_ability_timing": 3,
        "king_ability_timing": 5,
        "warden_ability_timing": -1,
        "rc_ability_timing": 4,
    }
    return Scenario(scenes=scenes, start="home", profile="Farming", settings=settings, time_limit=150)


def test_derank_places_one_unit_and_surrenders():
    result = session.run(load_scenario(DERANK))

    assert (result.ended, result.attacks) == ("completed", 1)
    assert result.scenes == [
        "home",
        "attack menu",
        "army",
        "clouds",
        "opponent",
        "confirm surrender",
        "result",
        "home",
    ]
    on_the_battlefield = [e for e in result.of_kind("key", "click") if e.scene == "opponent"]
    assert [e.kind for e in on_the_battlefield] == ["key", "click", "click"]  # select, place, surrender


def test_a_normal_attack_skips_the_poor_base_and_farms_the_rich_one(farming):
    result = session.run(farming)

    assert (result.ended, result.attacks, result.skipped) == ("completed", 1, 1)
    assert result.scenes == [
        "home",
        "menu",
        "army",
        "poor base",
        "clouds",
        "rich base",
        "battle end",
        "home after",
    ]
    assert result.looted == {"gold": 812_345, "elixir": 745_678, "dark_elixir": 4_321}

    # Spells on the three first air defenses, then 3 + 2 troops, the siege machine and four heroes
    base = [e for e in result.of_kind("key", "click", "drag") if e.scene == "rich base"]
    camera = next(i for i, e in enumerate(base) if e.kind == "drag")
    spells, troops = base[:camera], base[camera + 1 :]
    assert len(spells) >= 9 and [e.kind for e in spells] == ["key", "click"] * (len(spells) // 2)
    assert sum(e.kind == "click" for e in troops) == 3 + 2 + 1 + 4


def test_hero_abilities_fire_after_their_configured_time(farming):
    result = session.run(farming)
    keys = common.prepare_hotkeys(alt_hotkeys=True)  # the simulated base shows the alternate troop bar

    def presses(key):
        return [e.time for e in result.of_kind("key") if e.detail == key]

    for hero, seconds in {"queen": 3, "king": 5, "rc": 4}.items():
        deployed, ability = presses(keys[hero])
        assert seconds <= ability - deployed < seconds + 1, hero
    assert len(presses(keys["warden"])) == 1  # its ability is switched off


def test_a_session_replays_identically():
    scenario = load_scenario(DERANK)

    assert session.run(scenario) == session.run(scenario)


def test_a_run_leaves_no_trace(monkeypatch):
    before = {name: value for name, value in vars(runtime).items() if not name.startswith("__")}
    files, threads, time_module = set(os.listdir()), threading.active_count(), common.time

    session.run(load_scenario(DERANK))

    assert {name: value for name, value in vars(runtime).items() if not name.startswith("__")} == before
    assert set(os.listdir()) == files
    assert threading.active_count() == threads
    assert common.time is time_module
    assert records.LOOT_CSV == os.path.join("data", "loot_tracking.csv")
    assert capture.set_source(None) is None


def test_a_bot_that_pauses_itself_ends_the_run(farming):
    for flag in ("eagle_artillery", "monolith", "xbow", "inferno_tower", "scattershot", "spell_tower"):
        farming.settings[f"achievement_scan_{flag}"] = False
    for flag in ("multi_archer_tower", "ricochet_cannon", "firespitter", "multi_gear_tower"):
        farming.settings[f"achievement_scan_{flag}"] = False
    farming.profile = "Achievement Farm"

    result = session.run(farming)

    assert (result.ended, result.attacks) == ("paused", 0)
    assert any("no building types are enabled" in e.detail for e in result.of_kind("log"))


def test_achievement_farm_does_not_count_a_skipped_base_as_an_attack(farming):
    farming.profile = "Achievement Farm"
    farming.time_limit = 15

    result = session.run(farming)

    assert (result.ended, result.attacks) == ("time limit", 0)
    assert result.skipped >= 1


# --- the clock ---------------------------------------------------------------------------------


def start_bot_thread(target):
    target.__module__ = "coc_bot.test"  # the clock only takes over threads of the bot
    threading.Thread(target=target, daemon=True).start()


def test_background_threads_wake_in_order_while_the_owner_sleeps():
    seen = []
    with VirtualClock() as clock:

        def ability(name, seconds):
            def wait():
                clock.sleep(seconds)
                seen.append((name, clock.now))

            return wait

        start_bot_thread(ability("late", 5))
        start_bot_thread(ability("early", 2))
        clock.sleep(1)
        assert seen == []
        clock.sleep(10)

    assert seen == [("early", 2), ("late", 5)]
    assert clock.now == 11


def test_leaving_the_clock_ends_sleeping_threads():
    threads = threading.active_count()
    reached = []
    with VirtualClock() as clock:

        def forever():
            while True:
                clock.sleep(1000)
                reached.append(clock.now)

        start_bot_thread(forever)

    assert reached == []
    assert threading.active_count() == threads


# --- scenario files ----------------------------------------------------------------------------


def write_scenario(tmp_path, **changes):
    data = {
        "start": "home",
        "scenes": {"home": {"on": [{"after": 1, "go": "away"}]}, "away": {}},
        **changes,
    }
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps(data))
    return path


def test_a_screenshot_with_a_patch_becomes_the_screen(tmp_path):
    Image.new("RGB", SIZE, (1, 2, 3)).save(tmp_path / "home.png")
    home = {"image": "home.png", "patches": [{"fill": [9, 9, 9], "region": [10, 10, 20, 20]}]}

    image = load_scenario(write_scenario(tmp_path, scenes={"home": home})).scenes["home"].image

    assert image.getpixel((0, 0)) == (1, 2, 3)
    assert image.getpixel((15, 15)) == (9, 9, 9)


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"start": "nowhere"}, "no scene 'nowhere'"),
        ({"atacks": 3}, "unknown entry 'atacks'"),
        ({"scenes": {"home": {"image": "missing.png"}}}, "missing.png"),
        ({"scenes": {"home": {"on": [{"key": "1", "go": "nowhere"}]}}}, "unknown scene 'nowhere'"),
        ({"scenes": {"home": {"on": [{"go": "home"}]}}}, "exactly one of click, key and after"),
        ({"scenes": {"home": {"on": [{"click": [5, 5], "go": "home"}]}}}, "left, top, right, bottom"),
        ({"scenes": {"home": {"on": [{"after": 0, "go": "home"}]}}}, "more than 0 seconds"),
    ],
)
def test_mistakes_in_a_scenario_are_explained(tmp_path, changes, message):
    with pytest.raises(ScenarioError, match=message):
        load_scenario(write_scenario(tmp_path, **changes))


def test_screens_of_another_size_are_refused(tmp_path):
    Image.new("RGB", (1920, 1080)).save(tmp_path / "home.png")

    with pytest.raises(ScenarioError, match="must be 2560x1440"):
        load_scenario(write_scenario(tmp_path, scenes={"home": {"image": "home.png"}}))
