"""Multi-class regressions; lightweight AstrBot doubles for lifecycle commands."""

import asyncio
import copy
import importlib
import importlib.util
import json
import sys
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT.parent))
classes = importlib.import_module("astrbot_plugin_astrahomework.classes")
state_module = importlib.import_module("astrbot_plugin_astrahomework.state")
CONFIG = {
    "classes": [
        {"class_name": "A", "token": "token-a"},
        {"class_name": "B", "token": "token-b"},
    ]
}


class IdentityTests(unittest.TestCase):
    def test_empty_duplicate_and_invalid_registry_fail_closed(self):
        bad = [
            [],
            [{"class_name": "A", "token": ""}],
            [{"class_name": "", "token": "token-a"}],
            [
                {"class_name": "A", "token": "token-a"},
                {"class_name": " A ", "token": "different"},
            ],
            [
                {"class_name": "A", "token": "token-a"},
                {"class_name": "B", "token": " token-a "},
            ],
            [{"class_name": "A", "token": "   "}],
            [{"class_name": "A", "token": "non ascii 非"}],
            [None],
        ]
        for entries in bad:
            config = {"classes": entries, "api_token": "legacy"}
            with self.subTest(entries=entries):
                self.assertEqual(classes.class_credentials(config), {})
                self.assertIsNone(classes.authenticated_class(config, "Bearer legacy"))
                self.assertIsNone(classes.authenticated_class(config, "Bearer token-a"))
                self.assertEqual(classes.matching_groups(config, "A"), [])

    def test_token_normalization_and_own_identity(self):
        config = {"classes": [{"class_name": " A ", "token": " token-a "}]}
        self.assertEqual(classes.authenticated_class(config, "Bearer token-a"), "A")
        self.assertIsNone(classes.authenticated_class(config, "Bearer token-b"))

    def test_runtime_schema_dropdown(self):
        class Config(dict):
            pass

        config = Config(copy.deepcopy(CONFIG))
        config.schema = json.loads((ROOT / "_conf_schema.json").read_text())
        classes.refresh_class_options(config)
        field = config.schema["groups"]["templates"]["group"]["items"]["class_name"]
        self.assertEqual(field["options"], ["", "A", "B"])
        self.assertIs(
            config.schema["groups"]["templates"]["group"]["items"]["enabled"][
                "default"
            ],
            False,
        )
        config["classes"][1]["token"] = "token-a"
        classes.refresh_class_options(config)
        self.assertEqual(field["options"], [""])

    def test_explicit_enabled_valid_class_and_duplicate_umo(self):
        config = {
            **CONFIG,
            "groups": [
                {"umo": "a", "class_name": "A", "enabled": True},
                {"umo": "b", "class_name": "B", "enabled": True},
                {"umo": "missing", "class_name": "A"},
                {"umo": "false", "class_name": "A", "enabled": False},
                {"umo": "truthy", "class_name": "A", "enabled": 1},
                {"umo": "legacy", "enabled": True},
                {"umo": "duplicate", "class_name": "A", "enabled": True},
                {"umo": "duplicate", "class_name": "B", "enabled": True},
            ],
        }
        self.assertEqual(
            [g["umo"] for g in classes.matching_groups(config, "A")], ["a"]
        )
        self.assertEqual(
            [g["umo"] for g in classes.matching_groups(config, "B")], ["b"]
        )


try:
    import aiohttp
except ImportError:
    aiohttp = None


