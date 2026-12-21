"""Commands travel from the Discord controller process to the bot through a file."""

import asyncio
import importlib
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from coc_bot import controls, discord_commands, runtime, settings_file


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


# --- the file --------------------------------------------------------------------------------


def test_each_command_is_read_once_and_in_order():
    reader = discord_commands.CommandReader()
    discord_commands.send("pause")
    discord_commands.send("set", key="min_resources", value=5)

    assert reader.new_commands() == [{"action": "pause"}, {"action": "set", "key": "min_resources", "value": 5}]
    assert reader.new_commands() == []


def test_commands_from_before_the_bot_was_opened_are_ignored():
    discord_commands.send("stop")

    assert discord_commands.CommandReader().new_commands() == []


def test_a_half_written_command_waits_until_it_is_complete(workdir):
    reader = discord_commands.CommandReader()
    path = workdir / "data" / "discord_commands.jsonl"
    path.parent.mkdir()
    path.write_text('{"action": "st')
    assert reader.new_commands() == []

    path.write_text('{"action": "stop"}\n')
    assert reader.new_commands() == [{"action": "stop"}]


def test_garbage_is_skipped(workdir):
    reader = discord_commands.CommandReader()
    (workdir / "data").mkdir()
    (workdir / "data" / "discord_commands.jsonl").write_text('x\n[1]\n{"action": "stop"}\n')

    assert reader.new_commands() == [{"action": "stop"}]


def test_a_recreated_file_is_read_from_its_start(workdir):
    reader = discord_commands.CommandReader()
    discord_commands.send("set", key="min_resources", value=5)
    reader.new_commands()
    (workdir / "data" / "discord_commands.jsonl").unlink()
    discord_commands.send("stop")

    assert reader.new_commands() == [{"action": "stop"}]


# --- the bot side ----------------------------------------------------------------------------


@pytest.fixture
def gui(bot):
    bot.bot_running = True
    bot.bot_paused = False

    def toggle():
        bot.bot_paused = not bot.bot_paused

    bot.toggle_pause.side_effect = toggle
    return bot


def test_start_works_while_no_bot_loop_is_running(gui):
    gui.bot_running = False

    controls.run_discord_command({"action": "start"})

    gui.start_bot.assert_called_once_with()


def test_stop_ends_the_bot_loop(gui):
    controls.run_discord_command({"action": "stop"})

    assert runtime.running is False
    gui.stop_bot.assert_called_once_with()


def test_pause_and_resume(gui):
    controls.run_discord_command({"action": "pause"})
    assert runtime.paused is True
    controls.run_discord_command({"action": "resume"})
    assert runtime.paused is False


@pytest.mark.parametrize(
    "running, paused, action",
    [(True, False, "start"), (True, False, "resume"), (False, True, "stop"), (False, True, "resume")],
)
def test_commands_that_do_not_fit_the_state_do_nothing(gui, running, paused, action):
    gui.bot_running, gui.bot_paused = running, paused

    controls.run_discord_command({"action": action})

    for method in (gui.start_bot, gui.stop_bot, gui.toggle_pause):
        method.assert_not_called()


def test_set_takes_the_same_path_as_the_web_panel(gui):
    controls.run_discord_command({"action": "set", "key": "min_resources", "value": 700_000})

    runtime.state_manager.set.assert_called_once_with("min_resources", 700_000)


def test_polling_survives_a_failing_command(gui, monkeypatch):
    controls.start_discord_command_polling()
    poll = runtime.root.after.call_args.args[1]
    monkeypatch.setattr(controls, "run_discord_command", MagicMock(side_effect=RuntimeError("boom")))
    discord_commands.send("pause")

    poll()

    assert runtime.root.after.call_count == 2  # the next check is scheduled


# --- the controller side ---------------------------------------------------------------------


@pytest.fixture
def controller(monkeypatch):
    """discord_controller with a stub discord library whose command decorators do nothing."""
    keep = lambda *a, **k: lambda function: function  # noqa: E731
    bot = SimpleNamespace(command=keep, event=lambda function: function, run=MagicMock())
    commands = SimpleNamespace(Bot=lambda **kwargs: bot)
    discord = MagicMock(name="discord", ext=SimpleNamespace(commands=commands))
    monkeypatch.setitem(sys.modules, "discord", discord)
    monkeypatch.setitem(sys.modules, "discord.ext", discord.ext)
    monkeypatch.delitem(sys.modules, "discord_controller", raising=False)
    module = importlib.import_module("discord_controller")
    monkeypatch.setattr(module, "AUTHORIZED_USERS", [1])
    monkeypatch.setattr(module, "send_discord_debug_log", lambda *a, **k: None)
    yield module
    sys.modules.pop("discord_controller", None)


def message(author=1):
    return SimpleNamespace(author=SimpleNamespace(id=author, name="someone"), send=AsyncMock())


@pytest.mark.parametrize("name", ["start", "stop", "pause", "resume"])
def test_the_controller_passes_commands_on_without_knowing_the_bots_state(controller, name):
    reader = discord_commands.CommandReader()

    asyncio.run(getattr(controller, f"{name}_bot")(message()))

    assert reader.new_commands() == [{"action": name}]


def test_set_converts_the_value_and_sends_only_that_setting(controller):
    reader = discord_commands.CommandReader()

    asyncio.run(controller.set_setting(message(), "min_resources", "900000"))
    asyncio.run(controller.set_setting(message(), "auto_pause_enabled", "on"))
    asyncio.run(controller.set_setting(message(), "min_resources", "many"))

    assert reader.new_commands() == [
        {"action": "set", "key": "min_resources", "value": 900_000},
        {"action": "set", "key": "auto_pause_enabled", "value": True},
    ]


def test_strangers_cannot_send_commands(controller):
    reader = discord_commands.CommandReader()

    asyncio.run(controller.stop_bot(message(author=2)))
    asyncio.run(controller.set_setting(message(author=2), "min_resources", "1"))

    assert reader.new_commands() == []


def test_the_controller_shows_the_bots_current_settings(controller):
    settings_file.save(
        {
            "current_profile": "Farming",
            "reinforcements_enabled": False,
            "profiles": {"Farming": {"min_resources": 123, "reinforcements_enabled": True}},
        }
    )

    controller.load_settings()

    assert controller.remote_settings["min_resources"] == 123
    assert controller.remote_settings["reinforcements_enabled"] is False
