"""Commands from the Discord controller, which runs as a separate process, to the bot.

The controller appends one JSON object per line to ``data/discord_commands.jsonl``; the bot
reads the lines added since it started. A command is therefore carried out once, and nothing
sent before the bot was opened can stop or start it.
"""

import json
import os

PATH = os.path.join("data", "discord_commands.jsonl")


def send(action, **details):
    """Called by the controller: queue ``action`` ("start", "stop", "pause", "resume" or "set")."""
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with open(PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps({"action": action, **details}) + "\n")


class CommandReader:
    """Reads the commands sent after this object was created."""

    def __init__(self):
        self._offset = self._size()

    @staticmethod
    def _size():
        try:
            return os.path.getsize(PATH)
        except OSError:
            return 0

    def new_commands(self):
        size = self._size()
        if size < self._offset:
            self._offset = 0  # the file was deleted or emptied
        if size == self._offset:
            return []
        with open(PATH, "rb") as f:
            f.seek(self._offset)
            data = f.read()
        complete = data[: data.rfind(b"\n") + 1]  # a line still being written waits for the next call
        self._offset += len(complete)

        commands = []
        for line in complete.splitlines():
            try:
                command = json.loads(line)
            except ValueError:
                print(f"[DISCORD] Ignoring unreadable command: {line!r}")
                continue
            if isinstance(command, dict) and "action" in command:
                commands.append(command)
        return commands
