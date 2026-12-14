"""Package identity, command registration and persisted-state regressions.

These checks need neither aiohttp nor AstrBot, so they always run. HTTP, model and
lifecycle behavior is covered by test_http.py, test_batch_processing.py and
test_errors.py instead of duplicating it here.
"""

import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT.parent))

from astrbot_plugin_astrahomework.state import (  # noqa: E402
    DEFAULT_OPTIONS,
    HomeworkState,
)


class PackageIdentityTests(unittest.TestCase):
    def test_metadata_matches_directory_and_data_dir(self):
        # AstrBot resolves the plugin by directory name; a mismatch breaks installs and updates.
        self.assertEqual(ROOT.name, "astrbot_plugin_astrahomework")
        metadata = (ROOT / "metadata.yaml").read_text(encoding="utf-8")
        self.assertIn("name: astrbot_plugin_astrahomework\n", metadata)
        self.assertRegex(metadata, r"(?m)^version: v\d+\.\d+\.\d+$")
        self.assertEqual(metadata.count("display_name:"), 1)

        source = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
        calls = [
            node
            for node in ast.walk(source)
            if isinstance(node, ast.Call)
            and ast.unparse(node.func) == "StarTools.get_data_dir"
        ]
        self.assertEqual(len(calls), 1)
        self.assertEqual(ast.literal_eval(calls[0].args[0]), ROOT.name)

    def test_group_commands_are_registered_admin_only(self):
        source = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
        plugin = next(node for node in source.body if isinstance(node, ast.ClassDef))
        handlers = {
            node.name: node
            for node in plugin.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        self.assertEqual(
            ast.unparse(handlers["homework_commands"].decorator_list[0]),
            "filter.command_group('homework')",
        )
        for name, command in (
            ("subscribe_group_homework", "subscribe"),
            ("unsubscribe_group_homework", "unsubscribe"),
            ("homework_group_status", "status"),
        ):
            with self.subTest(command=command):
                decorators = [
                    ast.unparse(item) for item in handlers[name].decorator_list
                ]
                self.assertIn(f"homework_commands.command('{command}')", decorators)
                self.assertIn(
                    "filter.permission_type(filter.PermissionType.ADMIN)", decorators
                )


class StateTests(unittest.TestCase):
    def test_defaults_match_the_schema_switches(self):
        # Identity fields (umo/group_name/...) are not switches and stay out of DEFAULT_OPTIONS.
        schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
        items = schema["groups"]["templates"]["group"]["items"]
        switches = {
            name
            for name, item in items.items()
            if item.get("type") == "bool" and name != "enabled"
        }
        self.assertEqual(set(DEFAULT_OPTIONS), switches)
        for name in switches:
            self.assertIs(type(DEFAULT_OPTIONS[name]), bool, name)

    def test_interrupted_tasks_fail_and_paths_stay_inside_root(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "state.json").write_text(
                json.dumps({"tasks": {"task": {"status": "processing"}}})
            )
            state = HomeworkState(root)
            self.assertEqual(state.tasks["task"]["status"], "failed")
            self.assertEqual(
                state.file_path("files/a.pdf"), root.resolve() / "files/a.pdf"
            )
            for unsafe in ("../escape.pdf", "/tmp/escape.pdf", "", None):
                with self.subTest(path=unsafe), self.assertRaises(ValueError):
                    state.file_path(unsafe)

    def test_sqlite_import_is_atomic_and_does_not_resurrect_revoked_links(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            legacy = root / "state.json"
            legacy.write_text('{"tasks":{"broken":false}}')
            with self.assertRaises(ValueError):
                HomeworkState(root)
            original = json.dumps(
                {
                    "tasks": {
                        "id": {
                            "status": "completed",
                            "shares": {"secret": {"pdf": True}},
                            "result": {"summary": "ok"},
                        }
                    }
                }
            )
            legacy.write_text(original)
            state = HomeworkState(root)
            self.assertTrue(state.tasks["id"]["shares"]["secret"]["pdf"])
            state.tasks["id"]["shares"] = {}
            state.save("id")
            self.assertEqual(HomeworkState(root).tasks["id"]["shares"], {})
            self.assertEqual(legacy.read_text(), original)

    def test_legacy_subscriptions_survive_until_config_migration(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "state.json").write_text(
                json.dumps(
                    {
                        "options": {"send_pdf_link": False, "unknown": True},
                        "subscribers": ["group:123"],
                    }
                )
            )
            state = HomeworkState(root)
            self.assertEqual(state.subscribers, ["group:123"])
            self.assertEqual(state.legacy_options, {"send_pdf_link": False})
            state.save()
            self.assertEqual(HomeworkState(root).subscribers, ["group:123"])
            # Once migrated, legacy options must not linger in state.
            state.subscribers = []
            state.save()
            self.assertEqual(HomeworkState(root).legacy_options, {})


if __name__ == "__main__":
    unittest.main()
