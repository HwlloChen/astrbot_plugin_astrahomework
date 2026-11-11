"""Persistent plugin state and safe paths for uploaded files."""

import json
from pathlib import Path

# Defaults mirror the group template in _conf_schema.json.
DEFAULT_OPTIONS = {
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
        self.path = self.root / "state.json"
        self.subscribers = []
        self.legacy_options = {}
        self.tasks = {}
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Invalid homework state")
            subscribers = data.get("subscribers", [])
            tasks = data.get("tasks", {})
            if not isinstance(subscribers, list) or not isinstance(tasks, dict):
                raise ValueError("Invalid homework state")
            self.subscribers = [s for s in subscribers if isinstance(s, str)]
            options = data.get("options", {})
            if isinstance(options, dict):
                self.legacy_options = {
                    key: value
                    for key, value in options.items()
                    if key in DEFAULT_OPTIONS and type(value) is bool
                }
            self.tasks = {
                k: v
                for k, v in tasks.items()
                if isinstance(k, str) and isinstance(v, dict)
            }
            for task in self.tasks.values():
                if task.get("status") in ("queued", "processing"):
                    task.update(
                        status="failed",
                        error="Processing interrupted by server restart",
                    )
            # Do not discard legacy subscriptions until native config is persisted.

    def file_path(self, relative: str) -> Path:
        """Resolve a persisted path without allowing it to escape the data directory."""
        if not isinstance(relative, str) or not relative:
            raise ValueError("Invalid file path")
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root) or path == self.root:
            raise ValueError("File path outside plugin data")
        return path

    def save(self):
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(
                {
                    "subscribers": self.subscribers,
                    "options": self.legacy_options if self.subscribers else {},
                    "tasks": self.tasks,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        temporary.replace(self.path)
