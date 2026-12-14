"""Persistent plugin state and safe paths for uploaded files."""

import json
import sqlite3
from contextlib import closing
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
            elif version != 1:
                raise ValueError("Unsupported homework database version")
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
