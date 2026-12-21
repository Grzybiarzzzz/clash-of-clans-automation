"""Pause, stop and exit controls for hotkeys, the GUI and Discord commands."""

import keyboard
import pyautogui

from coc_bot import runtime
from coc_bot.connection import stop_connection_monitor
from coc_bot.discord_commands import CommandReader
from coc_bot.discord_log import send_discord_debug_log

DISCORD_POLL_MS = 1000


# Register pause callback to update main.py's global paused variable
def on_pause_from_web(new_paused_state):
    """Called when web GUI toggles pause - updates main.py global."""
    runtime.paused = new_paused_state
    print(f"[MAIN] Pause state updated from web GUI: {runtime.paused}")


def update_status():
    """Update GUI status from bot state (both main status and quick status indicator)"""
    if runtime.gui.bot_running:
        if runtime.gui.bot_paused:
            runtime.gui.status_label.config(text="PAUSED", foreground="orange")
            runtime.gui.quick_status_label.config(text="● Paused", foreground="orange")
        else:
            runtime.gui.status_label.config(text="RUNNING", foreground="green")
            runtime.gui.quick_status_label.config(text="● Running", foreground="green")
    else:
        runtime.gui.status_label.config(text="STOPPED", foreground="red")
        runtime.gui.quick_status_label.config(text="● Stopped", foreground="red")


def pause_bot(reason):
    """Pause the bot from the bot thread and tell the user why."""
    runtime.paused = True
    runtime.gui.bot_paused = True
    print(f"[PAUSE] {reason}")
    runtime.gui.log_message(f"Bot paused: {reason}")
    send_discord_debug_log(f"Bot paused: {reason}", "WARNING")
    runtime.root.after(0, update_status)


def toggle_pause():
    runtime.paused = not runtime.paused
    runtime.gui.bot_paused = runtime.paused
    print(f"Paused set to {runtime.paused}")
    runtime.gui.log_message(f"Bot {'paused' if runtime.paused else 'resumed'}")
    runtime.root.after(0, update_status)


def release_held_inputs():
    """Let go of modifier keys and mouse buttons that an interrupted routine may still hold."""
    try:
        pyautogui.keyUp("shift")
        pyautogui.keyUp("ctrl")
        pyautogui.keyUp("alt")
        # Release mouse buttons if held
        try:
            pyautogui.mouseUp()
        except Exception:
            pass
    except Exception as e:
        print(f"Error releasing keys: {e}")


def stop_bot():
    """Stop the bot immediately without closing the GUI"""
    runtime.running = False
    runtime.paused = True

    # Release all held keys immediately
    release_held_inputs()

    # Stop any ongoing PyAutoGUI operations
    pyautogui.PAUSE = 0

    print("Bot stopped immediately by user (F2)")
    send_discord_debug_log("Bot stopped immediately by user hotkey (F2)", "INFO")

    # Update GUI on main thread (handles button states and status labels)
    runtime.root.after(0, runtime.gui.stop_bot)


def exit_app():
    """Stop the bot and close the entire program"""
    runtime.running = False
    runtime.gui.bot_running = False
    runtime.gui.log_message("Bot stopped - closing program")

    # Stop connection monitor
    stop_connection_monitor()

    # Unhook all keyboard hotkeys to prevent clicks after exit
    try:
        keyboard.unhook_all()
        print("Keyboard hotkeys cleaned up")
    except Exception as e:
        print(f"Error unhooking keyboard: {e}")

    # Stop any PyAutoGUI operations
    pyautogui.PAUSE = 0  # Disable pause between actions for faster shutdown

    runtime.root.quit()


def start_discord_command_polling():
    """Carry out commands from the Discord controller, checking once a second on the GUI thread.

    Polling belongs to the GUI thread, not the bot loop: "start" arrives while no loop is running.
    """
    reader = CommandReader()

    def poll():
        try:
            for command in reader.new_commands():
                run_discord_command(command)
        except Exception as e:
            print(f"Error checking Discord commands: {e}")
        runtime.root.after(DISCORD_POLL_MS, poll)

    runtime.root.after(DISCORD_POLL_MS, poll)


def run_discord_command(command):
    """Carry out one command. Commands that do not fit the current state are ignored."""
    action = command["action"]
    gui = runtime.gui

    if action == "start" and not gui.bot_running:
        gui.start_bot()
    elif action == "stop" and gui.bot_running:
        runtime.running = False
        runtime.paused = True
        gui.stop_bot()
    elif action in ("pause", "resume") and gui.bot_running and gui.bot_paused != (action == "pause"):
        gui.toggle_pause()
        runtime.paused = gui.bot_paused
    elif action == "set":
        # The same path as a change made in the web panel: the GUI applies and saves it
        runtime.state_manager.set(command["key"], command["value"])
    else:
        print(f"[DISCORD] Ignoring '{action}': it does not apply to the current state")
        return

    print(f"[DISCORD] Carried out: {command}")
    gui.log_message(f"Discord command: {action}")
