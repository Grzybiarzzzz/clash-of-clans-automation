"""Auto-pause conditions, and the loop honouring them in every mode."""

import pytest

from coc_bot import loop, runtime, session, storages

FULL = {"gold": 18_000_000, "elixir": 14_000_000, "dark_elixir": 0}


@pytest.fixture
def settings(bot, monkeypatch):
    values = {"auto_pause_mode": "manual", "auto_pause_value": 2, "current_profile": "Farming"}
    bot.get_settings.return_value = values
    bot.current_profile = "Farming"
    monkeypatch.setattr(storages, "last_3_resources", {"main_base": [], "builder_base": []})
    monkeypatch.setattr(storages, "read_storage_values", lambda base_type="main_base": dict(FULL))
    monkeypatch.setattr(loop.time, "sleep", lambda seconds: None)
    return values


def test_manual_mode_never_pauses(settings):
    runtime.loop_count = 1000

    assert session.check_auto_pause() is False


@pytest.mark.parametrize("attacks, pauses", [(1, False), (2, True)])
def test_pause_after_a_number_of_attacks(settings, attacks, pauses):
    settings["auto_pause_mode"] = "loops"
    runtime.loop_count = attacks

    assert session.check_auto_pause() is pauses
    assert runtime.paused is pauses


@pytest.mark.parametrize("minutes, pauses", [(1, False), (3, True)])
def test_pause_after_a_time(settings, bot, minutes, pauses):
    settings["auto_pause_mode"] = "time"
    bot.auto_pause_start_time = session.time.time() - minutes * 60

    assert session.check_auto_pause() is pauses


def test_pause_when_the_selected_storages_are_full(settings):
    settings["auto_pause_mode"] = "storage_full"
    assert session.check_auto_pause() is True

    settings["storage_full_de"] = True  # dark elixir is empty
    assert session.check_auto_pause() is False


def test_an_untracked_check_does_not_count_as_a_reading(settings):
    settings["auto_pause_mode"] = "storage_full"

    session.check_auto_pause(track_storages=False)
    assert storages.last_3_resources["main_base"] == []

    session.check_auto_pause()
    assert len(storages.last_3_resources["main_base"]) == 1


@pytest.mark.parametrize("sgoblin", [False, True])
def test_evaluated_modes_pause_after_the_configured_number_of_attacks(settings, monkeypatch, sgoblin):
    settings["auto_pause_mode"] = "loops"
    routine = "perform_sgoblin_farm_attack" if sgoblin else "perform_normal_attack"
    monkeypatch.setattr(loop, routine, lambda: False)

    loop._run_evaluated_attack_cycle(sgoblin)
    assert runtime.paused is False
    loop._run_evaluated_attack_cycle(sgoblin)
    assert runtime.paused is True


# --- searching for a Builder Base opponent ---------------------------------------------------


@pytest.fixture
def bb_search(bot, monkeypatch):
    """A clock that only sleeping moves, and an opponent that appears after ``loads_after`` clicks on search."""

    class Search:
        now = 0.0
        clicks = []
        loads_after = 1

    search = Search()
    search.clicks = []
    monkeypatch.setattr(loop.time, "time", lambda: search.now)
    monkeypatch.setattr(loop.time, "sleep", lambda seconds: setattr(search, "now", search.now + seconds))
    monkeypatch.setattr(loop, "click_in_square", search.clicks.append)
    searches = lambda: search.clicks.count(loop.config.BB_SEARCH_BUTTON)  # noqa: E731
    monkeypatch.setattr(loop, "check_bb_attacker_text", lambda: searches() >= search.loads_after)
    return search


def test_a_builder_base_opponent_that_loads_on_a_retry_is_attacked(bb_search):
    bb_search.loads_after = 2

    assert loop._start_search(bb_elixir_mode=True, bb_gold_mode=False) is True


def test_no_attack_is_made_when_no_builder_base_opponent_ever_loads(bb_search):
    bb_search.loads_after = 1000

    assert loop._start_search(bb_elixir_mode=True, bb_gold_mode=False) is False
    assert bb_search.clicks[-1] == loop.config.BB_RETURN_BUTTON_GHOST


def test_builder_base_gold_searches_in_its_own_state_machine(bb_search):
    assert loop._start_search(bb_elixir_mode=False, bb_gold_mode=True) is True
    assert bb_search.clicks == []
