"""Итоги дня и отметка дела «Тело» в списке дел."""

import json
from datetime import date

from src import body, storage


def plan(tmp_path, done=False):
    path = tmp_path / "дела.json"
    path.write_text(json.dumps({"tasks": [
        {"id": "other", "date": "2026-11-18", "project": "Работа", "done": False, "note": ""},
        {"id": "telo-20261118", "date": "2026-11-18", "project": "Тело", "done": done,
         "note": "Каждые 30 минут встать."},
        {"id": "telo-20261117", "date": "2026-11-17", "project": "Тело", "done": False, "note": ""},
    ]}, ensure_ascii=False), encoding="utf-8")
    return path


def test_marks_only_todays_body_task(tmp_path):
    path = plan(tmp_path)
    assert body.mark_body_done(str(path), date(2026, 11, 18), 6) == "telo-20261118"
    tasks = {t["id"]: t for t in json.loads(path.read_text(encoding="utf-8"))["tasks"]}
    assert tasks["telo-20261118"]["done"] is True
    assert "перерывов — 6" in tasks["telo-20261118"]["note"]
    assert tasks["telo-20261117"]["done"] is False
    assert tasks["other"]["done"] is False


def test_does_not_touch_already_done_or_missing(tmp_path):
    path = plan(tmp_path, done=True)
    before = path.read_text(encoding="utf-8")
    assert body.mark_body_done(str(path), date(2026, 11, 18), 6) is None
    assert path.read_text(encoding="utf-8") == before
    assert body.mark_body_done(str(path), date(2026, 11, 19), 6) is None
    assert body.mark_body_done("", date(2026, 11, 18), 6) is None
    assert body.mark_body_done(str(tmp_path / "нет.json"), date(2026, 11, 18), 6) is None


def test_day_totals_survive_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    storage.add_to_day("2026-11-18", 1500, breaks=1)
    storage.add_to_day("2026-11-18", 300.04, breaks=1)
    assert storage.load_days()["2026-11-18"] == {"worked_seconds": 1800.0, "breaks_taken": 2}
    report = storage.daily_report()
    assert report[0]["date"] == "2026-11-18"
    assert report[0]["breaks_taken"] == 2


def test_unknown_settings_keys_are_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    storage.save_settings({"plan_file": "x.json", "evil": 1})
    settings = storage.load_settings()
    assert settings["plan_file"] == "x.json"
    assert "evil" not in settings
    assert settings["blink_minutes"] == 20.0
