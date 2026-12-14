"""Serve synthetic homework through production routes for browser regressions."""

import asyncio
import sys
import tempfile
from pathlib import Path

import fitz
from aiohttp import web
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))

from astrbot_plugin_astrahomework.api import HomeworkApi  # noqa: E402
from astrbot_plugin_astrahomework.http_service import create_app  # noqa: E402
from astrbot_plugin_astrahomework.state import HomeworkState  # noqa: E402


async def main():
    """Serve a disposable fixture and print its loopback URL.

    Returns:
        None. The process runs until terminated by the browser test runner.
    """
    with tempfile.TemporaryDirectory(prefix="astra-browser-") as directory:
        state = HomeworkState(Path(directory))
        image_dir = state.root / "images" / "fixture"
        image_dir.mkdir(parents=True)
        document = fitz.open()
        for number in range(1, 4):
            page = document.new_page(width=1100, height=650)
            page.draw_rect(page.rect, color=None, fill=(0.96, 0.96, 0.94))
            page.insert_text(
                (65, 95), f"CLASS HOMEWORK / PAGE {number:02d}", fontsize=30
            )
            page.insert_text(
                (65, 190), "Mathematics / Practice and review", fontsize=24
            )
            page.insert_text(
                (65, 255), "1. Complete the assigned exercises.", fontsize=21
            )
            page.insert_text(
                (65, 305), "2. Write down each step of your solution.", fontsize=21
            )
            page.insert_text(
                (65, 355), "3. Review today's classroom notes.", fontsize=21
            )
            page.draw_line((65, 420), (1035, 420), color=(0.2, 0.2, 0.2))
            page.get_pixmap().save(image_dir / f"{number}.png")
        # Exercise real WebP decoding alongside legacy PNGs through HTTP.
        with Image.open(image_dir / "2.png") as bitmap:
            bitmap.save(image_dir / "2.webp", format="WEBP", quality=95, method=6)
        (image_dir / "2.png").unlink()
        document.save(state.root / "board.pdf")
        document.close()
        state.tasks["fixture"] = {
            "id": "fixture",
            "name": "11月13日-01.pdf",
            "modified": "2026-11-13T18:25:00",
            "class_name": "Browser fixture",
            "status": "completed",
            "path": "board.pdf",
            "result": {
                "homework_pages": [
                    {
                        "page": 1,
                        "content": "数学作业\n1. 完成课后练习第 1—4 题。\n2. 写出完整解题过程。",
                    },
                    {
                        "page": 3,
                        "content": "课堂回顾\n整理课堂笔记，复习今天的知识点。",
                    },
                ],
                "summary": "## 学习内容\n\n今天学习了**二次函数**及其图像。\n\n"
                "- 理解函数的顶点与对称轴。\n- 结合图像讨论函数性质。\n\n"
                "$$y = ax^2 + bx + c$$\n\n"
                "| 学科 | 复习内容 |\n|---|---|\n| 数学 | 二次函数与图像 |\n\n"
                "请结合原始白板核对作业安排。",
            },
            "shares": {
                "full-key": {"images": True, "summary": True, "pdf": True},
                "summary-key": {"summary": True},
                "closed-key": {"images": 1},
            },
        }
        config = {
            "classes": [{"class_name": "Browser fixture", "token": "fixture-secret"}]
        }
        state.save()
        api = HomeworkApi(state, None, config)
        runner = web.AppRunner(create_app(api))
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        print(f"http://127.0.0.1:{runner.addresses[0][1]}", flush=True)
        try:
            await asyncio.Event().wait()
        finally:
            await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
