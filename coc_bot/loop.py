"""The main bot loop: mode selection and dispatch to attack routines."""

import os
import time

import pyautogui
import pytesseract

import config
from coc_bot import interrupts, runtime
from coc_bot.attacks.achievement_farm import perform_achievement_farm_attack
from coc_bot.attacks.bb_elixir import handle_bb_elixir_mode
from coc_bot.attacks.bb_gold import handle_bb_gold_mode
from coc_bot.attacks.derank import handle_derank_mode
from coc_bot.attacks.normal import perform_normal_attack
from coc_bot.attacks.sbarb_farm import handle_sbarb_farm_mode
from coc_bot.attacks.sgoblin_farm import perform_sgoblin_farm_attack
from coc_bot.connection import reconnect_in_progress
from coc_bot.controls import pause_bot, release_held_inputs, update_status
from coc_bot.discord_log import send_discord_debug_log
from coc_bot.humanized_input import fast_click, human_like_move_click, humanized_sleep
from coc_bot.input.camera import click_in_square
from coc_bot.overlay import overlay_clear
from coc_bot.session import check_auto_pause, schedule_next_break
from coc_bot.vision.capture import grab as grab_screen
from coc_bot.vision.ocr import check_bb_attacker_text
from coc_bot.vision.screens import (
    detect_return_home_button,
    detect_star_bonus_screen,
    is_base_search_ready,
    wait_for_base_screen,
)


def _take_scheduled_break_if_due():
    """Pause for the configured break when its time has come and schedule the next one."""
    if runtime.break_time is not None and time.time() >= runtime.break_time:
        print("Taking scheduled break.")
        runtime.paused = True
        runtime.gui.bot_paused = True
        runtime.gui.log_message("Taking scheduled break")
        send_discord_debug_log("Taking scheduled break", "INFO")
        runtime.root.after(0, update_status)

        # Get break duration from settings and schedule auto-resume
        settings = runtime.gui.get_settings()
        break_duration = settings.get("break_duration", 5)  # minutes
        runtime.root.after(0, lambda: runtime.gui.schedule_auto_resume(break_duration))

        # schedule next break after auto-resume
        runtime.break_time = schedule_next_break()


def _recover_from_end_screen(return_home_pos):
    """Leave a stuck end screen: click Return Home, close the star bonus and wait for the base."""
    print("[MAIN LOOP] !! Return Home detected at loop start - recovering from stuck end screen")
    runtime.gui.log_message("Recovery: Clicking Return Home (stuck on end screen)")
    send_discord_debug_log("Main Loop: Return Home recovery triggered", "WARNING")

    # Click Return Home button
    fast_click(*return_home_pos)
    time.sleep(1.5)  # Wait for transition

    # Handle potential star bonus screen
    if detect_star_bonus_screen():
        print("[MAIN LOOP] Star bonus detected during recovery - closing")
        fast_click(102, 824)  # Close star bonus
        time.sleep(0.5)

    # Wait for base screen to load
    wait_for_base_screen(timeout=10)

    print("[MAIN LOOP] Recovery complete - restarting loop iteration")


