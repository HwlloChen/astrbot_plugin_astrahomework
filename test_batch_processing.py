"""Real processor logic with isolated AstrBot imports and simulated model calls."""

import asyncio
import importlib.util
import json
import random
import sys
import tempfile
import types
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from PIL import Image as PillowImage

ROOT = Path(__file__).parent
try:
    import fitz
except ImportError:
    fitz = None


def load_processor():
    # Private package and scoped doubles never replace another test's processor.
    package = types.ModuleType("_homework_batch_tests")
    package.__path__ = [str(ROOT)]
    api = types.ModuleType("astrbot.api")
    api.logger = Mock()
    components = types.ModuleType("astrbot.api.message_components")
    components.File = components.Image = components.Plain = Mock()
    chain = types.ModuleType("astrbot.core.message.message_event_result")
    chain.MessageChain = list
    doubles = {
        package.__name__: package,
        "astrbot.api": api,
        "astrbot.api.message_components": components,
        "astrbot.core.message.message_event_result": chain,
        "fitz": fitz or types.ModuleType("fitz"),
    }
    with patch.dict(sys.modules, doubles):
        spec = importlib.util.spec_from_file_location(
            package.__name__ + ".processor", ROOT / "processor.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def response(pages=(), summary="batch"):
    return Mock(
        completion_text=json.dumps(
            {
                "homework_pages": [{"page": p, "content": f"work-{p}"} for p in pages],
                "summary": summary,
            }
        )
    )


def batch_pages(kwargs):
    """Return the page numbers requested by one batch prompt."""
    return [
        page["page"]
        for page in json.loads(kwargs["prompt"].split("\n", 1)[1])["current_pages"]
    ]


@unittest.skipUnless(fitz, "Install PyMuPDF for compression tests")
class CompressionTests(unittest.TestCase):
    def test_visual_compression_keeps_dimensions_and_reduces_mixed_page(self):
        from PIL import ImageChops, ImageDraw, ImageStat

        module = load_processor()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            randomizer = random.Random(42)
            bitmap = PillowImage.new("RGB", (900, 600), "white")
            draw = ImageDraw.Draw(bitmap)
            for y in range(230, 580):
                for x in range(30, 870):
                    value = max(
                        0, min(255, int(70 + x / 9 + y / 12 + randomizer.gauss(0, 8)))
                    )
                    bitmap.putpixel(
                        (x, y), (value, min(255, value + 10), max(0, value - 10))
                    )
            draw.text(
                (30, 30),
                "HOMEWORK: Complete exercises 1-8. Show every step.",
                fill="black",
                font_size=28,
            )
            draw.line((30, 100, 870, 100), fill="black", width=2)
            draw.line((30, 150, 870, 150), fill="blue", width=3)
            draw.line((30, 190, 870, 190), fill="red", width=3)
            source = BytesIO()
            bitmap.save(source, format="PNG")
            pdf = root / "mixed.pdf"
            with fitz.open() as document:
                page = document.new_page(width=600, height=400)
                page.insert_image(page.rect, stream=source.getvalue())
                original = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
                reference = PillowImage.frombytes(
                    "RGB", (original.width, original.height), original.samples
                )
                png_bytes = original.tobytes("png")
                document.save(pdf)
            _, images = module.extract_pages(pdf, root / "images")
            compressed = Path(images[0])
            self.assertEqual(compressed.suffix, ".webp")
            self.assertLess(compressed.stat().st_size, len(png_bytes) * 0.6)
            with PillowImage.open(compressed) as result:
                self.assertEqual(result.size, reference.size)
                difference = ImageStat.Stat(
                    ImageChops.difference(reference, result.convert("RGB"))
                ).mean
                self.assertLess(max(difference), 6)
                # Text and fine lines are checked separately from the photograph area.
                text_difference = ImageStat.Stat(
                    ImageChops.difference(
                        reference.crop((0, 0, 900, 220)),
                        result.convert("RGB").crop((0, 0, 900, 220)),
                    )
                ).mean
                self.assertLess(max(text_difference), 3)
            print(
                f"\nMixed whiteboard: PNG {len(png_bytes)} → WebP {compressed.stat().st_size} bytes; "
                f"dimensions {reference.size}; mean channel error {difference}"
            )

    def test_failed_or_larger_encoding_preserves_original_png(self):
        module = load_processor()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pdf = root / "board.pdf"
            with fitz.open() as document:
                page = document.new_page(width=200, height=120)
                page.insert_text((20, 35), "Homework 1-4")
                original = page.get_pixmap(
                    matrix=fitz.Matrix(1.5, 1.5), alpha=False
                ).tobytes("png")
                document.save(pdf)

            def oversized(_bitmap, output, **kwargs):
                output.write(b"x" * (len(original) + 1))

            for failure in (OSError("encoder unavailable"), oversized):
                with patch.object(
                    PillowImage.Image,
                    "save",
                    side_effect=failure if isinstance(failure, Exception) else None,
                    autospec=True,
                ) as save:
                    if callable(failure):
                        save.side_effect = failure
                    _, images = module.extract_pages(pdf, root / "images")
                output = Path(images[0])
                self.assertEqual(output.suffix, ".png")
                self.assertEqual(output.read_bytes(), original)


class ModelJsonTests(unittest.TestCase):
    def setUp(self):
        self.load = load_processor().load_model_json

    def test_repairs_latex_without_breaking_valid_escapes(self):
        slash = chr(92)
        repaired = self.load(
            '{"summary":"$' + slash + "frac{1}{2}$ and $" + slash + 'alpha$"}'
        )
        self.assertEqual(
            repaired["summary"], "$" + slash + "frac{1}{2}$ and $" + slash + "alpha$"
        )
        # Outside math a valid escape still decodes; an invalid one is preserved.
        self.assertEqual(
            self.load('{"summary":"line' + slash + 'nnext"}'),
            {"summary": "line\nnext"},
        )
        self.assertEqual(
            self.load('{"summary":"' + slash + 'alpha"}'),
            {"summary": slash + "alpha"},
        )

    def test_valid_unicode_escape_is_preserved_and_fence_is_required(self):
        slash = chr(92)
        self.assertEqual(
            self.load('{"summary":"' + slash + 'u4e2d"}'), {"summary": "中"}
        )
        with self.assertRaises(ValueError):
            self.load("```json")
        self.assertEqual(self.load('```json\n{"a":1}\n```'), {"a": 1})


class BatchTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = load_processor()

    def setUp(self):
        self.context = Mock(
            llm_generate=AsyncMock(),
            get_current_chat_provider_id=AsyncMock(return_value="fallback"),
        )
        self.state = Mock(file_path=lambda path: ROOT / path)
        self.processor = self.module.HomeworkProcessor(
            self.context, self.state, {"provider_id": "model"}
        )
        self.task = {"id": "task", "path": "files/test.pdf", "class_name": "A"}
        self.options = {"homework": True, "summary": True}

    async def analyze(self, count, options=None):
        pages = [f"第 {p} 页：\n" + str(p) * 7000 for p in range(1, count + 1)]
        images = [f"{p}.png" for p in range(1, count + 1)]
        with patch.object(self.module, "extract_pages", return_value=(pages, images)):
            return await self.processor.analyze(self.task, options or self.options, [])

    async def test_batches_are_independent_and_concurrently_bounded(self):
        for count in (1, 4, 5, 8, 9):
            with self.subTest(count=count):
                self.context.llm_generate.reset_mock()
                active = 0
                peak = 0

                async def model(**kwargs):
                    nonlocal active, peak
                    if "summary consolidation" not in kwargs["prompt"]:
                        active += 1
                        peak = max(peak, active)
                        await asyncio.sleep(0)
                        active -= 1
                    raw = kwargs["prompt"].split("\n", 1)[1]
                    if isinstance(json.loads(raw), list):
                        return Mock(completion_text='{"summary":"merged"}')
                    indices = batch_pages(kwargs)
                    # Each batch sees only its own pages; nothing is carried over.
                    self.assertEqual(
                        kwargs["image_urls"], [f"{p}.png" for p in indices]
                    )
                    self.assertNotIn("previous_cumulative_summary", kwargs["prompt"])
                    return response(indices, f"batch-{indices[0]}")

                self.context.llm_generate.side_effect = model
                result = await self.analyze(count)
                calls = [
                    c
                    for c in self.context.llm_generate.await_args_list
                    if c.kwargs["image_urls"]
                ]
                self.assertEqual(
                    sorted(len(c.kwargs["image_urls"]) for c in calls),
                    sorted(min(4, count - start) for start in range(0, count, 4)),
                )
                self.assertLessEqual(peak, 3)
                self.assertEqual(
                    [p["page"] for p in result["homework_pages"]],
                    list(range(1, count + 1)),
                )
                for key in (
                    "processing_stage",
                    "processing_batch",
                    "processed_pages",
                    "total_pages",
                ):
                    self.assertNotIn(key, self.task)

    async def test_summaries_merge_in_page_order_once(self):
        self.context.llm_generate.side_effect = [
            response([], "first"),
            response([], "second"),
            response([], "third"),
            Mock(completion_text='{"summary":"merged"}'),
        ]
        result = await self.analyze(9)
        merge = self.context.llm_generate.await_args_list[-1]
        self.assertEqual(merge.kwargs["image_urls"], [])
        self.assertEqual(
            json.loads(merge.kwargs["prompt"].split("\n", 1)[1]),
            ["first", "second", "third"],
        )
        self.assertEqual(result["summary"], "merged")

    async def test_single_batch_skips_the_merge_call(self):
        self.context.llm_generate.side_effect = [response([1], "only")]
        result = await self.analyze(4)
        self.assertEqual(result["summary"], "only")
        self.context.llm_generate.assert_awaited_once()

    async def test_disabled_outputs_still_analyze(self):
        for homework, summary in ((True, False), (False, True)):
            with self.subTest(homework=homework, summary=summary):
                self.context.llm_generate.reset_mock()
                self.context.llm_generate.side_effect = [
                    response([1], "a"),
                    response([], "b"),
                    response([], "c"),
                    response([], "merged"),
                ]
                result = await self.analyze(
                    9, {"homework": homework, "summary": summary}
                )
                self.assertEqual(len(result["homework_pages"]), 1 if homework else 0)
                self.assertEqual(result["summary"], "merged" if summary else "")
        self.context.llm_generate.reset_mock()
        with patch.object(self.module, "extract_pages") as extract:
            result = await self.processor.analyze(
                {}, {"homework": False, "summary": False}, []
            )
        self.assertEqual(result, {"homework_pages": [], "summary": ""})
        extract.assert_not_called()
        self.context.llm_generate.assert_not_awaited()

    async def test_batch_size_validation_and_configuration(self):
        for invalid in (True, False, 0, 17, 2.0, "4", None):
            with self.subTest(invalid=invalid):
                self.processor.config["analysis_batch_size"] = invalid
                with patch.object(self.module, "extract_pages") as extract:
                    with self.assertRaisesRegex(ValueError, "integer from 1 to 16"):
                        await self.processor.analyze(self.task, self.options, [])
                    extract.assert_not_called()
                    self.assertEqual(
                        self.task["processing_stage"], "configuration validation"
                    )
        self.processor.config["analysis_batch_size"] = 2
        self.context.llm_generate.side_effect = [
            response(),
            response(),
            response(),
            Mock(completion_text='{"summary":"merged"}'),
        ]
        with patch.object(
            self.module,
            "extract_pages",
            return_value=(["text"] * 5, [f"{i}.png" for i in range(5)]),
        ):
            await self.processor.analyze(self.task, self.options, [])
        self.assertEqual(
            sorted(
                len(call.kwargs["image_urls"])
                for call in self.context.llm_generate.await_args_list
            ),
            [0, 1, 2, 2],
        )

    def test_parse_bounds_and_summary_only(self):
        parse = self.module.parse_analysis
        self.assertEqual(parse('{"summary":"only"}', 4)["homework_pages"], [])
        for payload in (
            "not json",
            "[]",
            '{"summary":null}',
            '{"homework_pages":[{"page":true,"content":"x"}],"summary":"ok"}',
            '{"homework_pages":[{"page":2,"content":"x"}],"summary":"ok"}',
            '{"homework_pages":[{"page":1,"content":"x"},{"page":1,"content":"y"}],"summary":"ok"}',
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                parse(payload, 1)

    async def test_extra_brace_and_ambiguous_response_retry_only_affected_pages(self):
        calls = []

        async def generate(**kwargs):
            if not kwargs["image_urls"]:
                return response([], "merged")
            start = batch_pages(kwargs)[0]
            calls.append(start)
            if start == 1:
                return response([1])
            text = response([7], r"$\frac{1}{2}$").completion_text
            if calls.count(5) == 1:
                return Mock(completion_text=text + text)
            return Mock(completion_text="```json\n" + text + "\n}\n```")

        self.context.llm_generate.side_effect = generate
        result = await self.analyze(7)
        self.assertEqual([x["page"] for x in result["homework_pages"]], [1, 7])
        self.assertCountEqual(calls, [1, 5, 5])

    def test_malformed_and_duplicate_output(self):
        load = self.module.load_model_json
        self.assertEqual(load('{"summary":"a\nb",}'), {"summary": "a\nb"})
        for raw in (
            '{"summary":"a","summary":"b"}',
            '{"summary":"a"} garbage',
            '{"summary":"a"',
            None,
        ):
            with self.assertRaises(ValueError):
                load(raw)

    async def test_invalid_batch_stops_all_siblings(self):
        bad = '{"homework_pages":[{"page":5,"content":null}],"summary":"x"}'

        async def model(**kwargs):
            if kwargs["image_urls"] and batch_pages(kwargs)[0] == 5:
                return Mock(completion_text=bad)
            await asyncio.sleep(0.01)
            return response()

        self.context.llm_generate.side_effect = model
        with self.assertRaises(ValueError):
            await self.analyze(9)
        self.assertEqual(self.task["processing_stage"], "page analysis")
        self.assertNotIn("result", self.task)

    async def test_summary_is_bounded_and_revalidated(self):
        self.context.llm_generate.side_effect = [
            response([], "a"),
            response([], "b"),
            Mock(completion_text='{"summary":"' + "x" * 21000 + '"}'),
        ]
        result = await self.analyze(5)
        self.assertEqual(len(result["summary"]), 20000)
        self.context.llm_generate.reset_mock()
        self.context.llm_generate.side_effect = [
            response([], "a"),
            response([], "b"),
            Mock(completion_text='{"homework_pages":[]}'),
        ]
        self.assertEqual((await self.analyze(5))["summary"], "a\n\nb")

    async def test_provider_fallback_resolved_once_for_all_batches(self):
        self.processor.config = {"provider_id": " "}
        self.context.llm_generate.side_effect = [
            response(),
            response(),
            response(),
            Mock(completion_text='{"summary":"merged"}'),
        ]
        with patch.object(
            self.module, "extract_pages", return_value=(["text"] * 9, ["image"] * 9)
        ):
            await self.processor.analyze(
                self.task, self.options, [{"umo": "class-a"}, {"umo": "class-b"}]
            )
        self.context.get_current_chat_provider_id.assert_awaited_once_with("class-a")
        self.assertEqual(
            {
                c.kwargs["chat_provider_id"]
                for c in self.context.llm_generate.await_args_list
            },
            {"fallback"},
        )

    async def test_failure_cancels_siblings_without_delivery(self):
        for error in (
            RuntimeError("provider failed"),
            TimeoutError(),
            asyncio.CancelledError(),
        ):
            with self.subTest(error=type(error).__name__):
                self.context.llm_generate.reset_mock()

                async def model(**kwargs):
                    if batch_pages(kwargs)[0] == 5:
                        raise error
                    await asyncio.sleep(0.05)
                    return response()

                self.context.llm_generate.side_effect = model
                with self.assertRaises(type(error)):
                    await self.analyze(9)
                self.assertNotIn("result", self.task)

    async def test_cancellation_while_extracting_does_not_call_the_model(self):
        job = asyncio.create_task(self.analyze(9))
        job.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await job

    async def test_long_message_truncates_only_the_summary(self):
        result = {
            "homework_pages": [{"page": 1, "content": "作业" * 400}],
            "summary": "总结" * 2000,
        }
        self.task.update(
            result=result, shares={"key": {"umo": "group"}}, name="board.pdf"
        )
        group = {
            "umo": "group",
            "class_name": "A",
            "enabled": True,
            "homework": True,
            "summary": True,
            "send_homework_text": True,
            "send_summary": True,
            "send_homework_link": True,
            "send_pdf_link": True,
        }
        self.processor.config = {"public_url": "https://example.org"}
        self.context.send_message = AsyncMock()
        with (
            patch.object(self.module, "matching_groups", return_value=[group]),
            patch.object(
                self.module, "Plain", side_effect=lambda text: Mock(text=text)
            ),
        ):
            await self.processor.broadcast(self.task, [group])
        text = self.context.send_message.await_args_list[0].args[1][0].text
        self.assertLessEqual(len(text), 1500)
        self.assertIn("作业" * 400, text)
        self.assertIn("白板内容页面：https://example.org/share/key", text)
        self.assertIn("白板PDF：https://example.org/share/key/pdf", text)
        self.assertIn("总结已截断", text)
        # The stored result keeps the complete summary for the web page.
        self.assertEqual(self.task["result"]["summary"], "总结" * 2000)

    async def test_image_delivery_uses_webp_and_legacy_png_paths(self):
        group = {"umo": "group", "homework": True, "send_homework_images": True}
        self.task.update(
            name="board.pdf",
            shares={},
            result={"homework_pages": [{"page": 1, "content": "work"}], "summary": ""},
        )
        self.context.send_message = AsyncMock()
        with tempfile.TemporaryDirectory() as folder:
            self.state.root = Path(folder)
            directory = self.state.root / "images/task"
            directory.mkdir(parents=True)
            for extension in ("png", "webp"):
                image = directory / f"1.{extension}"
                image.write_bytes(b"fixture")
                with patch.object(self.module, "matching_groups", return_value=[group]):
                    await self.processor.broadcast(self.task, [group])
                self.module.Image.fromFileSystem.assert_called_with(str(image))

    @unittest.skipUnless(fitz, "Install PyMuPDF for real extraction")
    async def test_real_nine_page_pdf(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pdf = root / "board.pdf"
            with fitz.open() as document:
                for p in range(1, 10):
                    document.new_page().insert_text((40, 40), f"unique-page-{p}")
                document.save(pdf)
            self.state.file_path = lambda path: root / path
            self.task["path"] = "board.pdf"

            labels = []

            async def model(**kwargs):
                raw = kwargs["prompt"].split("\n", 1)[1]
                if isinstance(json.loads(raw), list):
                    labels.append("merge")
                    return Mock(completion_text='{"summary":"merged"}')
                indices = batch_pages(kwargs)
                for page, image in zip(
                    json.loads(raw)["current_pages"], kwargs["image_urls"]
                ):
                    self.assertIn(f"unique-page-{page['page']}", page["text"])
                    self.assertEqual(Path(image).stem, str(page["page"]))
                    self.assertTrue(Path(image).is_file())
                return response(indices, f"through-{indices[-1]}")

            self.context.llm_generate.side_effect = model
            result = await self.processor.analyze(self.task, self.options, [])
            self.assertEqual(len(result["homework_pages"]), 9)
            self.assertEqual(result["summary"], "merged")
            self.assertEqual(labels, ["merge"])
            self.assertEqual(self.context.llm_generate.await_count, 4)


if __name__ == "__main__":
    unittest.main()
