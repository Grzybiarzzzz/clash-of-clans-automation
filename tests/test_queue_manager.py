"""The queue: which mode runs next, when it moves on, and when it stops the bot."""

from unittest.mock import MagicMock

import pytest

from coc_bot import loop, queue_manager, runtime
from coc_bot.queue_manager import QueueManager, get_village_for_mode, schedule_with_task


class Village:
    """Scripted storages and village switching."""

    def __init__(self):
        self.main = {"success": True, "gold_percent": 0, "elixir_percent": 0, "de_percent": 0}
        self.builder = {"success": True, "gold_percent": 0, "elixir_percent": 0}
        self.switches = []
        self.can_switch = True

    def switch(self, target):
        self.switches.append(target)
        return self.can_switch


@pytest.fixture
def village():
    return Village()


@pytest.fixture
def clock(monkeypatch):
    clock = MagicMock(now=1000.0)
    monkeypatch.setattr(queue_manager.time, "time", lambda: clock.now)
    return clock


@pytest.fixture
def settings():
    return {"queue_mode": "smart", "smart_mode_config": {"main_base_mode": "SGoblin Farm"}}


@pytest.fixture
def queue(village, settings):
    gui = MagicMock(current_profile="SGoblin Farm")
    gui.get_settings.return_value = settings
    manager = QueueManager(gui)
    manager.set_callbacks(lambda: village.main, lambda: village.builder, village.switch)
    manager.start_queue()
    return manager


@pytest.mark.parametrize("mode, expected", [("Farming", "main"), ("Achievement Farm", "main"), ("BB Gold", "builder")])
def test_every_mode_belongs_to_a_village(mode, expected):
    assert get_village_for_mode(mode) == expected


def test_an_unknown_mode_is_an_error():
    with pytest.raises(ValueError):
        get_village_for_mode("Clan Games")


# --- smart mode ------------------------------------------------------------------------------


def test_smart_mode_farms_the_main_base_until_gold_and_elixir_are_full(queue, village):
    village.main.update(gold_percent=100, elixir_percent=99)
    assert queue.get_next_mode() == "SGoblin Farm"
    assert village.switches == []

    village.main.update(elixir_percent=100)
    assert queue.get_next_mode() == "BB Gold"
    assert village.switches == ["builder_base"]


def test_smart_mode_can_wait_for_dark_elixir(queue, village, settings):
    settings["smart_mode_config"]["storage_targets"] = {"wait_for_de": True, "de_threshold": 50}
    village.main.update(gold_percent=100, elixir_percent=100, de_percent=49)
    assert queue.get_next_mode() == "SGoblin Farm"

    village.main.update(de_percent=50)
    assert queue.get_next_mode() == "BB Gold"


def test_unreadable_storages_do_not_end_the_main_base_phase(queue, village):
    village.main.update(success=False, gold_percent=100, elixir_percent=100)

    assert queue.get_next_mode() == "SGoblin Farm"


@pytest.mark.parametrize("gold, elixir, mode", [(91, 30, "BB Elixir"), (90, 30, "BB Gold"), (10, 90, "BB Gold")])
def test_the_builder_base_mode_follows_the_gold_to_elixir_ratio(queue, village, gold, elixir, mode):
    village.main.update(gold_percent=100, elixir_percent=100)
    village.builder.update(gold_percent=gold, elixir_percent=elixir)

    assert queue.get_next_mode() == mode


def test_smart_mode_stays_on_the_main_base_when_the_switch_fails(queue, village):
    village.main.update(gold_percent=100, elixir_percent=100)
    village.can_switch = False

    assert queue.get_next_mode() == "SGoblin Farm"
    assert queue.current_village == "main"


def test_smart_mode_stops_the_bot_when_the_builder_base_is_full(queue, village):
    queue.current_village = "builder"
    village.builder.update(gold_percent=100, elixir_percent=100)

    assert queue.get_next_mode() is None
    queue.gui.stop_bot.assert_called_once_with()


def test_smart_mode_can_end_with_achievement_farming_for_a_limited_time(queue, village, settings, clock):
    settings["smart_mode_config"]["after_bb_behavior"] = "achievement_farm"
    settings["achievement_farm_end_config"] = {"duration_minutes": 20}
    queue.current_village = "builder"
    village.builder.update(gold_percent=100, elixir_percent=100)

    assert queue.get_next_mode() == "Achievement Farm"
    assert village.switches == ["main"]
    clock.now += 19 * 60
    assert queue.get_next_mode() == "Achievement Farm"
    clock.now += 60
    assert queue.get_next_mode() is None
    queue.gui.stop_bot.assert_called_once_with()


