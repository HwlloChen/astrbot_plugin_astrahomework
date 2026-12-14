"""Regression coverage for safe processing and delivery diagnostics."""

import importlib
import traceback
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_classes
from test_batch_processing import load_processor

errors = importlib.import_module("astrbot_plugin_astrahomework.errors")


class ErrorFormattingTests(unittest.TestCase):
    def test_malformed_classes_and_empty_timeout(self):
        for classes in (None, 42, "invalid", {}, [None, 1, {"token": None}]):
            with self.subTest(classes=classes):
                text = errors.format_processing_error(
                    "LLM generation",
                    TimeoutError(),
                    {"classes": classes},
                    "2/3, pages 5-8",
                )
                self.assertIn("TimeoutError: Operation timed out", text)
                self.assertIn("2/3, pages 5-8", text)

    def test_secrets_urls_and_complete_traceback(self):
        config = {"api_token": "legacy-secret", "classes": [{"token": "class-secret"}]}
        raw = (
            "legacy-secret class-secret Bearer bearer-secret api_token=other-secret "
            "https://user:password@example.test/share/capability-secret/pdf?token=query-secret#fragment-secret "
            "/share/relative-secret/pdf"
        )
        try:
            raise RuntimeError(raw + "x" * 2000)
        except RuntimeError as exc:
            text = errors.sanitize_error(
                "".join(traceback.format_exception(exc)), config, limit=None
            )
        for secret in (
            "legacy-secret",
            "class-secret",
            "bearer-secret",
            "other-secret",
            "password",
            "capability-secret",
            "query-secret",
            "fragment-secret",
            "relative-secret",
        ):
            self.assertNotIn(secret, text)
        self.assertIn("Traceback", text)
        self.assertIn("RuntimeError", text)
        self.assertGreater(len(text), 2000)


class ProcessorStageTests(unittest.IsolatedAsyncioTestCase):
    async def test_path_extraction_and_provider_keep_original_exception(self):
        module = load_processor()
        for stage in ("PDF path resolution", "PDF extraction", "provider resolution"):
            with self.subTest(stage=stage):
                task = {"id": "task", "path": "file.pdf"}
                state = Mock(file_path=Mock(return_value="path"))
                context = Mock(
                    get_current_chat_provider_id=AsyncMock(
                        side_effect=RuntimeError("provider")
                    )
                )
                processor = module.HomeworkProcessor(context, state, {})
                original = RuntimeError("original")
                if stage == "PDF path resolution":
                    state.file_path.side_effect = original
                extract_error = original if stage == "PDF extraction" else None
                with patch.object(
                    module,
                    "extract_pages",
                    side_effect=extract_error,
                    return_value=(["text"], ["image"]),
                ):
                    with self.assertRaises(RuntimeError):
                        await processor.analyze(
                            task, {"homework": True, "summary": True}, [{"umo": "a"}]
                        )
                self.assertEqual(task["processing_stage"], stage)
                self.assertNotIn("processing_batch", task)


@unittest.skipUnless(test_classes.aiohttp, "Install aiohttp")
class DeliveryErrorTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        test_classes.PluginTests.setUpClass()

    def setUp(self):
        self.groups = [
            {"umo": umo, "class_name": "A", "enabled": True} for umo in ("a", "b")
        ]
        self.plugin = test_classes.PluginTests().plugin(
            {**test_classes.CONFIG, "api_token": "legacy-secret", "groups": self.groups}
        )
        self.task = {
            "id": "task-id",
            "class_name": "A",
            "name": "board.pdf",
            "path": "file.pdf",
        }
        self.plugin.state.tasks["task-id"] = self.task

    async def test_per_group_details_and_sanitized_full_log(self):
        module = load_processor()
        context = Mock(
            send_message=AsyncMock(
                side_effect=[
                    RuntimeError(
                        "token-a legacy-secret https://example.test/share/private-cap/pdf"
                    ),
                    None,
                ]
            )
        )
        self.plugin.processor = module.HomeworkProcessor(
            context, self.plugin.state, self.plugin.config
        )
        self.task.update(result={"homework_pages": [], "summary": ""}, shares={})
        with patch.object(module, "logger") as logger:
            result = await self.plugin.processor.broadcast(
                self.task, module.matching_groups(self.plugin.config, "A")
            )
        self.assertEqual(result, ["a"])
        self.assertEqual(context.send_message.await_count, 2)
        self.assertEqual(self.task["delivery_error_details"][0]["umo"], "a")
        detail = self.task["delivery_error_details"][0]["error"]
        self.assertIn("delivery text: RuntimeError", detail)
        logged = logger.error.call_args.args[0]
        self.assertIn("task-id", logged)
        self.assertIn("Traceback", logged)
        for secret in ("token-a", "legacy-secret", "private-cap"):
            self.assertNotIn(secret, logged + detail)
        logger.exception.assert_not_called()

    async def test_broadcast_fallback_preserves_completed_analysis(self):
        self.plugin.processor.broadcast.side_effect = TimeoutError()
        await self.plugin._process("task-id")
        self.assertEqual(self.task["status"], "completed")
        self.assertEqual(self.task["delivery_errors"], ["a", "b"])
        self.assertEqual(
            [d["umo"] for d in self.task["delivery_error_details"]], ["a", "b"]
        )
        for detail in self.task["delivery_error_details"]:
            self.assertIn(
                "delivery broadcast: TimeoutError: Operation timed out", detail["error"]
            )
        self.assertNotIn("processing_stage", self.task)

    async def test_main_failure_uses_context_and_never_persists_it(self):
        async def analyze(task, *args):
            task["processing_stage"] = "output parsing"
            task["processing_batch"] = "2/3, pages 5-8"
            raise ValueError("token-a legacy-secret")

        self.plugin.processor.analyze.side_effect = analyze
        snapshots = []
        self.plugin.state.save.side_effect = lambda key: snapshots.append(
            dict(self.task)
        )
        await self.plugin._process("task-id")
        self.assertIn(
            "output parsing, batch 2/3, pages 5-8: ValueError", self.task["error"]
        )
        self.assertNotIn("token-a", self.task["error"])
        self.assertNotIn("legacy-secret", self.task["error"])
        for saved in snapshots:
            self.assertNotIn("processing_stage", saved)
            self.assertNotIn("processing_batch", saved)
        self.assertNotIn("result", self.task)
        self.assertNotIn("shares", self.task)
