"""The attack CSV files: written by the bot, read by the GUI totals, the plots and the web charts."""

from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest

from coc_bot import records, session
from coc_bot.gui import stats_panel

LOOT = {"gold": 400_000, "elixir": 300_000, "dark_elixir": 2_000}


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


def write(path, *lines):
    records.append_row(path, ["header"], [])  # creates the folder
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def test_the_first_loot_on_a_fresh_clone_is_saved_with_a_header(bot, workdir):
    session.save_loot_data(LOOT, 1)
    session.save_loot_data(LOOT, 2)

    lines = (workdir / "data" / "loot_tracking.csv").read_text().splitlines()
    assert lines[0] == "timestamp,attack_number,gold,elixir,dark_elixir,total_loot"
    assert len(lines) == 3
    assert lines[1].endswith(",1,400000,300000,2000,900000")


def test_the_totals_add_up_what_the_bot_saved(bot):
    assert records.loot_totals() == {"gold": 0, "elixir": 0, "dark_elixir": 0}

    session.save_loot_data(LOOT, 1)
    session.save_loot_data(LOOT, 2)

    assert records.loot_totals() == {"gold": 800_000, "elixir": 600_000, "dark_elixir": 4_000}


def test_rows_from_older_versions_and_damaged_rows_do_not_stop_the_reader():
    write(
        records.SBARB_CSV,
        "Loop #,Duration (seconds),Timestamp",
        "1,30.07,2025-10-30 20:00:00",
        "2,25.00,2026-02-01 20:00:00,Monolith,Success",
        "3,oops,2026-02-01 20:01:00,,Success",
        "4,2",
    )
    write(
        records.BB_GOLD_CSV,
        "Loop #,Duration (seconds),Stars,Timestamp",
        "1,30.0,2,2026-01-02 10:00:00",
        "2,40.0,3,Baby Dragons,2026-01-03 10:00:00",
    )

    assert [(row["seconds"], row["outcome"]) for row in records.read_sbarb()] == [(30.07, ""), (25.0, "Success")]
    assert [(row["time"].day, row["stars"]) for row in records.read_bb_gold()] == [(2, 2), (3, 3)]


def test_the_history_has_one_summary_per_day():
    write(
        records.SBARB_CSV,
        "Loop #,Duration (seconds),Timestamp,Building Destroyed,Outcome",
        "1,10,2026-02-01 20:00:00,,Success",
        "2,20,2026-02-01 21:00:00,,Failed (timeout)",
        "3,60,2026-02-01 22:00:00,,Success",
        "1,12,2026-01-31 23:59:59",
    )

    history = records.history()

    assert history["unit"] == "day"
    assert history["sbarb"] == [
        {"date": "2026-01-31", "attacks": 1, "median_seconds": 12, "success_rate": None},
        {"date": "2026-02-01", "attacks": 3, "median_seconds": 20, "success_rate": 0.6667},
    ]
    assert history["loot"] == [] and history["bb_gold"] == []


def test_the_history_can_be_limited_to_recent_days():
    now = datetime.now()
    rows = [f"{(now - timedelta(days=age)):{records.TIMESTAMP_FORMAT}},1,10,20,1,130" for age in (0, 6, 7)]
    write(records.LOOT_CSV, ",".join(records.LOOT_COLUMNS), *rows)

    assert len(records.history(days=7)["loot"]) == 2
    assert len(records.history(days=1)["loot"]) == 1
    assert len(records.history()["loot"]) == 3


def test_a_long_history_is_summarised_per_week():
    write(
        records.LOOT_CSV,
        ",".join(records.LOOT_COLUMNS),
        "2026-01-05 10:00:00,1,10,20,1,130",  # Monday
        "2026-01-11 10:00:00,2,10,20,1,130",  # Sunday of the same week
        "2026-01-12 10:00:00,3,10,20,1,130",
        "2026-06-03 10:00:00,1,10,20,1,130",
    )

    history = records.history()

    assert history["unit"] == "week"
    assert [(week["date"], week["attacks"]) for week in history["loot"]] == [
        ("2026-01-05", 2),
        ("2026-01-12", 1),
        ("2026-06-01", 1),
    ]


# --- the statistics panel --------------------------------------------------------------------


@pytest.fixture
def panel():
    class Panel(stats_panel.StatsPanelMixin):
        total_gold = total_elixir = total_dark_elixir = attacks_with_loot = 0

    panel = Panel()
    panel.state_manager = MagicMock()
    panel.log_message = MagicMock()
    for name in ("gold", "elixir", "dark_elixir", "attacks", "avg_gold", "avg_elixir", "avg_dark"):
        setattr(panel, f"{name}_label", MagicMock())
    return panel


def test_the_web_panel_receives_the_session_loot_and_the_reset(panel):
    panel.update_loot_stats(LOOT)
    panel.update_loot_stats(LOOT)
    panel.state_manager.update.assert_called_with(
        {"gold_looted": 800_000, "elixir_looted": 600_000, "de_looted": 4_000}
    )

    panel.reset_loot_stats()
    panel.state_manager.update.assert_called_with({"gold_looted": 0, "elixir_looted": 0, "de_looted": 0})


def test_the_web_panel_receives_the_skipped_bases(panel):
    panel.update_skipped_stats(3, 1)

    panel.state_manager.set.assert_called_once_with("bases_skipped", 3)


def test_plotting_works_with_the_columns_the_bot_writes(panel, bot, monkeypatch):
    show = MagicMock()
    stats_panel.plt.switch_backend("Agg")
    monkeypatch.setattr(stats_panel.plt, "show", show)
    session.save_loot_data(LOOT, 1)

    panel.show_statistics()

    show.assert_called_once()
    stats_panel.plt.close("all")


def test_plotting_without_records_says_so(panel):
    panel.show_statistics()

    assert "No data to plot" in panel.log_message.call_args.args[0]