@unittest.skipUnless(aiohttp, "Install aiohttp")
class PluginTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        # Exercise real plugin methods, not AstrBot dispatch or model APIs.
        def decorator(*args, **kwargs):
            def wrap(func):
                func.command = decorator
                return func

            return wrap

        api = types.ModuleType("astrbot.api")
        api.logger = Mock()
        event = types.ModuleType("astrbot.api.event")
        event.AstrMessageEvent = Mock
        event.filter = types.SimpleNamespace(
            llm_tool=decorator,
            command_group=decorator,
            permission_type=decorator,
            PermissionType=types.SimpleNamespace(ADMIN="admin"),
        )
        star = types.ModuleType("astrbot.api.star")
        star.Star = type("Star", (), {"__init__": lambda self, context: None})
        star.Context = Mock
        star.StarTools = Mock()
        processor = types.ModuleType("astrbot_plugin_astrahomework.processor")
        processor.HomeworkProcessor = Mock
        components = types.ModuleType("astrbot.api.message_components")
        components.Plain = lambda text: text
        components.File = Mock()
        components.Image = Mock()
        chain = types.ModuleType("astrbot.core.message.message_event_result")
        chain.MessageChain = list
        with patch.dict(
            sys.modules,
            {
                "astrbot.api": api,
                "astrbot.api.event": event,
                "astrbot.api.star": star,
                "astrbot.api.message_components": components,
                "astrbot.core.message.message_event_result": chain,
                "fitz": sys.modules.get("fitz", types.ModuleType("fitz")),
                "astrbot_plugin_astrahomework.processor": processor,
            },
        ):
            spec = importlib.util.spec_from_file_location(
                "astrbot_plugin_astrahomework._test_main", ROOT / "main.py"
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            cls.Plugin = module.HomeworkPlugin
            spec = importlib.util.spec_from_file_location(
                "astrbot_plugin_astrahomework._test_processor", ROOT / "processor.py"
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            cls.Processor = module.HomeworkProcessor

    def plugin(self, config):
        class Config(dict):
            save_config_async = AsyncMock()

        plugin = object.__new__(self.Plugin)
        plugin.config = Config(copy.deepcopy(config))
        plugin.config.save_config_async = AsyncMock()
        plugin._config_lock = asyncio.Lock()
        plugin.api = Mock(start=AsyncMock())
        plugin.state = Mock(tasks={}, subscribers=[], legacy_options={})
        plugin.processor = Mock(
            analyze=AsyncMock(return_value={"homework_pages": [], "summary": "ok"}),
            broadcast=AsyncMock(return_value=[]),
        )
        return plugin

    async def test_history_is_scoped_to_group_class_and_existing_share(self):
        group = {
            "umo": "p:GroupMessage:1",
            "group_id": "1",
            "class_name": "A",
            "enabled": True,
            "ai_query": True,
        }
        plugin = self.plugin(
            {**CONFIG, "groups": [group], "public_url": "https://school.test/"}
        )
        event = Mock(unified_msg_origin=group["umo"])
        event.get_group_id.return_value = "1"
        event.is_private_chat.return_value = False
        task = {
            "class_name": "A",
            "modified": "2026-11-01T23:59:59",
            "status": "completed",
            "shares": {
                "other": {"umo": "other", "pdf": True},
                "mine": {
                    "umo": group["umo"],
                    "images": True,
                    "pdf": True,
                    "summary": True,
                },
            },
            "result": {
                "summary": "notes",
                "homework_pages": [{"page": 7, "content": "math"}],
            },
            "error": "secret",
        }
        plugin.state.tasks = {
            "job": task,
            "foreign": {**task, "class_name": "B"},
            "peer": {**task, "shares": {"peer-key": {"umo": "other"}}},
        }

        async def query(**kw):
            return json.loads(await plugin.query_group_homework(event, **kw))

        data = await query(start="2026-11-01", end="2026-11-01")
        (item,) = data["items"]
        self.assertEqual(
            item["homework_pages"],
            [
                {
                    "page": 7,
                    "content": "math",
                    "image_url": "https://school.test/share/mine/image/7",
                }
            ],
        )
        self.assertEqual(item["pdf_url"], "https://school.test/share/mine/pdf")
        self.assertNotIn("notes", str(data))
        self.assertNotIn("secret", str(data))
        self.assertEqual(
            (await query(board_id="job", include_summary=True))["items"][0]["summary"],
            "notes",
        )
        task["shares"]["mine"].update(summary=False, pdf=False, images=False)
        detail = (await query(board_id="job", include_summary=True))["items"][0]
        self.assertIsNone(detail["pdf_url"])
        self.assertIsNone(detail["homework_pages"][0]["image_url"])
        self.assertNotIn("summary", detail)
        for key in ("peer", "foreign", "unknown"):
            self.assertEqual(await query(board_id=key), await query(board_id="missing"))
        task["shares"].clear()
        self.assertIn("error", await query(board_id="job"))
        current = plugin.config["groups"][0]
        for changes in (
            {"ai_query": 1},
            {"enabled": False},
            {"group_id": "2"},
            {"class_name": "invalid"},
        ):
            plugin.config["groups"] = [{**current, **changes}]
            self.assertIn("error", await query())
        plugin.config["groups"] = [current, current]
        self.assertIn("error", await query())
        plugin.config["groups"] = [current]
        event.is_private_chat.return_value = True
        self.assertIn("error", await query())

    async def test_history_bounds_and_unfinished_work(self):
        plugin = self.plugin(
            {**CONFIG, "groups": [{"umo": "g", "class_name": "A", "enabled": True}]}
        )
        event = Mock(unified_msg_origin="g")
        event.get_group_id.return_value = "1"
        event.is_private_chat.return_value = False

        async def query(**kw):
            return json.loads(await plugin.query_group_homework(event, **kw))

        self.assertIn("error", await query())
        plugin.config["groups"][0]["ai_query"] = True
        now = datetime.now()
        plugin.state.tasks = {
            str(i): {
                "class_name": "A",
                "recipient_umos": ["g"],
                "status": ["queued", "processing", "failed"][i % 3],
                "uploaded_at": (now - timedelta(days=i)).isoformat(),
                "error": "private",
                "result": {"summary": "hidden"},
            }
            for i in range(10)
        }
        plugin.state.tasks["peer"] = {
            **plugin.state.tasks["0"],
            "recipient_umos": ["other"],
        }
        result = await query()
        self.assertEqual([t["board_id"] for t in result["items"]], list("01234"))
        self.assertTrue(result["has_more"])
        self.assertNotIn("private", str(result))
        self.assertNotIn("hidden", str(result))
        self.assertEqual(len((await query(limit=20))["items"]), 7)
        self.assertEqual(
            len(
                (
                    await query(
                        limit=20, start=(now - timedelta(days=12)).date().isoformat()
                    )
                )["items"]
            ),
            10,
        )
        for kw in (
            {"limit": True},
            {"limit": 21},
            {"limit": 0},
            {"start": "bad"},
            {"start": "2026-02-01", "end": "2026-01-01"},
            {"include_summary": True},
        ):
            self.assertIn("error", await query(**kw))

    async def test_dashboard_authorization_retry_and_revocation(self):
        admin = importlib.import_module("astrbot_plugin_astrahomework.admin")
        plugin = self.plugin(
            {**CONFIG, "groups": [{"umo": "group", "class_name": "A", "enabled": True}]}
        )
        plugin.api.running = set()
        plugin.api.deleting = set()
        plugin.state.tasks["job"] = {
            "id": "job",
            "status": "failed",
            "class_name": "A",
            "path": "private.pdf",
        }
        context = Mock()
        web = types.ModuleType("astrbot.api.web")
        web.request = Mock(
            username=None, query=Mock(get=lambda key, default=None, **kwargs: default)
        )
        web.json_response = lambda body, status_code=200: (status_code, body)
        with patch.dict(sys.modules, {"astrbot.api.web": web}):
            admin.register_admin(context, plugin)
        overview, change = [
            call.args[1] for call in context.register_web_api.call_args_list
        ]
        self.assertEqual((await overview())[0], 403)
        self.assertEqual((await change())[0], 403)
        web.request.username = "admin"
        view = json.dumps((await overview())[1])
        for secret in ("token-a", "private.pdf"):
            self.assertNotIn(secret, view)
        web.request.json = AsyncMock(return_value={"action": "retry", "id": "job"})
        self.assertTrue((await change())[1]["ok"])
        self.assertEqual((await change())[1]["status"], "error")
        plugin.api.enqueue.assert_called_once_with("job")
        task = plugin.state.tasks["job"]
        task.update(status="completed", shares={"secret": {}})
        await admin.apply_change(plugin, {"action": "revoke", "id": "job"})
        self.assertEqual(task["shares"], {})
        group = {
            "action": "group",
            "umo": "group",
            "class_name": "B",
            "enabled": False,
            **state_module.DEFAULT_OPTIONS,
        }
        plugin.config.save_config_async.side_effect = OSError()
        with self.assertRaises(OSError):
            await admin.apply_change(plugin, group)
        self.assertEqual(plugin.config["groups"][0]["class_name"], "A")

    async def test_subscribe_defaults_and_repeated_disabled(self):
        plugin = self.plugin(CONFIG)
        event = Mock(unified_msg_origin="group-a")
        event.get_group_id.return_value = "123"
        event.message_obj.group.group_name = "Group"
        for _ in range(2):
            _ = [message async for message in plugin.subscribe_group_homework(event)]
        group = plugin.config["groups"][0]
        self.assertIs(group["enabled"], False)
        self.assertEqual(group["class_name"], "")
        self.assertEqual(len(plugin.config["groups"]), 1)
        plugin.config.save_config_async.assert_awaited_once()
        group.update(class_name="A", enabled=False)
        _ = [message async for message in plugin.subscribe_group_homework(event)]
        self.assertIs(group["enabled"], False)
        self.assertEqual(group["class_name"], "A")
        group["enabled"] = True
        _ = [message async for message in plugin.subscribe_group_homework(event)]
        self.assertIs(group["enabled"], True)

    async def test_legacy_migration_disabled_unassigned_and_save_failure(self):
        plugin = self.plugin(CONFIG)
        plugin.state.subscribers = ["group:a"]
        await plugin.initialize()
        group = plugin.config["groups"][0]
        self.assertIs(group["enabled"], False)
        self.assertEqual(group["class_name"], "")
        self.assertEqual(plugin.state.subscribers, [])
        plugin = self.plugin(CONFIG)
        plugin.state.subscribers = ["group:a"]
        plugin.config.save_config_async.side_effect = OSError("disk")
        with self.assertRaises(OSError):
            await plugin.initialize()
        self.assertEqual(plugin.state.subscribers, ["group:a"])
        plugin.api.start.assert_not_awaited()

    async def test_processing_share_and_broadcast_isolation(self):
        groups = [
            {"umo": "a", "class_name": "A", "enabled": True},
            {"umo": "b", "class_name": "B", "enabled": True},
            {"umo": "disabled", "class_name": "A", "enabled": False},
            {"umo": "legacy", "enabled": True},
        ]
        plugin = self.plugin(
            {**CONFIG, "groups": groups, "public_url": "https://example.test"}
        )
        task = {
            "id": "task",
            "name": "board.pdf",
            "class_name": "A",
            "status": "queued",
        }
        plugin.state.tasks["task"] = task
        await plugin._process("task")
        self.assertEqual([s["umo"] for s in task["shares"].values()], ["a"])
        selected = plugin.processor.broadcast.call_args.args[1]
        self.assertEqual([g["umo"] for g in selected], ["a"])
        context = Mock(send_message=AsyncMock())
        processor = self.Processor(context, plugin.state, plugin.config)
        await processor.broadcast(
            task, [*selected, {**state_module.DEFAULT_OPTIONS, **groups[1]}]
        )
        self.assertEqual(
            [c.args[0] for c in context.send_message.call_args_list], ["a"]
        )
        plugin.config["groups"][0]["enabled"] = False
        context.send_message.reset_mock()
        await processor.broadcast(task, selected)
        context.send_message.assert_not_awaited()

    async def test_missing_invalid_task_class_denied(self):
        for identity in (None, "unknown"):
            plugin = self.plugin(CONFIG)
            plugin.state.tasks["task"] = {"status": "queued", "class_name": identity}
            await plugin._process("task")
            self.assertEqual(plugin.state.tasks["task"]["status"], "failed")
            plugin.processor.analyze.assert_not_awaited()
            plugin.processor.broadcast.assert_not_awaited()

    async def test_reassigned_during_analysis_gets_no_share(self):
        plugin = self.plugin(
            {**CONFIG, "groups": [{"umo": "a", "class_name": "A", "enabled": True}]}
        )
        plugin.state.tasks["task"] = {"status": "queued", "class_name": "A"}

        async def analyze(*args):
            plugin.config["groups"][0]["class_name"] = "B"
            return {"homework_pages": [], "summary": ""}

        plugin.processor.analyze.side_effect = analyze
        await plugin._process("task")
        self.assertEqual(plugin.state.tasks["task"]["shares"], {})
        self.assertEqual(plugin.processor.broadcast.call_args.args[1], [])


if __name__ == "__main__":
    unittest.main()
