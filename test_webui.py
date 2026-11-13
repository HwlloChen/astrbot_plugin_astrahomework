"""Server-rendered summary and local resource security regressions."""

import importlib
import re
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
renderer = importlib.import_module("astrbot_plugin_astrahomework.webui")
service = importlib.import_module("astrbot_plugin_astrahomework.http_service")


class Elements(HTMLParser):
    """Collect active HTML elements and attributes for security assertions."""

    def __init__(self, html):
        super().__init__()
        self.elements = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))


class SummaryTests(unittest.TestCase):
    def render(self, text, permissions=None):
        return renderer.render_share(
            {
                "name": '<img onerror="evil">',
                "result": {
                    "summary": text,
                    "homework_pages": [{"page": 1, "content": "PRIVATE IMAGE"}],
                },
            },
            {"summary": True} if permissions is None else permissions,
            'key"/&',
        )

    def test_markdown_math_and_no_script_readability(self):
        html = self.render(
            "# Title\n\n**bold** and $x^2$\n\n$$\n\\frac{1}{2}\n$$\n\n- item\n\n```tex\n$x$\n```\n\n| A | B |\n|---|---|\n| 1 | 2 |"
        )
        for expected in (
            "<h1>Title</h1>",
            "<strong>bold</strong>",
            "<li>item</li>",
            '<span class="math inline">x^2</span>',
            'class="math block"',
            "<table>",
            '<code class="language-tex">$x$',
            "<details",
        ):
            self.assertIn(expected, html)
        self.assertIn("\\frac{1}{2}", html)
        self.assertNotIn("<img onerror=", html)
        self.assertIn('id="summary-source"', html)
        self.assertNotIn("PRIVATE IMAGE", html)

    def test_untrusted_html_urls_images_and_math_labels(self):
        attacks = """<script>alert(1)</script><img src=x onerror=bad>

[bad](javascript:alert%281%29) [encoded](jav&#x61;script:evil)
[data](data:text/html,bad) [file](file:///etc/passwd)
[relative](/api/private) [network](//evil.example)
![external](https://evil.example/track.png)

$<img src=x onerror=bad>$

$$x$$ (" onmouseover="bad)

[safe](https://example.org) [mail](mailto:a@example.org)
"""
        html = self.render(attacks)
        for tag, attrs in Elements(html).elements:
            self.assertFalse(any(name.startswith("on") for name in attrs))
            if tag == "script":
                self.assertTrue(attrs.get("src", "").startswith("/share/assets/"))
            if tag in ("a", "img"):
                url = attrs.get("href", attrs.get("src", ""))
                self.assertTrue(
                    url.startswith(("#", "/share/assets/", "https://", "mailto:")), url
                )
        self.assertNotIn("<img", html)
        self.assertNotIn('class="mathlabel"', html)

    def test_permission_gates_source_and_navigation(self):
        for permissions in ({}, {"summary": 1}, {"summary": "true"}, {"images": True}):
            html = self.render("SECRET SUMMARY", permissions)
            self.assertNotIn("SECRET SUMMARY", html)
            self.assertNotIn('href="#summary"', html)
            self.assertNotIn('id="summary-source"', html)
        html = self.render("ok", {"pdf": True})
        self.assertIn('href="#original"', html)
        self.assertNotIn('href="#homework"', html)
        self.assertIn("/share/key%22%2F%26/pdf", html)
        self.assertIn("暂无", self.render("  "))

    def test_csp_remains_local_and_script_strict(self):
        csp = renderer.SHARE_HEADERS["Content-Security-Policy"]
        self.assertIn("script-src 'self';", csp)
        self.assertIn("style-src 'self';", csp)
        self.assertIn("font-src 'self';", csp)
        self.assertNotIn("unsafe-eval", csp)
        self.assertNotIn("https:", csp)

    def test_whiteboard_preserves_original_page_numbers_and_escapes_text(self):
        task = {
            "name": '<img onerror="evil">',
            "modified": "invalid date",
            "result": {
                "summary": "PRIVATE SUMMARY",
                "homework_pages": [
                    {"page": 3, "content": "<script>evil</script>"},
                    {"page": 8, "content": "Second homework"},
                ],
            },
        }
        html = renderer.render_share(
            task, {"images": True, "summary": True}, 'key"/&', preview=True
        )
        self.assertIn('id="board-viewer" hidden', html)
        self.assertIn('id="page-8"', html)
        self.assertIn("/share/key%22%2F%26/image/3", html)
        self.assertNotIn("/image/1", html)
        self.assertNotIn("PRIVATE SUMMARY", html)
        self.assertNotIn("<script>evil", html)
        self.assertIn("&lt;script&gt;evil", html)
        self.assertNotIn("datetime=", html)
        empty = renderer.render_share(
            {"name": "empty.pdf", "result": {"homework_pages": []}},
            {"images": True},
            "key",
            preview=True,
        )
        self.assertIn("暂无白板图片", empty)
        self.assertNotIn('id="board-viewer"', empty)


class AssetTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_asset_allowlist_and_css_fonts(self):
        app = web.Application()
        app.router.add_get(
            "/share/assets/{name:(?:fonts|contours)/[^/]+|[^/]+}", service.asset
        )
        async with TestClient(TestServer(app)) as client:
            css = (service.ASSETS / "katex.min.css").read_text()
            fonts = set(re.findall(r"url\((fonts/[^)]+)\)", css))
            self.assertEqual(len(fonts), 60)
            for name in (
                "katex.min.js",
                "katex.min.css",
                "whiteboard.js",
                "endfield.css",
                "fonts/Saira.ttf",
                "contours/contour-a.svg",
                "contours/contour-b.svg",
                *fonts,
            ):
                async with client.get("/share/assets/" + name) as response:
                    self.assertEqual(response.status, 200, name)
                    self.assertIn(
                        service.ASSET_TYPES[name], response.headers["Content-Type"]
                    )
                    self.assertEqual(
                        response.headers["X-Content-Type-Options"], "nosniff"
                    )
            for name in (
                "KATEX-LICENSE",
                "KATEX-PROVENANCE.md",
                "fonts/no.woff2",
                "fonts/../share.html",
                "../__init__.py",
                "fonts/KaTeX_Main-Regular.woff2/extra",
            ):
                async with client.get("/share/assets/" + name) as response:
                    self.assertEqual(response.status, 404, name)


if __name__ == "__main__":
    unittest.main()
