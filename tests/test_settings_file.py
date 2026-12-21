"""data/bot_settings.json: one reader and writer, no lost or half-written settings."""

import json
import threading

import pytest

from coc_bot import profiles, settings_file


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_a_fresh_clone_has_no_settings_and_saving_creates_the_data_folder(workdir):
    assert settings_file.load() == {}

    settings_file.save({"night_mode": True})

    assert json.loads((workdir / "data" / "bot_settings.json").read_text()) == {"night_mode": True}


def test_edit_keeps_the_other_settings():
    settings_file.save({"a": 1, "b": 2})

    with settings_file.edit() as settings:
        settings["b"] = 3

    assert settings_file.load() == {"a": 1, "b": 3}


def test_a_failed_edit_changes_nothing():
    settings_file.save({"a": 1})

    with pytest.raises(ValueError):
        with settings_file.edit() as settings:
            settings["a"] = 2
            raise ValueError("invalid number in the GUI")

    assert settings_file.load() == {"a": 1}


def test_a_save_that_cannot_be_serialised_leaves_the_old_file_intact():
    settings_file.save({"a": 1})

    with pytest.raises(TypeError):
        settings_file.save({"a": object()})

    assert settings_file.load() == {"a": 1}


@pytest.mark.parametrize("content", ['{"profiles": {"Custom', "", "[1, 2]"])
def test_a_damaged_file_is_kept_aside_instead_of_being_overwritten(workdir, content):
    path = workdir / "data" / "bot_settings.json"
    path.parent.mkdir()
    path.write_text(content)

    assert settings_file.load() == {}
    settings_file.save({"a": 1})

    assert (workdir / "data" / "bot_settings.json.corrupt").read_text() == content


def test_threads_do_not_overwrite_each_others_changes():
    def write(key):
        for i in range(20):
            with settings_file.edit() as settings:
                settings[key] = i

    threads = [threading.Thread(target=write, args=(key,)) for key in "abcd"]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert settings_file.load() == dict.fromkeys("abcd", 19)


def test_a_file_briefly_locked_by_another_process_is_retried(monkeypatch):
    real_replace = settings_file.os.replace
    failures = iter([PermissionError(), PermissionError()])

    def replace(source, target):
        error = next(failures, None)
        if error:
            raise error
        real_replace(source, target)

    monkeypatch.setattr(settings_file.os, "replace", replace)
    monkeypatch.setattr(settings_file.time, "sleep", lambda seconds: None)

    settings_file.save({"a": 1})

    assert settings_file.load() == {"a": 1}


def test_activating_a_storage_preset_makes_its_capacities_the_active_ones():
    settings_file.save({"night_mode": True, "storage_presets": {"alt": {"max_gold_storage": 9_000_000}}})

    values = settings_file.activate_storage_preset("alt")

    assert values["max_gold_storage"] == 9_000_000
    assert values["max_bb_gold_storage"] == 5_000_000  # presets saved by old versions lack the Builder Base values
    settings = settings_file.load()
    assert settings["max_gold_storage"] == 9_000_000
    assert settings["active_storage_preset"] == "alt"
    assert settings["night_mode"] is True


def test_an_unknown_storage_preset_changes_nothing(workdir):
    assert settings_file.activate_storage_preset("nope") is None
    assert not (workdir / "data").exists()


@pytest.mark.parametrize("enabled", [True, False])
def test_the_bot_sees_the_global_settings_the_gui_saves(enabled):
    settings_file.save({"reinforcements_enabled": enabled, "skip_on_th_fail": enabled})

    assert profiles.get_global_reinforcements_enabled() is enabled
    assert profiles.get_global_skip_on_th_fail() is enabled


def test_global_settings_default_to_off():
    assert profiles.get_global_reinforcements_enabled() is False
    assert profiles.get_global_skip_on_th_fail() is False
