"""Persistent plugin state and safe paths for uploaded files."""

import json
import re
import shutil
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

# Defaults mirror the group template in _conf_schema.json.
DEFAULT_OPTIONS = {
    "ai_query": False,
    "homework": True,
    "summary": True,
    "send_homework_text": True,
    "send_homework_images": False,
    "send_homework_link": True,
    "send_summary": True,
    "send_pdf": False,
    "send_pdf_link": True,
}


class HomeworkState:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "homework.sqlite3"
        legacy = self.root / "state.json"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                data = (
                    json.loads(legacy.read_text(encoding="utf-8"))
                    if legacy.exists()
                    else {}
                )
                if not isinstance(data, dict):
                    raise ValueError("Invalid homework state")
                tasks = data.get("tasks", {})
                subscribers = data.get("subscribers", [])
                options = data.get("options", {})
                if (
                    not isinstance(tasks, dict)
                    or not all(isinstance(t, dict) for t in tasks.values())
                    or not isinstance(subscribers, list)
                    or not isinstance(options, dict)
                ):
                    raise ValueError("Invalid legacy homework data")
                db.execute(
                    "CREATE TABLE tasks (id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
                )
                db.execute(
                    "CREATE TABLE legacy (id INTEGER PRIMARY KEY, subscribers TEXT, options TEXT)"
                )
                db.executemany(
                    "INSERT INTO tasks VALUES (?,?)",
                    ((k, json.dumps(t, ensure_ascii=False)) for k, t in tasks.items()),
                )
                db.execute(
                    "INSERT INTO legacy VALUES (1,?,?)",
                    (json.dumps(subscribers), json.dumps(options)),
                )
                db.execute("PRAGMA user_version=1")
            elif version not in (1, 2):
                raise ValueError("Unsupported homework database version")
            if version < 2:
                db.execute(
                    "CREATE TABLE daily_opens (task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE, day TEXT NOT NULL, opens INTEGER NOT NULL, PRIMARY KEY(task_id,day))"
                )
                db.execute("CREATE INDEX opens_day ON daily_opens(day)")
                db.execute("PRAGMA user_version=2")
            subs, opts = db.execute(
                "SELECT subscribers,options FROM legacy WHERE id=1"
            ).fetchone()
            self.subscribers = [x for x in json.loads(subs) if isinstance(x, str)]
            self.legacy_options = {
                k: v
                for k, v in json.loads(opts).items()
                if k in DEFAULT_OPTIONS and type(v) is bool
            }
            self.tasks = {}
            for key, payload in db.execute(
                "SELECT id,payload FROM tasks ORDER BY rowid"
            ):
                task = json.loads(payload)
                self.tasks[key] = task
                if task.get("status") in ("queued", "processing"):
                    task.update(
                        status="failed",
                        error="Processing interrupted by server restart",
                    )
                    db.execute(
                        "UPDATE tasks SET payload=? WHERE id=?",
                        (json.dumps(task, ensure_ascii=False), key),
                    )

    def file_path(self, relative: str) -> Path:
        """Resolve a persisted path without allowing it to escape the data directory."""
        if not isinstance(relative, str) or not relative:
            raise ValueError("Invalid file path")
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root) or path == self.root:
            raise ValueError("File path outside plugin data")
        return path

    def save(self, key=None):
        """Persist one changed task or reconcile the full state during maintenance.

        Args:
            key: Task ID to upsert, or None for legacy migration and shutdown.
        """
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            if key is None:
                db.execute(
                    "UPDATE legacy SET subscribers=?, options=? WHERE id=1",
                    (
                        json.dumps(self.subscribers),
                        json.dumps(self.legacy_options if self.subscribers else {}),
                    ),
                )
                db.executemany(
                    "DELETE FROM tasks WHERE id=?",
                    [
                        (k,)
                        for (k,) in db.execute("SELECT id FROM tasks")
                        if k not in self.tasks
                    ],
                )
            db.executemany(
                "INSERT INTO tasks VALUES (?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                (
                    (k, json.dumps(self.tasks[k], ensure_ascii=False))
                    for k in ([key] if key is not None else self.tasks)
                ),
            )

    def record_open(self, key):
        """Increment a persisted task's daily counter without storing visitor data."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute(
                """INSERT INTO daily_opens SELECT id,?,1 FROM tasks WHERE id=?
                ON CONFLICT(task_id,day) DO UPDATE SET opens=opens+1""",
                (date.today().isoformat(), key),
            )

    def statistics(self, days, classes):
        """Return zero-filled daily totals by class and totals by task."""
        today = date.today()
        dates = [(today - timedelta(days=i)).isoformat() for i in reversed(range(days))]
        offsets = {day: i for i, day in enumerate(dates)}
        series = {name: [0] * days for name in classes}
        totals = {}
        with closing(sqlite3.connect(self.path)) as db:
            for key, day, count in db.execute(
                "SELECT task_id,day,opens FROM daily_opens WHERE day BETWEEN ? AND ?",
                (dates[0], dates[-1]),
            ):
                name = self.tasks.get(key, {}).get("class_name")
                if name:
                    if name not in series:
                        series[name] = [0] * days
                    series[name][offsets[day]] += count
                    totals[key] = totals.get(key, 0) + count
        return {"dates": dates, "classes": series, "tasks": totals}

    def delete_task(self, key):
        """Remove owned files before dropping the task and its daily counters."""
        task = self.tasks[key]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", key) or task.get("id") != key:
            raise ValueError("任务标识无效")
        pdf = self.file_path(task.get("path"))
        images = self.root / "images" / key
        if (
            not pdf.is_relative_to(self.root / "files")
            or pdf.suffix.lower() != ".pdf"
            or pdf != self.root / task["path"]
            or images.resolve() != images
            or any(
                other != key and t.get("path") == task["path"]
                for other, t in self.tasks.items()
            )
        ):
            raise ValueError("文件路径不安全或仍被其他任务引用")
        legacy = self.root / "state.json"
        if legacy.is_file():
            snapshot = json.loads(legacy.read_text(encoding="utf-8"))
            if key in snapshot.get("tasks", {}):
                del snapshot["tasks"][key]
                temp = legacy.with_suffix(".delete.tmp")
                temp.write_text(
                    json.dumps(snapshot, ensure_ascii=False), encoding="utf-8"
                )
                temp.replace(legacy)
        if images.exists():
            shutil.rmtree(images)
        pdf.unlink(missing_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("DELETE FROM tasks WHERE id=?", (key,))
        del self.tasks[key]