def _start_search(bb_elixir_mode, bb_gold_mode):
    """Start searching for an opponent: Builder Base search with load retries, or the Home Village attack buttons.

    Returns False when no Builder Base opponent loaded, so there is nothing to attack.
    """
    if bb_elixir_mode or bb_gold_mode:
        # Builder Base modes - skip main base search/attack buttons
        if bb_elixir_mode:
            mode_name = "BB ELIXIR"

            # Retry loop for base loading
            retry_count = 0
            base_loaded = False

            while retry_count < config.BB_LOAD_MAX_RETRIES and not base_loaded:
                # Click BB search button
                click_in_square(config.BB_SEARCH_BUTTON)
                print(f"[{mode_name}] Using Builder Base search button")
                runtime.gui.log_message(f"{mode_name}: Searching for base...")
                send_discord_debug_log(f"{mode_name}: Using Builder Base search button")

                # Poll for "Attacker" text with timeout
                print(f"[{mode_name}] Checking for Attacker text...")
                runtime.gui.log_message(f"{mode_name}: Checking for Attacker text...")
                send_discord_debug_log(f"{mode_name}: Checking for Attacker text")

                start_time = time.time()
                found = False

                while not found and (time.time() - start_time) < config.BB_LOAD_TIMEOUT:
                    if check_bb_attacker_text():
                        found = True
                        base_loaded = True
                        print(f"[{mode_name}] ✓ Attacker text detected - base loaded!")
                        runtime.gui.log_message(f"{mode_name}: Base loaded!")
                        send_discord_debug_log(f"{mode_name}: Attacker text detected - base loaded")
                        time.sleep(0.5)
                        break
                    time.sleep(config.BB_LOAD_CHECK_INTERVAL)

                # If timeout, click return and retry
                if not found:
                    print(f"[{mode_name}] ⚠️ Base load timeout - no Attacker text found")
                    runtime.gui.log_message(f"{mode_name}: Base load timeout")
                    send_discord_debug_log(f"{mode_name}: Base load timeout - no Attacker text found", "WARNING")

                    print(f"[{mode_name}] Clicking return button to recover from ghost attack")
                    runtime.gui.log_message(f"{mode_name}: Returning to base...")
                    send_discord_debug_log(f"{mode_name}: Clicking return button to recover from ghost attack")
                    click_in_square(config.BB_RETURN_BUTTON_GHOST)
                    time.sleep(config.BB_RETRY_WAIT_TIME)

                    retry_count += 1

                    if retry_count < config.BB_LOAD_MAX_RETRIES:
                        print(
                            f"[{mode_name}] Retrying search... (attempt {retry_count + 1}/{config.BB_LOAD_MAX_RETRIES})"
                        )
                        runtime.gui.log_message(f"{mode_name}: Retry {retry_count + 1}/{config.BB_LOAD_MAX_RETRIES}")
                        send_discord_debug_log(
                            f"{mode_name}: Retrying search (attempt {retry_count + 1}/{config.BB_LOAD_MAX_RETRIES})"
                        )
                    else:
                        print(
                            f"[{mode_name}] ❌ Base load failed after {config.BB_LOAD_MAX_RETRIES} retries - skipping to next search"
                        )
                        runtime.gui.log_message(f"{mode_name}: Max retries exceeded - skipping")
                        send_discord_debug_log(
                            f"{mode_name}: Base load failed after {config.BB_LOAD_MAX_RETRIES} retries - skipping",
                            "ERROR",
                        )
                        return False
        # BB Gold mode doesn't need any clicks here - state machine handles everything internally
    else:
        # Main base modes only - click main base search and attack buttons
        click_in_square(config.SEARCH_BUTTON)

        # Wait for army selection screen to appear
        print("Waiting for army selection screen...")
        runtime.gui.log_message("Waiting for army screen...")
        send_discord_debug_log("Waiting for army selection screen")

        # Simple fixed delay for army selection screen to load
        time.sleep(0.2)  # Fast delay for army selection screen

        print("Army selection screen should be ready")
        runtime.gui.log_message("Army screen ready")
        send_discord_debug_log("Army selection screen ready")

        # Click START_ATTACK_BUTTON (green "Attack!" button) for all home base modes
        print(f"Clicking START_ATTACK_BUTTON at {config.START_ATTACK_BUTTON}")
        send_discord_debug_log(f"Clicking START_ATTACK_BUTTON at {config.START_ATTACK_BUTTON}")
        print(f"Current mouse position: {pyautogui.position()}")

        x_coord, y_coord = config.START_ATTACK_BUTTON
        print(f"Target coordinates: x={x_coord}, y={y_coord}")
        human_like_move_click(x_coord, y_coord)

        print(f"After click, mouse position: {pyautogui.position()}")
    return True


def _wait_for_next_base(timeout=30):
    """After a skip the game searches on by itself; wait until the next base is on screen."""
    print("Waiting for next base after skip...")
    start_time = time.time()
    while runtime.running and (time.time() - start_time) < timeout:
        if is_base_search_ready():
            print("Next base loaded after skip!")
            runtime.gui.log_message("Next base loaded")
            time.sleep(0.1)  # Small delay to ensure screen is stable
            return True
        time.sleep(0.2)  # Check every 200ms

    print("WARNING: Base search timed out after skip")
    runtime.gui.log_message("Base search timeout after skip")
    send_discord_debug_log("Base search timeout after skip", "WARNING")
    time.sleep(1)
    return False


