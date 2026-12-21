"""Loot statistics labels, CSV totals and the statistics window."""

from datetime import datetime, timedelta

import matplotlib.pyplot as plt

from coc_bot import records


class StatsPanelMixin:
    """Loot statistics labels, CSV totals and the statistics window. Mixin for BotGUI."""

    def update_loot_stats(self, loot_data):
        """Update loot statistics with new loot data"""
        self.total_gold += loot_data["gold"]
        self.total_elixir += loot_data["elixir"]
        self.total_dark_elixir += loot_data["dark_elixir"]
        self.attacks_with_loot += 1

        # Update labels
        self.gold_label.config(text=f"{self.total_gold:,}")
        self.elixir_label.config(text=f"{self.total_elixir:,}")
        self.dark_elixir_label.config(text=f"{self.total_dark_elixir:,}")
        self.attacks_label.config(text=str(self.attacks_with_loot))

        # Update averages
        if self.attacks_with_loot > 0:
            self.avg_gold_label.config(text=f"{self.total_gold // self.attacks_with_loot:,}")
            self.avg_elixir_label.config(text=f"{self.total_elixir // self.attacks_with_loot:,}")
            self.avg_dark_label.config(text=f"{self.total_dark_elixir // self.attacks_with_loot:,}")

        self._send_loot_to_web()

    def _send_loot_to_web(self):
        if self.state_manager:
            self.state_manager.update(
                {
                    "gold_looted": self.total_gold,
                    "elixir_looted": self.total_elixir,
                    "de_looted": self.total_dark_elixir,
                }
            )

    def update_skipped_stats(self, skipped_bases, attacked_bases):
        """Update skipped bases and skip/attack ratio statistics in the GUI."""
        self.skipped_bases = skipped_bases
        if attacked_bases > 0:
            skip_ratio = skipped_bases / attacked_bases
        else:
            skip_ratio = 0.0
        self.skip_ratio = skip_ratio
        if self.state_manager:
            self.state_manager.set("bases_skipped", skipped_bases)

    def reset_loot_stats(self):
        """Reset all loot statistics"""
        self.total_gold = 0
        self.total_elixir = 0
        self.total_dark_elixir = 0
        self.attacks_with_loot = 0
        self.skip_ratio = 0.0

        # Reset labels
        self.gold_label.config(text="0")
        self.elixir_label.config(text="0")
        self.dark_elixir_label.config(text="0")
        self.attacks_label.config(text="0")
        self.avg_gold_label.config(text="0")
        self.avg_elixir_label.config(text="0")
        self.avg_dark_label.config(text="0")
        self._send_loot_to_web()

        self.log_message("Loot statistics reset")

    def update_csv_totals(self):
        """Read the loot records and update total plundered stats in the GUI."""
        totals = records.loot_totals()
        self.csv_gold = totals["gold"]
        self.csv_elixir = totals["elixir"]
        self.csv_dark_elixir = totals["dark_elixir"]
        self.csv_gold_label.config(text=f"Total Gold: {self.csv_gold:,}")
        self.csv_elixir_label.config(text=f"Total Elixir: {self.csv_elixir:,}")
        self.csv_dark_label.config(text=f"Total Dark Elixir: {self.csv_dark_elixir:,}")

    def show_statistics(self):
        """Plot loot per attack for the last day, week and month, and loops completed over all time"""
        loot = records.read_loot()
        if not loot:
            self.log_message(f"No data to plot ({records.LOOT_CSV} is missing or empty).")
            return
        now = datetime.now()
        periods = {"day": now - timedelta(days=1), "week": now - timedelta(weeks=1), "month": now - timedelta(days=30)}
        plt.figure(figsize=(15, 10))
        for i, (label, start_time) in enumerate(periods.items(), 1):
            plt.subplot(2, 2, i)
            recent = [row for row in loot if row["time"] >= start_time]
            if not recent:
                plt.title(f"No data for last {label}")
                continue
            times = [row["time"] for row in recent]
            plt.plot(times, [row["gold"] for row in recent], marker="o", color="goldenrod", label="Gold")
            plt.plot(times, [row["elixir"] for row in recent], marker="o", color="mediumorchid", label="Elixir")
            plt.xlabel("Time")
            plt.ylabel("Loot per attack")
            plt.title(f"Loot in the last {label}")
            plt.xticks(rotation=45)
            plt.legend()
        # Plot loops completed (attack_number)
        plt.subplot(2, 2, 4)
        plt.plot(
            [row["time"] for row in loot],
            [row["attack_number"] for row in loot],
            marker="x",
            color="orange",
            label="Loops Completed",
        )
        plt.xlabel("Time")
        plt.ylabel("Loop #")
        plt.title("Loops Completed Over Time")
        plt.xticks(rotation=45)
        plt.legend()
        plt.tight_layout()
        plt.show(block=False)  # the Tk main loop is already running
        self.log_message("Statistics plotted.")
