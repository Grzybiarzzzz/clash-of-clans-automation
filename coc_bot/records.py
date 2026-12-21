"""The CSV files with attack records: where they are, how rows are added and how they are read back.

Older versions of the bot wrote fewer columns, so files can mix row lengths under the header
of the oldest version. The readers go by position and row length, not by the header.
"""

import csv
import os
from collections import defaultdict
from datetime import datetime, timedelta
from statistics import mean, median

LOOT_CSV = os.path.join("data", "loot_tracking.csv")
SBARB_CSV = os.path.join("data", "sbarb_time.csv")
BB_GOLD_CSV = os.path.join("data", "bb_gold_time.csv")

LOOT_COLUMNS = ["timestamp", "attack_number", "gold", "elixir", "dark_elixir", "total_loot"]
SBARB_COLUMNS = ["Loop #", "Duration (seconds)", "Timestamp", "Building Destroyed", "Outcome"]
BB_GOLD_COLUMNS = ["Loop #", "Duration (seconds)", "Stars", "Troop Mode", "Timestamp"]

TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"


def append_row(path, columns, row):
    """Add one row, creating the file with its header (and the data folder) when needed."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    is_new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if is_new:
            writer.writerow(columns)
        writer.writerow(row)


def _parsed_rows(path, parse):
    """``parse(row)`` for every data row; rows it cannot parse are left out."""
    records = []
    try:
        with open(path, newline="", encoding="utf-8", errors="replace") as f:
            rows = csv.reader(f)
            next(rows, None)  # header
            for row in rows:
                try:
                    records.append(parse(row))
                except (ValueError, IndexError):
                    continue
    except FileNotFoundError:
        pass
    return records


def _time(text):
    return datetime.strptime(text, TIMESTAMP_FORMAT)


def read_loot():
    return _parsed_rows(
        LOOT_CSV,
        lambda row: {
            "time": _time(row[0]),
            "attack_number": int(row[1]),
            "gold": int(row[2]),
            "elixir": int(row[3]),
            "dark_elixir": int(row[4]),
        },
    )


def read_sbarb():
    return _parsed_rows(
        SBARB_CSV,
        lambda row: {
            "time": _time(row[2]),
            "seconds": float(row[1]),
            "outcome": row[4] if len(row) > 4 else "",
        },
    )


def read_bb_gold():
    # The timestamp is last; the troop mode was later inserted before it
    return _parsed_rows(
        BB_GOLD_CSV, lambda row: {"time": _time(row[-1]), "seconds": float(row[1]), "stars": int(row[2])}
    )


def loot_totals():
    """Everything ever looted, as {'gold', 'elixir', 'dark_elixir'}."""
    loot = read_loot()
    return {resource: sum(row[resource] for row in loot) for resource in ("gold", "elixir", "dark_elixir")}


WEEKLY_FROM_DAYS = 120  # longer histories are summarised per week: single days turn into noise


def history(days=None):
    """Summaries of the three files per day, or per week when they span a long time.

    ``days`` limits them to the most recent days; None means everything. Returns the unit
    ("day" or "week") and, for each file, one entry per day or week that has records. The
    date of a week is its Monday.
    """
    since = None if days is None else (datetime.now() - timedelta(days=days - 1)).date()
    files = {
        name: [row for row in rows if since is None or row["time"].date() >= since]
        for name, rows in (("loot", read_loot()), ("sbarb", read_sbarb()), ("bb_gold", read_bb_gold()))
    }
    dates = [row["time"].date() for rows in files.values() for row in rows]
    weekly = bool(dates) and (max(dates) - min(dates)).days >= WEEKLY_FROM_DAYS

    def loot(rows):
        return {resource: sum(row[resource] for row in rows) for resource in ("gold", "elixir", "dark_elixir")}

    def sbarb(rows):
        outcomes = [row["outcome"] for row in rows if row["outcome"]]
        return {
            "median_seconds": round(median(row["seconds"] for row in rows), 2),
            # None, not 0: records from before outcomes were logged say nothing about success
            "success_rate": round(outcomes.count("Success") / len(outcomes), 4) if outcomes else None,
        }

    def bb_gold(rows):
        return {
            "median_seconds": round(median(row["seconds"] for row in rows), 2),
            "average_stars": round(mean(row["stars"] for row in rows), 2),
        }

    def summarise(rows, summary):
        periods = defaultdict(list)
        for row in rows:
            day = row["time"].date()
            periods[day - timedelta(days=day.weekday()) if weekly else day].append(row)
        return [
            {"date": start.isoformat(), "attacks": len(rows), **summary(rows)}
            for start, rows in sorted(periods.items())
        ]

    return {
        "unit": "week" if weekly else "day",
        "loot": summarise(files["loot"], loot),
        "sbarb": summarise(files["sbarb"], sbarb),
        "bb_gold": summarise(files["bb_gold"], bb_gold),
    }
