"""Отметка дела «Тело» в личном списке дел, когда перерывов за день достаточно.

Список — JSON вида ``{"tasks": [{"id": ..., "date": "ГГГГ-ММ-ДД", "project":
"Тело", "done": false, "note": "..."}]}``. Путь к нему задаётся в настройках
(``plan_file``); пустой путь — функция выключена. Дело ищется по дате и
проекту, сам таймер дел не создаёт и отметку не снимает.
"""

from __future__ import annotations

import json
import os
import time
from datetime import date
from pathlib import Path
from typing import Optional


def mark_body_done(plan_file: str, day: date, breaks: int, project: str = "Тело") -> Optional[str]:
    """Отметить дело дня. Возвращает id отмеченного дела или None."""
    if not plan_file:
        return None
    path = Path(plan_file)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    iso = day.isoformat()
    for task in data.get("tasks", []):
        if task.get("date") == iso and task.get("project") == project:
            if task.get("done"):
                return None
            task["done"] = True
            line = f"Work Timer: перерывов — {breaks} (к {time.strftime('%H:%M')})."
            task["note"] = (task.get("note", "") + " " + line).strip()
            return task.get("id") if _save(path, data) else None
    return None


def _save(path: Path, data: dict) -> bool:
    tmp = path.with_suffix(".worktimer.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        return False
    for _ in range(20):  # файл может как раз читать другая программа
        try:
            os.replace(tmp, path)
            return True
        except PermissionError:
            time.sleep(0.25)
    return False