def _run_evaluated_attack_cycle(sgoblin_farm_mode):
    """Evaluation-based modes: skip bases until one is attacked (Super Goblin farming or the normal attack).

    Both routines return "skipped" for a skipped base, "paused" when they paused the bot
    themselves, True when the storages are full and False after a completed attack.
    """
    while runtime.running:
        if sgoblin_farm_mode:
            print("[DEBUG] ✓ sgoblin_farm_mode matched - using perform_sgoblin_farm_attack()")
            label = "SGoblin Farm attack"
            result = perform_sgoblin_farm_attack()
        else:
            print("[DEBUG] Using NORMAL ATTACK mode (will evaluate and may skip)")
            label = "Attack"
            result = perform_normal_attack()

        if result == "paused":
            break  # the routine already paused the bot and said why

        if result == "skipped":
            runtime.skipped_bases += 1
            runtime.gui.log_message(f"Base skipped (total: {runtime.skipped_bases})")
            send_discord_debug_log(f"Base skipped (total: {runtime.skipped_bases})")
            runtime.root.after(
                0, lambda: runtime.gui.update_skipped_stats(runtime.skipped_bases, runtime.attacked_bases)
            )
            _wait_for_next_base()
            continue  # evaluate the next base

        if result is True:
            runtime.paused = True
            runtime.gui.bot_paused = True
            runtime.gui.log_message("Bot paused due to full storages. Discord notification sent.")
            send_discord_debug_log("Bot paused due to full storages", "WARNING")
            runtime.root.after(0, update_status)
            break

        # Attack completed
        runtime.loop_count += 1
        runtime.gui.update_loop_count(runtime.loop_count)
        runtime.state_manager.set("loop_count", runtime.loop_count)
        runtime.state_manager.set("bases_attacked", runtime.attacked_bases + 1)
        runtime.gui.log_message(f"{label} {runtime.loop_count} completed")
        runtime.attacked_bases += 1
        send_discord_debug_log(f"{label} {runtime.loop_count} completed successfully")
        runtime.root.after(0, lambda: runtime.gui.update_skipped_stats(runtime.skipped_bases, runtime.attacked_bases))
        check_auto_pause(track_storages=False)  # the attack already recorded its storage reading
        break  # start a new attack cycle


def _save_error_screenshot():
    """Save a screenshot of the screen to errors/ for later diagnosis."""
    try:
        error_dir = "errors"
        os.makedirs(error_dir, exist_ok=True)
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        screenshot_path = os.path.join(error_dir, f"error_{timestamp}.png")
        img = grab_screen()
        img.save(screenshot_path)
        print(f"Error screenshot saved: {screenshot_path}")
        runtime.gui.log_message(f"Error screenshot saved: {screenshot_path}")
        send_discord_debug_log(f"Error screenshot saved: {screenshot_path}", "WARNING")
    except Exception as err:
        print(f"Failed to save error screenshot: {err}")
        runtime.gui.log_message(f"Failed to save error screenshot: {err}")
        send_discord_debug_log(f"Failed to save error screenshot: {err}", "ERROR")


def _resume_after_reconnect():
    """Wait for the game to come back after the connection monitor interrupted the bot thread."""
    deadline = time.time() + 90
    while reconnect_in_progress() and runtime.running and time.time() < deadline:
        time.sleep(0.5)
    interrupts.clear()

    # The game reloads into the home village; do not start clicking before it is there.
    # Another disconnect during this wait interrupts it and brings the loop back here.
    if runtime.running and not wait_for_base_screen(timeout=60):
        print("[MAIN LOOP] Base screen not detected after the reconnect - continuing anyway")
        send_discord_debug_log("Main Loop: base screen not detected after reconnect", "WARNING")


