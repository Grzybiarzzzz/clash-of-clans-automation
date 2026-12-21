"""Switching to the profile whose storage capacities fit the resources on screen."""

import pytest

from coc_bot import profiles

SMALL = {"max_gold_storage": 4_000_000, "max_elixir_storage": 4_000_000, "max_dark_elixir_storage": 80_000}
LARGE = {"max_gold_storage": 18_000_000, "max_elixir_storage": 14_000_000, "max_dark_elixir_storage": 240_000}


@pytest.fixture
def gui(bot):
    bot.current_profile = "Small account"
    bot.profiles = {"Small account": SMALL, "Large account": LARGE}
    return bot


def test_resources_above_the_current_capacity_switch_to_the_profile_they_fill(gui):
    assert profiles.auto_switch_profile_if_needed(17_900_000, 13_900_000, 100_000) is True

    gui.profile_var.set.assert_called_once_with("Large account")
    gui.apply_current_profile.assert_called_once_with(silent=True)


@pytest.mark.parametrize(
    "resources",
    [
        (3_900_000, 3_900_000, 79_000),  # full, but it fits the current profile
        (9_000_000, 9_000_000, 100_000),  # does not fit, but no other profile would be nearly full
        (19_000_000, 15_000_000, 100_000),  # fits no profile
    ],
)
def test_the_profile_stays_when_no_other_one_explains_the_resources(gui, resources):
    assert profiles.auto_switch_profile_if_needed(*resources) is False
    gui.apply_current_profile.assert_not_called()


def test_the_builder_base_is_judged_by_gold_and_elixir_only(gui):
    name, score, reason = profiles.find_best_matching_profile(17_900_000, 13_900_000)

    assert name == "Large account"
    assert "both resources match" in reason


def test_profiles_without_their_own_capacities_never_switch(gui):
    """The GUI stores capacities globally, so this is the usual case."""
    gui.profiles = {"Small account": {}, "Large account": {}}

    assert profiles.auto_switch_profile_if_needed(18_000_000, 14_000_000, 240_000) is False
