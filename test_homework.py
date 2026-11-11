"""Focused regression tests for persisted paths, model output and HTTP permissions."""

import ast
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT.parent))


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


state_module = load("state")
CLASS_CONFIG = {
    "classes": [
        {"class_name": "A", "token": "secret-a"},
        {"class_name": "B", "token": "secret-b"},
    ]
}


class PluginIdentityTests(unittest.TestCase):
    """Keep astrbot_plugin_astrahomework installation, metadata and persistent storage aligned."""

    def test_package_metadata_and_data_directory(self):
        self.assertEqual(ROOT.name, "astrbot_plugin_astrahomework")
        metadata = (ROOT / "metadata.yaml").read_text(encoding="utf-8")
        self.assertIn("name: astrbot_plugin_astrahomework\n", metadata)
        self.assertIn("author: etaris\n", metadata)
        self.assertRegex(metadata, r"(?m)^version: v\d+\.\d+\.\d+$")
        source = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
        data_calls = [
            node
            for node in ast.walk(source)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and ast.unparse(node.func) == "StarTools.get_data_dir"
        ]
        self.assertEqual(len(data_calls), 1)
        self.assertEqual(
            ast.literal_eval(data_calls[0].args[0]), "astrbot_plugin_astrahomework"
        )


class CommandRegistrationTests(unittest.TestCase):
    def test_command_group_and_handlers_registration(self):
        source = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
        plugin = next(node for node in source.body if isinstance(node, ast.ClassDef))
        handlers = {
            node.name: node
            for node in plugin.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        self.assertEqual(plugin.decorator_list, [])
        group = handlers["homework_commands"]
        self.assertEqual(
            ast.unparse(group.decorator_list[0]), "filter.command_group('homework')"
        )
        self.assertEqual(
            [
                ast.unparse(handlers[name].decorator_list[-1])
                for name in (
                    "subscribe_group_homework",
                    "unsubscribe_group_homework",
                    "homework_group_status",
                )
            ],
            [
                "homework_commands.command('subscribe')",
                "homework_commands.command('unsubscribe')",
                "homework_commands.command('status')",
            ],
        )
        for name in (
            "subscribe_group_homework",
            "unsubscribe_group_homework",
            "homework_group_status",
        ):
            self.assertIn(
                "filter.permission_type(filter.PermissionType.ADMIN)",
                [ast.unparse(item) for item in handlers[name].decorator_list],
            )


class StateTests(unittest.TestCase):
    def test_native_config_defaults_importable(self):
        self.assertEqual(state_module.DEFAULT_OPTIONS["send_pdf_link"], True)
        self.assertEqual(state_module.DEFAULT_OPTIONS["send_homework_images"], False)

    def test_paths_and_interrupted_tasks(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "state.json").write_text(
                json.dumps({"tasks": {"task": {"status": "processing"}}})
            )
            state = state_module.HomeworkState(root)
            self.assertEqual(state.tasks["task"]["status"], "failed")
            self.assertEqual(state.file_path("files/a.pdf"), root / "files/a.pdf")
            for unsafe in ("../escape.pdf", "/tmp/escape.pdf", ""):
                with self.subTest(path=unsafe), self.assertRaises(ValueError):
                    state.file_path(unsafe)

    def test_legacy_subscriptions_survive_until_config_migration(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "state.json").write_text(
                json.dumps(
                    {
                        "options": {"send_pdf_link": False},
                        "subscribers": ["group:123"],
                    }
                )
            )
            state = state_module.HomeworkState(root)
            self.assertEqual(state.subscribers, ["group:123"])
            self.assertEqual(state.legacy_options["send_pdf_link"], False)
            state.save()
            restored = state_module.HomeworkState(root)
            self.assertEqual(restored.legacy_options["send_pdf_link"], False)
            self.assertEqual(
                json.loads((root / "state.json").read_text())["subscribers"],
                ["group:123"],
            )


try:
    import aiohttp  # noqa: F401
except ImportError:
    HTTP_AVAILABLE = False
else:
    HTTP_AVAILABLE = True

try:
    import fitz  # noqa: F401

    import astrbot.api  # noqa: F401
except ImportError:
    PROCESSOR_AVAILABLE = False
else:
    PROCESSOR_AVAILABLE = True


@unittest.skipUnless(PROCESSOR_AVAILABLE, "Install plugin and AstrBot dependencies")
class ProcessingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The processor imports AstrBot at runtime; leave the package installed in normal plugin environments.
        import importlib

        cls.processor = importlib.import_module(
            "astrbot_plugin_astrahomework.processor"
        )

    def test_invalid_model_content(self):
        parse = self.processor.parse_analysis
        self.assertEqual(
            parse('{"homework_pages":[{"page":1,"content":"hi"}],"summary":"ok"}', 1)[
                "summary"
            ],
            "ok",
        )
        for payload in (
            '{"homework_pages":[{"page":true,"content":"x"}],"summary":"ok"}',
            '{"homework_pages":[{"page":2,"content":"x"}],"summary":"ok"}',
            '{"homework_pages":[],"summary":null}',
            '{"homework_pages":[{"page":1,"content":"x"},{"page":1,"content":"y"}],"summary":"ok"}',
            "```json",
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                parse(payload, 1)

    def test_pdf_validation(self):
        with tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / "test.pdf"
            pdf.write_bytes(b"not a PDF")
            with self.assertRaises(ValueError):
                self.processor.validate_pdf(pdf)
            doc = fitz.open()
            doc.new_page()
            doc.save(pdf)
            doc.close()
            self.processor.validate_pdf(pdf)


@unittest.skipUnless(HTTP_AVAILABLE, "Install aiohttp")
class ShareTests(unittest.IsolatedAsyncioTestCase):
    async def test_share_visibility_and_lightbox(self):
        # Import as a package so the API's relative imports resolve.
        import importlib
        from unittest.mock import Mock

        api_module = importlib.import_module("astrbot_plugin_astrahomework.api")
        task = {
            "id": "task-id",
            "class_name": "A",
            "name": "<script>alert(1)</script>.pdf",
            "status": "completed",
            "result": {
                "summary": "PRIVATE SUMMARY",
                "homework_pages": [
                    {"page": 1, "content": "<img src=x onerror=alert(1)>"}
                ],
            },
            "shares": {
                "images-key": {
                    "umo": "group-a",
                    "images": True,
                    "summary": False,
                    "pdf": False,
                },
                "summary-key": {
                    "umo": "group-b",
                    "images": False,
                    "summary": True,
                    "pdf": True,
                },
            },
        }
        state = Mock(tasks={"task-id": task})
        api = api_module.HomeworkApi(state, None, CLASS_CONFIG)
        request = Mock(match_info={"key": "images-key"})
        response = await api.share(request)
        self.assertNotIn("PRIVATE SUMMARY", response.text)
        self.assertNotIn("今日总结", response.text)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", response.text)
        self.assertIn('class="homework-image"', response.text)
        self.assertIn('data-gallery="homework" data-type="image"', response.text)
        self.assertIn('href="/share/images-key/image/1"', response.text)
        self.assertNotIn("<script>alert(1)</script>", response.text)
        self.assertIn('loading="lazy" decoding="async"', response.text)
        self.assertIn('src="/share/assets/glightbox.min.js"', response.text)
        self.assertIn('href="/share/assets/glightbox.min.css"', response.text)
        self.assertIn('src="/share/assets/share.js"', response.text)
        self.assertIn('href="/share/assets/share.css"', response.text)
        self.assertNotIn("<dialog", response.text)
        self.assertNotIn("<style>", response.text)
        # Inspect only our wrapper; vendor installation is completed separately.
        script = (ROOT / "webui/assets/share.js").read_text(encoding="utf-8")
        self.assertIn("GLightbox({", script)
        self.assertIn("keyboardNavigation: true", script)
        self.assertIn("touchNavigation: true", script)
        # The viewer is image-only: no model text may reach innerHTML.
        self.assertNotIn("innerHTML", script)
        self.assertIn("shell.inert = true", script)
        self.assertIn("opener.focus()", script)
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        self.assertIn(
            "frame-ancestors 'none'", response.headers["Content-Security-Policy"]
        )
        self.assertIn("script-src 'self'", response.headers["Content-Security-Policy"])
        self.assertNotIn(
            "script-src 'unsafe-inline'", response.headers["Content-Security-Policy"]
        )
        request.match_info = {"key": "summary-key", "page": "1"}
        self.assertIn("PRIVATE SUMMARY", (await api.share(request)).text)
        self.assertNotIn('class="homework-image"', (await api.share(request)).text)
        from aiohttp import web

        with self.assertRaises(web.HTTPNotFound):
            await api.image(request)
        request.match_info = {"key": "images-key", "page": "1"}
        with self.assertRaises(web.HTTPNotFound):
            await api.pdf(request)
        request.match_info = {"key": "task-id"}
        with self.assertRaises(web.HTTPNotFound):
            await api.share(request)


@unittest.skipUnless(HTTP_AVAILABLE, "Install aiohttp")
class ApiRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_config_route_handlers_are_callable(self):
        import importlib
        from unittest.mock import Mock

        from aiohttp import web

        api_module = importlib.import_module("astrbot_plugin_astrahomework.api")
        api = api_module.HomeworkApi(
            Mock(), None, {"bind_host": "127.0.0.1", "port": 0}
        )
        app = web.Application()
        app.add_routes(
            [
                web.get("/config", api.configuration),
            ]
        )
        self.assertTrue(all(callable(route.handler) for route in app.router.routes()))


@unittest.skipUnless(HTTP_AVAILABLE, "Install aiohttp")
class LifecycleRegressionTests(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(PROCESSOR_AVAILABLE, "Install PyMuPDF and AstrBot")
    async def test_disabled_analysis_skips_render_and_model(self):
        import importlib
        from unittest.mock import Mock, patch

        module = importlib.import_module("astrbot_plugin_astrahomework.processor")
        context = Mock()
        processor = module.HomeworkProcessor(context, Mock(), {})
        with patch.object(module, "extract_pages") as extract:
            result = await processor.analyze(
                {}, {"homework": False, "summary": False}, []
            )
        self.assertEqual(result, {"homework_pages": [], "summary": ""})
        extract.assert_not_called()
        context.llm_generate.assert_not_called()

    @unittest.skipUnless(PROCESSOR_AVAILABLE, "Install PyMuPDF and AstrBot")
    async def test_single_model_call_discards_disabled_content(self):
        import importlib
        from unittest.mock import AsyncMock, Mock, patch

        module = importlib.import_module("astrbot_plugin_astrahomework.processor")
        context = Mock(
            llm_generate=AsyncMock(
                return_value=Mock(
                    completion_text='{"homework_pages":[{"page":1,"content":"private"}],"summary":"ok"}'
                )
            )
        )
        with tempfile.TemporaryDirectory() as folder:
            state = state_module.HomeworkState(Path(folder))
            processor = module.HomeworkProcessor(
                context, state, {"provider_id": "model"}
            )
            with patch.object(
                module, "extract_pages", return_value=(["text"], ["image"])
            ):
                result = await processor.analyze(
                    {"id": "task", "path": "files/a.pdf"},
                    {"homework": False, "summary": True},
                    [],
                )
        self.assertEqual(result, {"homework_pages": [], "summary": "ok"})
        context.llm_generate.assert_awaited_once()

    @unittest.skipUnless(PROCESSOR_AVAILABLE, "Install PyMuPDF and AstrBot")
    async def test_duplicate_group_does_not_broaden_capability(self):
        import importlib
        from unittest.mock import AsyncMock, Mock

        module = importlib.import_module("astrbot_plugin_astrahomework.main")
        plugin = object.__new__(module.HomeworkPlugin)
        plugin.config = {
            **CLASS_CONFIG,
            "groups": [
                {
                    "umo": "group",
                    "class_name": "A",
                    "enabled": True,
                    "send_pdf_link": False,
                },
                {
                    "umo": "group",
                    "class_name": "A",
                    "enabled": True,
                    "send_pdf_link": True,
                },
            ],
        }
        plugin.state = Mock(tasks={"task": {"status": "queued", "class_name": "A"}})
        plugin.processor = Mock(
            analyze=AsyncMock(return_value={"homework_pages": [], "summary": ""}),
            broadcast=AsyncMock(return_value=[]),
        )
        await plugin._process("task")
        shares = plugin.state.tasks["task"]["shares"]
        self.assertEqual(len(shares), 0)
        self.assertEqual(len(plugin.processor.broadcast.call_args.args[1]), 0)

    async def test_shutdown_marks_waiting_upload_failed(self):
        import asyncio
        import importlib
        from unittest.mock import Mock

        module = importlib.import_module("astrbot_plugin_astrahomework.api")
        entered = asyncio.Event()

        async def process(key):
            entered.set()
            await asyncio.Event().wait()

        state = Mock(
            tasks={"first": {"status": "processing"}, "second": {"status": "queued"}}
        )
        api = module.HomeworkApi(state, process, {})
        first = asyncio.create_task(api.run_job("first"))
        api.jobs.add(first)
        await entered.wait()
        second = asyncio.create_task(api.run_job("second"))
        api.jobs.add(second)
        await asyncio.sleep(0)
        await api.stop()
        self.assertTrue(first.cancelled())
        self.assertTrue(second.cancelled())
        self.assertEqual(state.tasks["second"]["status"], "failed")

    async def test_shutdown_marks_not_started_upload_failed(self):
        import asyncio
        import importlib
        from unittest.mock import AsyncMock, Mock

        module = importlib.import_module("astrbot_plugin_astrahomework.api")
        state = Mock(tasks={"task": {"status": "queued"}})
        process = AsyncMock()
        api = module.HomeworkApi(state, process, {})
        job = asyncio.create_task(api.run_job("task"))
        api.jobs.add(job)
        await api.stop()
        self.assertEqual(state.tasks["task"]["status"], "failed")
        process.assert_not_awaited()

    @unittest.skipUnless(PROCESSOR_AVAILABLE, "Install PyMuPDF and AstrBot")
    async def test_delivery_cancellation_preserves_completed_analysis(self):
        import asyncio
        import importlib
        from unittest.mock import AsyncMock, Mock

        module = importlib.import_module("astrbot_plugin_astrahomework.main")
        plugin = object.__new__(module.HomeworkPlugin)
        plugin.config = {
            **CLASS_CONFIG,
            "groups": [{"umo": "group", "class_name": "A", "enabled": True}],
        }
        plugin.state = Mock(tasks={"task": {"status": "queued", "class_name": "A"}})
        plugin.processor = Mock(
            analyze=AsyncMock(return_value={"homework_pages": [], "summary": "ok"}),
            broadcast=AsyncMock(side_effect=asyncio.CancelledError),
        )
        with self.assertRaises(asyncio.CancelledError):
            await plugin._process("task")
        self.assertEqual(plugin.state.tasks["task"]["status"], "completed")
        self.assertEqual(plugin.state.tasks["task"]["delivery_errors"], ["group"])

    async def test_empty_share_and_non_boolean_permissions_fail_closed(self):
        import importlib
        from unittest.mock import Mock

        from aiohttp import web

        module = importlib.import_module("astrbot_plugin_astrahomework.api")
        task = {
            "id": "task",
            "class_name": "A",
            "name": "test.pdf",
            "status": "completed",
            "result": {"homework_pages": [], "summary": "SECRET"},
            "shares": {"key": {"images": "false", "summary": 1, "pdf": "false"}},
        }
        api = module.HomeworkApi(Mock(tasks={"task": task}), None, CLASS_CONFIG)
        request = Mock(match_info={"key": "key", "page": "1"})
        response = await api.share(request)
        self.assertIn("暂无可分享内容", response.text)
        self.assertNotIn("SECRET", response.text)
        self.assertNotIn('href="/share/key/pdf"', response.text)
        with self.assertRaises(web.HTTPNotFound):
            await api.pdf(request)
        task["shares"]["key"] = {"images": True}
        response = await api.share(request)
        self.assertIn("暂无作业图片", response.text)
        for page in ("1" * 5000, "²", "١", "0", "-1"):
            request.match_info["page"] = page
            with self.subTest(page=page[:10]), self.assertRaises(web.HTTPNotFound):
                await api.image(request)

    async def test_missing_share_files_and_unsafe_image_paths(self):
        import importlib
        from unittest.mock import Mock

        from aiohttp import web

        module = importlib.import_module("astrbot_plugin_astrahomework.api")
        with tempfile.TemporaryDirectory() as folder:
            state = state_module.HomeworkState(Path(folder))
            state.tasks["task"] = {
                "id": "../../escape",
                "class_name": "A",
                "name": "a.pdf",
                "path": "files/missing.pdf",
                "status": "completed",
                "result": {
                    "homework_pages": [{"page": 1, "content": "x"}],
                    "summary": "",
                },
                "shares": {"key": {"images": True, "pdf": True}},
            }
            api = module.HomeworkApi(state, None, CLASS_CONFIG)
            request = Mock(match_info={"key": "key", "page": "1"})
            with self.assertRaises(web.HTTPNotFound):
                await api.pdf(request)
            with self.assertRaises(web.HTTPNotFound):
                await api.image(request)
            request.headers = {"Authorization": "Bearer 非ASCII"}
            self.assertFalse(api.authorized(request))


if __name__ == "__main__":
    unittest.main()