def main_loop():
    """Run attack cycles until the bot is stopped, restarting the cycle after a lost connection."""
    interrupts.watch_current_thread()
    while runtime.running:
        try:
            if interrupts.pending():
                _resume_after_reconnect()
            _run_attack_cycles()
        except interrupts.ConnectionLost:
            release_held_inputs()
            print("[MAIN LOOP] Connection lost - current routine abandoned, waiting for the reconnect")
            runtime.gui.log_message("Connection lost - waiting for reconnect, then starting a new cycle")
            send_discord_debug_log("Main Loop: routine abandoned after connection loss", "WARNING")

    if runtime.attacked_bases > 0:
        skip_ratio = runtime.skipped_bases / runtime.attacked_bases
    else:
        skip_ratio = 0
    print(
        f"Bases skipped: {runtime.skipped_bases}, Attacks: {runtime.attacked_bases}, Skip/Attack ratio: {skip_ratio:.2f}"
    )
    runtime.gui.log_message(
        f"Bases skipped: {runtime.skipped_bases}, Attacks: {runtime.attacked_bases}, Skip/Attack ratio: {skip_ratio:.2f}"
    )
    send_discord_debug_log(
        f"Session summary: {runtime.skipped_bases} skipped, {runtime.attacked_bases} attacked, ratio: {skip_ratio:.2f}"
    )


