"""The data root's location, and settings."""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from docrepo import config
from docrepo.config import (
    Settings,
    SettingsError,
    app_dir,
    data_root_problem,
    init_data_root,
    make_safe_fs,
    read_location,
    resolve_data_root,
    save_location,
)


def test_app_dir_follows_localappdata(tmp_path):
    assert app_dir() == tmp_path / "localappdata" / "DocRepo"


def test_no_data_root_until_one_is_set():
    assert resolve_data_root() == config.DataRootChoice(None, "not set")


def test_location_file_round_trip(tmp_path):
    root = tmp_path / "DocRepoData"
    written = save_location(root)
    assert written.samefile(app_dir() / "location.json")
    assert read_location() == root
    choice = resolve_data_root()
    assert choice.path == root and "location.json" in choice.source


def test_command_line_beats_environment_beats_location_file(tmp_path, monkeypatch):
    save_location(tmp_path / "from-file")
    assert resolve_data_root().path == tmp_path / "from-file"
    monkeypatch.setenv("DOCREPO_DATA_ROOT", str(tmp_path / "from-env"))
    assert resolve_data_root().path == tmp_path / "from-env"
    assert resolve_data_root(str(tmp_path / "from-cli")).path == tmp_path / "from-cli"


def test_ignores_an_unreadable_location_file(caplog):
    app_dir().mkdir(parents=True)
    (app_dir() / "location.json").write_text("{not json", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert read_location() is None
    assert "Can't read" in caplog.text


def test_data_root_must_be_local_and_outside_the_code(tmp_path, monkeypatch):
    monkeypatch.setenv("OneDrive", str(tmp_path / "OneDrive"))
    assert "OneDrive" in data_root_problem(tmp_path / "OneDrive" / "DocRepoData")
    assert "code folder" in data_root_problem(config.CODE_DIR / "data")
    assert data_root_problem(config.CODE_DIR / "dev_data", allow_code_dir=True) is None
    assert "full path" in data_root_problem(Path("relative"))
    monkeypatch.setattr(config, "CODE_DIR", tmp_path / "code")
    assert data_root_problem(tmp_path / "DocRepoData") is None


def test_settings_defaults_and_round_trip(tmp_path):
    root = tmp_path / "DocRepoData"
    settings = Settings.load(root)
    assert settings.hotkey == "Ctrl+Shift+Space"
    assert settings.workdays == ["Mon", "Tue", "Wed", "Thu", "Fri"]
    settings.me = "P001"
    settings.backup_dir = str(tmp_path / "Backups")
    settings.save(make_safe_fs(root, settings), root)
    assert Settings.load(root) == settings


def test_settings_file_has_the_documented_fields(tmp_path):
    root = tmp_path / "DocRepoData"
    Settings(me="P001").save(make_safe_fs(root, Settings()), root)
    data = json.loads((root / "Config" / "settings.json").read_text(encoding="utf-8"))
    assert list(data) == [
        "schema_version", "me", "hotkey", "browse_hotkey", "note_hotkey", "new_task_hotkey", "update_hotkey", "agenda_hotkey", "today_hotkey", "pin_hotkey", "outlook_hotkey", "backup_dir", "backup_every_days", "backup_keep", "doc_check_minutes", "reminder_time",
        "extracted_text_cap_chars", "prompt_warn_chars", "capacity_horizon_years", "workdays", "event_words", "reference_fields", "look", "show_hints",
        "outlook_categories", "outlook_category_colour",
    ]


def test_show_the_format_bar_is_off_and_written_only_once_its_on(tmp_path):
    """Release 5.282 (decision 1314): the fixed format bars come back with Show the format bar, off to start; settings.json
    says so only once it's turned on, and reads it back."""
    root = tmp_path / "DocRepoData"
    fs = make_safe_fs(root, Settings())
    assert Settings().format_bar is False
    Settings(me="P001").save(fs, root)
    assert "format_bar" not in json.loads((root / "Config" / "settings.json").read_text(encoding="utf-8"))
    Settings(me="P001", format_bar=True).save(fs, root)
    assert json.loads((root / "Config" / "settings.json").read_text(encoding="utf-8"))["format_bar"] is True
    assert Settings.load(root).format_bar is True


def test_the_task_card_switch_is_written_only_once_its_off(tmp_path):
    """Release 5.218 (decision 945): Show a task's card when the pointer rests on it, on to start; settings.json says so only
    once it's turned off, and reads it back."""
    root = tmp_path / "DocRepoData"
    fs = make_safe_fs(root, Settings())
    assert Settings().task_cards is True
    Settings(me="P001").save(fs, root)
    assert "task_cards" not in json.loads((root / "Config" / "settings.json").read_text(encoding="utf-8"))
    Settings(me="P001", task_cards=False).save(fs, root)
    assert json.loads((root / "Config" / "settings.json").read_text(encoding="utf-8"))["task_cards"] is False
    assert Settings.load(root).task_cards is False


def test_the_wheels_hotkeys_are_kept_once_set(tmp_path):
    root = tmp_path / "DocRepoData"
    fs = make_safe_fs(root, Settings())
    Settings(wheel_hotkeys={"capture": "Ctrl+Shift+1"}, today_panel_hotkey="Ctrl+Shift+4").save(fs, root)
    loaded = Settings.load(root)
    assert loaded.wheel_hotkeys == {"capture": "Ctrl+Shift+1"} and loaded.today_panel_hotkey == "Ctrl+Shift+4"


def test_settings_match_the_example_apart_from_the_backup_folder(tmp_path):
    from conftest import example_block

    root = tmp_path / "DocRepoData"
    Settings(me="P001", backup_dir="C:\\Users\\<user>\\Documents\\DocRepoBackups").save(make_safe_fs(root, Settings()), root)
    assert (root / "Config" / "settings.json").read_text(encoding="utf-8") == example_block("Config/settings.json")


def test_the_models_for_the_meeting_agents_are_kept_once_set_and_only_as_plain_ids(tmp_path, caplog):
    """Release 5.280 (decision 1370): empty by default and not written; a list with an ID that isn't plain is ignored."""
    root = tmp_path / "DocRepoData"
    fs = make_safe_fs(root, Settings())
    assert Settings().meeting_agents_models == []
    Settings(me="P001").save(fs, root)
    assert "meeting_agents_models" not in json.loads((root / "Config" / "settings.json").read_text(encoding="utf-8"))
    Settings(me="P001", meeting_agents_models=["GPT-6 Sol", "Claude Sonnet 4.5 (copilot)"]).save(fs, root)
    assert Settings.load(root).meeting_agents_models == ["GPT-6 Sol", "Claude Sonnet 4.5 (copilot)"]
    (root / "Config" / "settings.json").write_text('{"me": "P001", "meeting_agents_models": [" a ", "", "a", "b"]}', encoding="utf-8")
    assert Settings.load(root).meeting_agents_models == ["a", "b"]
    for bad in ('["x\\nname: other"]', '["ok", "x\'y"]', '"GPT-6 Sol"', "[42]"):
        (root / "Config" / "settings.json").write_text(f'{{"me": "P001", "meeting_agents_models": {bad}}}', encoding="utf-8")
        caplog.clear()
        with caplog.at_level(logging.WARNING):
            assert Settings.load(root).meeting_agents_models == []
        assert "meeting_agents_models" in caplog.text


def test_unreadable_settings_raise_rather_than_being_replaced(tmp_path):
    root = tmp_path / "DocRepoData"
    (root / "Config").mkdir(parents=True)
    (root / "Config" / "settings.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(SettingsError):
        Settings.load(root)
    assert (root / "Config" / "settings.json").read_text(encoding="utf-8") == "{broken"


def test_unknown_settings_are_ignored_with_a_warning(tmp_path, caplog):
    root = tmp_path / "DocRepoData"
    (root / "Config").mkdir(parents=True)
    (root / "Config" / "settings.json").write_text('{"hotkey": "Ctrl+Alt+N", "colour": "blue"}', encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert Settings.load(root).hotkey == "Ctrl+Alt+N"
    assert "colour" in caplog.text


def test_a_saved_classic_look_loads_as_the_one_look(tmp_path, caplog):
    """Release 5.179 (the redesign's decision 840): a settings file that still says "look": "classic" loads without an error
    or a warning, as the look there is, and is written back as it."""
    root = tmp_path / "DocRepoData"
    (root / "Config").mkdir(parents=True)
    (root / "Config" / "settings.json").write_text('{"me": "P001", "look": "classic", "show_hints": true}', encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        settings = Settings.load(root)
    assert settings.look == "new" and settings.me == "P001" and settings.show_hints and not caplog.text
    settings.save(make_safe_fs(root, settings), root)
    assert json.loads((root / "Config" / "settings.json").read_text(encoding="utf-8"))["look"] == "new"


def test_backup_folder_is_an_allowed_root(tmp_path):
    root, backups = tmp_path / "DocRepoData", tmp_path / "Backups"
    fs = make_safe_fs(root, Settings(backup_dir=str(backups)))
    fs.write_text(backups / "note.txt", "x")
    fs.write_text(app_dir() / "location.json", "{}")


def test_init_creates_the_standard_folders_once(tmp_path):
    root = tmp_path / "DocRepoData"
    created = init_data_root(root)
    for name in config.DATA_ROOT_FOLDERS:
        assert (root / name).is_dir()
    assert (root / "Config" / "settings.json").exists()
    assert created
    assert init_data_root(root) == []


def test_log_progress_marks_its_email_by_default_and_is_written_once_off(tmp_path):
    """Release 5.237 (decision 1046): "Log progress marks the email it sends" is on to start, and settings.json says so
    only once it's turned off."""
    root = tmp_path / "DocRepoData"
    fs = make_safe_fs(root, Settings())
    assert Settings().progress_category is True
    Settings(me="P001").save(fs, root)
    assert "progress_category" not in json.loads((root / "Config" / "settings.json").read_text(encoding="utf-8"))
    Settings(me="P001", progress_category=False).save(fs, root)
    assert json.loads((root / "Config" / "settings.json").read_text(encoding="utf-8"))["progress_category"] is False
    assert Settings.load(root).progress_category is False


def test_replies_get_their_tasks_name_by_default_and_the_switch_is_written_once_off(tmp_path):
    """Release 5.251 (decision 1143): "Replies to an email Log progress sent get its task's name too" is on to start, and
    settings.json says so only once it's turned off."""
    root = tmp_path / "DocRepoData"
    fs = make_safe_fs(root, Settings())
    assert Settings().reply_category is True
    Settings(me="P001").save(fs, root)
    assert "reply_category" not in json.loads((root / "Config" / "settings.json").read_text(encoding="utf-8"))
    Settings(me="P001", reply_category=False).save(fs, root)
    assert json.loads((root / "Config" / "settings.json").read_text(encoding="utf-8"))["reply_category"] is False
    assert Settings.load(root).reply_category is False