# --- manual mode -----------------------------------------------------------------------------


@pytest.fixture
def manual(settings):
    settings["queue_mode"] = "manual"
    settings["manual_mode_schedule"] = [
        {"mode": "SBarb Farm", "condition_type": "time", "time_minutes": 30},
        {"mode": "BB Gold", "condition_type": "storage", "storage_target": {"gold": 80, "elixir": 50}},
    ]
    return settings


def test_manual_tasks_run_in_order_until_their_conditions_are_met(queue, village, manual, clock):
    assert queue.get_next_mode() == "SBarb Farm"
    clock.now += 29 * 60
    assert queue.get_next_mode() == "SBarb Farm"

    clock.now += 60
    assert queue.get_next_mode() == "BB Gold"
    assert village.switches == ["builder_base"]

    village.builder.update(gold_percent=80, elixir_percent=49)
    assert queue.get_next_mode() == "BB Gold"
    village.builder.update(elixir_percent=50)
    assert queue.get_next_mode() is None
    queue.gui.stop_bot.assert_called_once_with()


def test_each_timed_task_gets_its_full_time(queue, manual, clock):
    manual["manual_mode_schedule"] = [
        {"mode": "SBarb Farm", "time_minutes": 10},
        {"mode": "BB Gold", "time_minutes": 10},
    ]
    queue.get_next_mode()
    clock.now += 600
    assert queue.get_next_mode() == "BB Gold"
    clock.now += 599
    assert queue.get_next_mode() == "BB Gold"
    clock.now += 1
    assert queue.get_next_mode() is None


def test_an_unreadable_storage_does_not_complete_a_task(queue, village, manual):
    manual["manual_mode_schedule"] = [{"mode": "Farming", "condition_type": "storage", "storage_target": {"gold": 0}}]
    village.main["success"] = False

    assert queue.get_next_mode() == "Farming"


def test_a_restarted_queue_begins_with_the_first_task(queue, manual):
    queue.current_task_index = 1
    queue.current_village = "builder"

    queue.start_queue()

    assert queue.get_next_mode() == "SBarb Farm"


# --- the schedule editor ---------------------------------------------------------------------


def test_main_base_modes_cannot_follow_each_other_except_achievement_farm(queue):
    def valid(*modes):
        return queue.validate_manual_schedule([{"mode": mode} for mode in modes])[0]

    assert valid() and valid("Farming") and valid("Farming", "BB Gold", "SBarb Farm")
    assert valid("Farming", "Achievement Farm")
    assert not valid("Farming", "SBarb Farm")
    assert not valid("Farming", "Clan Games")


def test_a_task_that_fails_validation_never_reaches_the_schedule():
    schedule = [{"mode": "Farming"}]

    assert schedule_with_task(schedule, {"mode": "SBarb Farm"}) == [{"mode": "Farming"}, {"mode": "SBarb Farm"}]
    assert schedule_with_task(schedule, {"mode": "BB Gold"}, 0) == [{"mode": "BB Gold"}]
    assert schedule == [{"mode": "Farming"}]


# --- the loop --------------------------------------------------------------------------------


@pytest.fixture
def queue_loop(bot, queue, village, manual, monkeypatch):
    """The main loop with a queue; ends at the first attack or when nothing is left to do."""
    bot.bot_running, bot.bot_paused = True, False
    bot.get_settings.return_value = {**manual, "queue_enabled": True}
    queue.gui = bot
    monkeypatch.setattr(runtime, "queue_manager", queue)
    monkeypatch.setattr(runtime, "break_time", None)
    monkeypatch.setattr(loop, "detect_return_home_button", lambda quiet=False: None)

    def sleep(seconds):
        if runtime.paused:
            runtime.running = False  # end the test once the bot is paused

    monkeypatch.setattr(loop.time, "sleep", sleep)
    return bot


def test_a_failed_village_switch_pauses_the_bot_and_keeps_the_task(queue_loop, queue, village, manual):
    queue.current_village = "builder"
    village.can_switch = False

    loop._run_attack_cycles()

    assert queue_loop.bot_paused is True
    queue_loop.stop_bot.assert_not_called()  # stopping would clear the schedule
    assert queue.current_task_index == 0


def test_a_completed_queue_ends_the_loop(queue_loop, queue, manual):
    queue.current_task_index = len(manual["manual_mode_schedule"])
    queue.queue_active = True
    queue_loop.stop_bot.side_effect = lambda: setattr(queue_loop, "bot_running", False)

    loop._run_attack_cycles()

    assert runtime.running is False
    assert runtime.paused is False