def _run_attack_cycles():
    # Each iteration covers one full attack cycle
    while runtime.running:
        # Check if GUI wants to stop
        if not runtime.gui.bot_running:
            runtime.running = False
            send_discord_debug_log("Bot stopped by GUI", "INFO")
            break

        # Check if GUI wants to pause
        runtime.paused = runtime.gui.bot_paused

        # Automatic break check
        _take_scheduled_break_if_due()

        time.sleep(0.1)
        if runtime.paused:
            continue
        time.sleep(0.2)
        if runtime.paused:
            continue

        # ===== UNIVERSAL: Return Home Recovery for Main Base Modes =====
        # If stuck on end screen (Return Home button visible), click it and recover
        # BB modes are excluded - they have their own state machine recovery
        settings_check = runtime.gui.get_settings()
        bb_mode_active = settings_check.get("bb_elixir_mode", False) or settings_check.get("bb_gold_mode", False)

        if not bb_mode_active:
            return_home_pos = detect_return_home_button(quiet=True)
            if return_home_pos:
                _recover_from_end_screen(return_home_pos)
                continue  # Restart this loop iteration cleanly

        try:
            # Start of attack cycle
            send_discord_debug_log(f"Starting attack cycle {runtime.loop_count + 1}")

            # Get current settings from GUI
            settings = runtime.gui.get_settings()

            # DEBUG: Check overlay status at start of each cycle
            if runtime.gui.overlay_enabled:
                print(f"[OVERLAY] Cycle {runtime.loop_count + 1}: Overlay is ENABLED, drawing test marker...")
                overlay_clear()
                # Draw a test marker so we know the overlay is working
                if runtime.gui.overlay:
                    runtime.gui.overlay.draw_text(100, 50, f"Bot Cycle: {runtime.loop_count + 1}", "#00FF00")
                    runtime.gui.overlay.update()
            else:
                if runtime.loop_count == 0:  # Only print once
                    print("[OVERLAY] Overlay is disabled (checkbox not checked)")

            # Check if queue system is active
            queue_enabled = settings.get("queue_enabled", False)

            if queue_enabled and runtime.queue_manager:
                # Ensure queue is started (handles race condition from web GUI)
                if not runtime.queue_manager.queue_active:
                    runtime.queue_manager.start_queue()

                # Get next mode from queue system
                next_mode = runtime.queue_manager.get_next_mode()

                if next_mode is None and runtime.gui.bot_running:
                    # The queue stops the bot itself when it is complete, so this is a failed
                    # village switch. Resuming tries it again.
                    pause_bot("the queue could not switch villages")
                    continue

                if next_mode is None:
                    # Queue complete - stop bot
                    print("[QUEUE] Queue execution complete")
                    runtime.running = False
                    break

                # Set mode flags based on queue's selected mode
                print(f"[QUEUE] Executing mode: {next_mode}")
                derank_mode = next_mode == "Derank"
                sgoblin_farm_mode = next_mode == "SGoblin Farm"
                sbarb_farm_mode = next_mode == "SBarb Farm"
                bb_elixir_mode = next_mode == "BB Elixir"
                bb_gold_mode = next_mode == "BB Gold"
                achievement_farm_mode = next_mode == "Achievement Farm"

                # Update GUI profile to match queue mode
                if runtime.gui.current_profile != next_mode:
                    print(f"[QUEUE] Switching profile to: {next_mode}")
                    runtime.gui.current_profile = next_mode
                    runtime.gui.profile_var.set(next_mode)
                    runtime.gui.apply_current_profile(silent=True)  # Silent mode for queue auto-switching
            else:
                # Normal mode - use profile settings
                derank_mode = settings.get("derank_mode", False)
                sgoblin_farm_mode = settings.get("sgoblin_farm_mode", False)
                sbarb_farm_mode = settings.get("sbarb_farm_mode", False)
                bb_elixir_mode = settings.get("bb_elixir_mode", False)
                bb_gold_mode = settings.get("bb_gold_mode", False)
                achievement_farm_mode = settings.get("achievement_farm_mode", False)

            # CRITICAL DEBUG: Print ALL settings to verify
            current_profile = settings.get("current_profile", "Unknown")

            send_discord_debug_log(f"Cycle {runtime.loop_count + 1} | Profile: {current_profile}")

            # Handle potential star bonus screen and other popups (blind click - no detection)
            # This handles star bonus for BB Gold mode after returning to base
            # Harmless if no popup is present - click location chosen to avoid interfering with UI
            fast_click(73, 820)
            time.sleep(0.1)

            # 1. Open attack GUI (randomized click)
            x1, y1, x2, y2 = config.OPEN_GUI_BUTTON
            click_in_square((x1, y1, x2, y2))
            # Human-like delay with natural variance (0.4-0.7s range)
            humanized_sleep(0.55, variance=0.273)

            # Skip-based fast modes (no evaluation): derank, sgoblin, sbarb, bb modes, achievement
            # Use BB-specific search button for BB Elixir mode (BB Gold uses state machine)
            if not _start_search(bb_elixir_mode, bb_gold_mode):
                continue  # nothing to attack - search again
            # No fixed delay needed - OCR and base detection will handle timing

            # 2. Fast attack modes (no evaluation) - handle immediately and skip evaluation loop
            # These modes attack every base without checking resources/defenses
            print("[DEBUG] Checking fast attack modes...")
            if derank_mode:
                print("[DEBUG] ✓ derank_mode matched - using handle_derank_mode()")
                # Derank: attack every base with one troop
                if handle_derank_mode():
                    runtime.loop_count += 1
                    runtime.gui.update_loop_count(runtime.loop_count)
                    runtime.state_manager.set("loop_count", runtime.loop_count)
                    runtime.state_manager.set("bases_attacked", runtime.attacked_bases + 1)
                    runtime.gui.log_message(f"Derank attack {runtime.loop_count} completed")
                    runtime.attacked_bases += 1
                    send_discord_debug_log(f"Derank attack {runtime.loop_count} completed")
                    check_auto_pause(track_storages=False)  # deranking brings no loot
                continue  # Skip to next attack cycle immediately

            elif sbarb_farm_mode:
                print("[DEBUG] ✓ ✓ ✓ sbarb_farm_mode matched - using handle_sbarb_farm_mode()")
                print("[DEBUG] NO EVALUATION - NO SKIPPING - Attacking base immediately!")
                send_discord_debug_log("SBarb Farm: Mode ACTIVE - NO evaluation, attacking immediately")
                # SBarb Farm: NO EVALUATION, NO SKIPPING - Attack every base immediately
                if handle_sbarb_farm_mode():
                    runtime.loop_count += 1
                    runtime.gui.update_loop_count(runtime.loop_count)
                    runtime.state_manager.set("loop_count", runtime.loop_count)
                    runtime.state_manager.set("bases_attacked", runtime.attacked_bases + 1)
                    runtime.gui.log_message(f"SBarb Farm attack {runtime.loop_count} completed")
                    runtime.attacked_bases += 1
                    send_discord_debug_log(f"SBarb Farm attack {runtime.loop_count} completed")

                    # Check auto-pause condition
                    if check_auto_pause():
                        continue  # Stay paused
                continue  # Skip to next attack cycle immediately

            elif bb_elixir_mode:
                # BB Elixir: attack every BB base with one troop
                if handle_bb_elixir_mode():
                    runtime.loop_count += 1
                    runtime.gui.update_loop_count(runtime.loop_count)
                    runtime.state_manager.set("loop_count", runtime.loop_count)
                    runtime.state_manager.set("bases_attacked", runtime.attacked_bases + 1)
                    runtime.gui.log_message(f"BB Elixir attack {runtime.loop_count} completed")
                    runtime.attacked_bases += 1
                    send_discord_debug_log(f"BB Elixir attack {runtime.loop_count} completed")

                    # Check auto-pause condition
                    if check_auto_pause():
                        continue  # Stay paused
                continue  # Skip to next attack cycle immediately

            elif bb_gold_mode:
                # BB Gold: deploy troops, wait for 2 stars, surrender
                if handle_bb_gold_mode():
                    runtime.loop_count += 1
                    runtime.gui.update_loop_count(runtime.loop_count)
                    runtime.state_manager.set("loop_count", runtime.loop_count)
                    runtime.state_manager.set("bases_attacked", runtime.attacked_bases + 1)
                    runtime.gui.log_message(f"BB Gold attack {runtime.loop_count} completed")
                    runtime.attacked_bases += 1
                    send_discord_debug_log(f"BB Gold attack {runtime.loop_count} completed")

                    # Check auto-pause condition
                    if check_auto_pause():
                        continue  # Stay paused
                continue  # Skip to next attack cycle immediately

            elif achievement_farm_mode:
                # Achievement Farm: search for specific building and attack
                result = perform_achievement_farm_attack()
                if result == "paused":
                    continue  # the routine already paused the bot and said why

                if result == "skipped":
                    runtime.skipped_bases += 1
                    runtime.root.after(
                        0, lambda: runtime.gui.update_skipped_stats(runtime.skipped_bases, runtime.attacked_bases)
                    )
                    continue  # a skipped base is not an attack

                if result:
                    runtime.paused = True
                    runtime.gui.bot_paused = True
                    runtime.gui.log_message("Bot paused due to full storages. Discord notification sent.")
                    send_discord_debug_log("Bot paused due to full storages", "WARNING")
                    runtime.root.after(0, update_status)
                    continue  # stay in the loop, paused, so that resuming works

                runtime.loop_count += 1
                runtime.gui.update_loop_count(runtime.loop_count)
                runtime.state_manager.set("loop_count", runtime.loop_count)
                runtime.state_manager.set("bases_attacked", runtime.attacked_bases + 1)
                runtime.gui.log_message(f"Achievement Farm attack {runtime.loop_count} completed")
                runtime.attacked_bases += 1
                send_discord_debug_log(f"Achievement Farm attack {runtime.loop_count} completed successfully")
                runtime.root.after(
                    0, lambda: runtime.gui.update_skipped_stats(runtime.skipped_bases, runtime.attacked_bases)
                )

                # Check auto-pause condition
                if check_auto_pause():
                    continue  # Stay paused
                continue  # Skip to next attack cycle immediately

            # 3. Evaluation-based attack modes (may skip bases)
            # These modes check resources/defenses and may skip bases
            print("[DEBUG] ❌ No fast modes matched - entering evaluation loop")
            print("[DEBUG] Will check: SGoblin Farm or Normal Attack")
            _run_evaluated_attack_cycle(sgoblin_farm_mode)

        except pytesseract.pytesseract.TesseractNotFoundError:
            print("OCR engine missing. Pausing.")
            runtime.paused = True
            runtime.gui.bot_paused = True
            runtime.gui.log_message("ERROR: OCR engine missing")
            send_discord_debug_log("OCR engine missing - bot paused", "ERROR")
            runtime.root.after(0, update_status)
            time.sleep(5)
        except Exception as e:
            print(f"Error during loop: {e}")
            import traceback

            traceback.print_exc()  # Print full stack trace
            runtime.paused = True
            runtime.gui.bot_paused = True
            try:
                runtime.gui.log_message(f"ERROR: {str(e)}")
            except Exception:
                print("[ERROR] Failed to log message to GUI")
            send_discord_debug_log(f"Error during attack loop: {str(e)}", "ERROR")
            try:
                runtime.root.after(0, update_status)
            except Exception:
                print("[ERROR] Failed to update status")
            _save_error_screenshot()


# Override GUI's run_bot method with our main loop
def gui_run_bot():
    runtime.running = True
    runtime.paused = False
    runtime.gui.bot_running = True
    runtime.gui.bot_paused = False
    runtime.gui.log_message("Bot thread started")
    # Update web state
    runtime.state_manager.set("running", True)
    runtime.state_manager.set("paused", False)
    runtime.state_manager.set("status", "RUNNING")
    main_loop()
