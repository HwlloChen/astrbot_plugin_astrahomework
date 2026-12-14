"""HTTP regressions using aiohttp's real listener/client and raw TCP sockets.

Protocol tests stub PDF validation only: no AstrBot or PyMuPDF is required.
They exercise production handlers, persistence, framing and file responses, not
PDF parsing or browser execution of GLightbox. Run with unittest discovery.
"""

import asyncio
import importlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
try:
    from aiohttp.test_utils import TestClient, TestServer
except ImportError:
    HTTP_AVAILABLE = False
else:
    HTTP_AVAILABLE = True

BASE = "/api/plugin/astrahomework"
TOKEN = "test-secret"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CLASSES = [
    {"class_name": "Class A", "token": TOKEN},
    {"class_name": "Class B", "token": "other-secret"},
]
GROUP = {"umo": "group", "class_name": "Class A", "enabled": True}
try:
    import fitz
except ImportError:
    fitz = None


def multipart(payload=b"%PDF-test", filename="board.pdf", extra=False):
    boundary = "homework-test-boundary"
    body = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="{filename}"\r\nContent-Type: application/pdf\r\n\r\n'
        ).encode()
        + payload
        + b"\r\n"
    )
    if extra:
        body += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="extra"'
            "\r\n\r\nunexpected\r\n"
        ).encode()
    body += f"--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


@unittest.skipUnless(HTTP_AVAILABLE, "Install aiohttp")
class HttpTests(unittest.IsolatedAsyncioTestCase):
    async def test_route_prefix_matches_deployed_android_client(self):
        # The plugin ID is astrbot_plugin_astrahomework, but mounted Android clients
        # hardcode /api/plugin/astrahomework; the route must satisfy those clients.
        self.assertEqual(self.service.BASE, "/api/plugin/astrahomework")
        async with self.client.get(f"{BASE}/health", headers=AUTH) as response:
            self.assertEqual(response.status, 200)
        # The plugin-ID-derived prefix is not an alias and must stay unmounted.
        async with self.client.get(
            "/api/plugin/astrbot_plugin_astrahomework/health", headers=AUTH
        ) as response:
            self.assertEqual(response.status, 404)

    async def test_task_status_publishes_progress_but_not_diagnostics(self):
        task = self.state.tasks["task"]
        task.update(
            error="model output parsing, batch 2/3, pages 5-8: ValueError: invalid JSON",
            delivery_errors=["group"],
            delivery_error_details=[
                {"umo": "group", "error": "delivery text: RuntimeError: rejected"}
            ],
            processing_stage="LLM generation",
            processing_batch="2/3, pages 5-8",
            processed_pages=4,
            total_pages=9,
        )
        response = await self.client.get(f"{BASE}/tasks/task", headers=AUTH)
        self.assertEqual(response.status, 200)
        payload = await response.json()
        self.assertEqual(payload["error"], task["error"])
        self.assertEqual(payload["delivery_errors"], ["group"])
        self.assertEqual(
            payload["delivery_error_details"], task["delivery_error_details"]
        )
        # Clients need progress to render a determinate bar on large PDFs.
        self.assertEqual(
            payload["progress"],
            {
                "stage": "LLM generation",
                "batch": "2/3, pages 5-8",
                "processed_pages": 4,
                "total_pages": 9,
            },
        )
        # Raw diagnostics and storage paths are never published.
        self.assertNotIn("processing_stage", payload)
        self.assertNotIn("processing_batch", payload)
        self.assertNotIn("path", payload)
        self.assertNotIn("class_name", payload)
        task["processing_stage"] = "internal diagnostic context"
        response = await self.client.get(f"{BASE}/tasks/task", headers=AUTH)
        self.assertIsNone((await response.json())["progress"]["stage"])
        response = await self.client.get(
            f"{BASE}/tasks/task", headers={"Authorization": "Bearer other-secret"}
        )
        self.assertEqual(response.status, 404)

    async def asyncSetUp(self):
        self.api_module = importlib.import_module("astrbot_plugin_astrahomework.api")
        self.service = importlib.import_module(
            "astrbot_plugin_astrahomework.http_service"
        )
        state_module = importlib.import_module("astrbot_plugin_astrahomework.state")
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.state = state_module.HomeworkState(Path(self.folder.name))
        self.pdf_bytes = b"%PDF-1.7\n" + bytes(range(256)) * 4
        pdf = self.state.root / "files/board.pdf"
        pdf.parent.mkdir()
        pdf.write_bytes(self.pdf_bytes)
        image = self.state.root / "images/task/1.png"
        image.parent.mkdir(parents=True)
        image.write_bytes(b"\x89PNG\r\n\x1a\nimage-fixture")
        self.state.tasks["task"] = {
            "id": "task",
            "name": "board.pdf",
            "path": "files/board.pdf",
            "class_name": "Class A",
            "status": "completed",
            "result": {
                "summary": "PRIVATE SUMMARY",
                "homework_pages": [{"page": 1, "content": "homework"}],
            },
            "shares": {
                "full-key": {"images": True, "summary": True, "pdf": True},
                "image-key": {"images": True, "summary": False, "pdf": False},
                "pdf-key": {"images": False, "summary": False, "pdf": True},
                "closed-key": {"images": "true", "summary": 1, "pdf": "true"},
            },
        }

        async def process(key):
            self.state.tasks[key]["status"] = "completed"

        self.api = self.api_module.HomeworkApi(
            self.state,
            process,
            {
                "api_token": "legacy-secret",
                "classes": [dict(c) for c in CLASSES],
                "groups": [dict(GROUP)],
            },
        )
        self.server = TestServer(self.service.create_app(self.api))
        # Mirror the listener's parser settings rather than aiohttp defaults.
        await self.server.start_server(
            keepalive_timeout=30,
            max_line_size=8190,
            max_field_size=8190,
            max_headers=64,
            auto_decompress=False,
            # TestServer already enables handler_cancellation.
        )
        self.client = TestClient(self.server)
        await self.client.start_server()
        self.writers = []
        self.validation = patch.object(self.api_module, "validate_pdf")
        self.validate = self.validation.start()
        self.addCleanup(self.validation.stop)

    async def asyncTearDown(self):
        for writer in self.writers:
            writer.close()
            await writer.wait_closed()
        await self.client.close()
        await self.api.stop()

    async def connect(self):
        reader, writer = await asyncio.open_connection(
            self.server.host, self.server.port
        )
        self.writers.append(writer)
        return reader, writer

    async def response(self, reader, head=False):
        header = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 3)
        lines = header.decode("latin1").split("\r\n")
        code = int(lines[0].split()[1])
        headers = dict(line.split(": ", 1) for line in lines[1:] if ": " in line)
        length = int(headers.get("Content-Length", "0"))
        body = b""
        if not head and code not in (100, 204, 304):
            body = await asyncio.wait_for(reader.readexactly(length), 3)
        return code, headers, body

    def request(self, method, path, headers=None):
        fields = {"Host": "localhost", **(headers or {})}
        return (
            f"{method} {path} HTTP/1.1\r\n"
            + "".join(f"{key}: {value}\r\n" for key, value in fields.items())
            + "\r\n"
        ).encode()

    async def test_count_once_then_delete_every_resource(self):
        from types import SimpleNamespace

        from astrbot_plugin_astrahomework.admin import apply_change

        self.state.save()
        url = "/share/full-key"
        html = await (await self.client.get(url)).text()
        ticket = html.split('data-open="')[1].split('"')[0]
        headers = {"X-Page-Open": ticket}
        self.assertEqual(self.state.statistics(7, [])["tasks"], {})
        for expected in (204, 404):
            self.assertEqual(
                (await self.client.post(url + "/opened", headers=headers)).status,
                expected,
            )
        stats = self.state.statistics(7, ["Class A", "Class B"])
        self.assertEqual(stats["classes"]["Class A"], [0] * 6 + [1])
        self.assertEqual(sum(stats["classes"]["Class B"]), 0)
        plugin = SimpleNamespace(state=self.state, api=self.api)
        await apply_change(plugin, {"action": "delete", "id": "task"})
        self.assertFalse((self.state.root / "files/board.pdf").exists())
        self.assertFalse((self.state.root / "images/task").exists())
        self.assertEqual((await self.client.get(url)).status, 404)
        restored = type(self.state)(self.state.root)
        self.assertNotIn("task", restored.tasks)
        self.assertEqual(restored.statistics(7, [])["tasks"], {})

    async def test_delete_running_job_drains_worker(self):
        from types import SimpleNamespace

        from astrbot_plugin_astrahomework.admin import apply_change

        entered = asyncio.Event()

        async def worker(key):
            entered.set()
            await asyncio.Event().wait()

        self.api.process = worker
        self.api.enqueue("task")
        await entered.wait()
        await apply_change(
            SimpleNamespace(state=self.state, api=self.api),
            {"action": "delete", "id": "task"},
        )
        self.assertFalse(self.api.running)
        self.assertFalse(self.api.jobs)
        self.assertNotIn("task", self.state.tasks)

    async def test_auth_and_read_only_management(self):
        for endpoint in ("health", "config", "tasks/task", "upload"):
            method = "POST" if endpoint == "upload" else "GET"
            for authorization in (None, "Bearer wrong", "bearer " + TOKEN, TOKEN):
                headers = (
                    {} if authorization is None else {"Authorization": authorization}
                )
                async with self.client.request(
                    method, f"{BASE}/{endpoint}", headers=headers
                ) as response:
                    self.assertEqual(response.status, 401)
        async with self.client.get(f"{BASE}/config", headers=AUTH) as response:
            self.assertEqual(response.status, 200)
            result = await response.json()
            self.assertEqual(result["class_name"], "Class A")
            self.assertEqual(result["groups"][0]["umo"], "group")
            self.assertNotIn("token", str(result))
        async with self.client.get(f"{BASE}/tasks/task", headers=AUTH) as response:
            result = await response.json()
            self.assertNotIn("path", result)
            self.assertNotIn("shares", result)
        async with self.client.get(f"{BASE}/tasks/missing", headers=AUTH) as response:
            self.assertEqual(response.status, 404)
        async with self.client.put(f"{BASE}/config", headers=AUTH, json={}) as response:
            self.assertEqual(response.status, 405)
        self.api.config["classes"][0]["token"] = ""
        async with self.client.get(f"{BASE}/health", headers=AUTH) as response:
            self.assertEqual(response.status, 401)

    async def test_keepalive_and_head_do_not_corrupt_next_response(self):
        reader, writer = await self.connect()
        for method, path, headers in (
            ("GET", f"{BASE}/health", AUTH),
            ("HEAD", "/share/full-key/pdf", {}),
            ("GET", "/share/full-key/pdf", {}),
        ):
            writer.write(self.request(method, path, headers))
            await writer.drain()
            code, fields, body = await self.response(reader, head=method == "HEAD")
            self.assertEqual(code, 200)
            if method == "HEAD":
                self.assertEqual(int(fields["Content-Length"]), len(self.pdf_bytes))
                self.assertEqual(body, b"")
            elif path.endswith("/pdf"):
                self.assertEqual(body, self.pdf_bytes)

    async def test_chunked_multipart_upload(self):
        reader, writer = await self.connect()
        body, content_type = multipart()
        writer.write(
            self.request(
                "POST",
                f"{BASE}/upload",
                {
                    **AUTH,
                    "Content-Type": content_type,
                    "Transfer-Encoding": "chunked",
                },
            )
        )
        # Split across multipart boundaries as well as payload bytes.
        for offset in range(0, len(body), 7):
            chunk = body[offset : offset + 7]
            writer.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
            await writer.drain()
        writer.write(b"0\r\n\r\n")
        await writer.drain()
        code, _, data = await self.response(reader)
        self.assertEqual(code, 202, data)
        self.validate.assert_called_once()
        self.assertEqual(len(self.state.tasks), 2)
        writer.write(self.request("GET", f"{BASE}/health", AUTH))
        await writer.drain()
        self.assertEqual((await self.response(reader))[0], 200)

    async def test_expect_unauthorized_before_continue(self):
        reader, writer = await self.connect()
        _, content_type = multipart()
        writer.write(
            self.request(
                "POST",
                f"{BASE}/upload",
                {
                    "Content-Type": content_type,
                    "Content-Length": "500",
                    "Expect": "100-continue",
                    "Authorization": "Bearer wrong",
                },
            )
        )
        await writer.drain()
        code, _, _ = await self.response(reader)
        self.assertEqual(code, 401)  # first response MUST NOT be 100
        self.validate.assert_not_called()

    async def test_expect_authorized_and_unknown_expectation(self):
        reader, writer = await self.connect()
        body, content_type = multipart()
        writer.write(
            self.request(
                "POST",
                f"{BASE}/upload",
                {
                    **AUTH,
                    "Content-Type": content_type,
                    "Content-Length": str(len(body)),
                    "Expect": "100-continue",
                },
            )
        )
        await writer.drain()
        self.assertEqual((await self.response(reader))[0], 100)
        writer.write(body)
        await writer.drain()
        self.assertEqual((await self.response(reader))[0], 202)
        reader, writer = await self.connect()
        writer.write(
            self.request(
                "POST",
                f"{BASE}/upload",
                {
                    **AUTH,
                    "Content-Length": "0",
                    "Expect": "not-supported",
                },
            )
        )
        await writer.drain()
        self.assertEqual((await self.response(reader))[0], 417)

    async def test_file_range_conditionals_and_unsatisfiable_range(self):
        path = "/share/full-key/pdf"
        async with self.client.get(path) as response:
            self.assertEqual(await response.read(), self.pdf_bytes)
            etag = response.headers["ETag"]
            modified = response.headers["Last-Modified"]
            self.assertEqual(response.headers["Accept-Ranges"], "bytes")
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        for value, expected in (
            ("bytes=2-7", self.pdf_bytes[2:8]),
            ("bytes=-5", self.pdf_bytes[-5:]),
            ("bytes=1000-", self.pdf_bytes[1000:]),
        ):
            async with self.client.get(path, headers={"Range": value}) as response:
                self.assertEqual(response.status, 206)
                self.assertEqual(await response.read(), expected)
                self.assertIn(
                    f"/{len(self.pdf_bytes)}", response.headers["Content-Range"]
                )
        for headers in ({"If-None-Match": etag}, {"If-Modified-Since": modified}):
            async with self.client.get(path, headers=headers) as response:
                self.assertEqual(response.status, 304)
                self.assertEqual(await response.read(), b"")
        async with self.client.get(
            path, headers={"Range": "bytes=999999-"}
        ) as response:
            self.assertEqual(response.status, 416)
            self.assertEqual(
                response.headers["Content-Range"], f"bytes */{len(self.pdf_bytes)}"
            )
        async with self.client.get(
            path, headers={"Range": "bytes=0-2", "If-Range": modified}
        ) as response:
            self.assertEqual(response.status, 206)
        async with self.client.get(
            path,
            headers={"Range": "bytes=0-2", "If-Range": "Wed, 01 Jan 1997 00:00:00 GMT"},
        ) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(await response.read(), self.pdf_bytes)
        async with self.client.head("/share/full-key/image/1") as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(await response.read(), b"")

    async def test_capability_permissions_and_page_validation(self):
        for path in (
            "/share/task",
            "/share/task/pdf",
            "/share/image-key/pdf",
            "/share/pdf-key/image/1",
            "/share/closed-key/pdf",
            "/share/closed-key/image/1",
            "/share/missing",
        ):
            async with self.client.get(path, headers=AUTH) as response:
                self.assertEqual(response.status, 404, path)
        for page in ("0", "-1", "2", "1000", "abc", "%C2%B2", "%D9%A1"):
            async with self.client.get(f"/share/full-key/image/{page}") as response:
                self.assertEqual(response.status, 404, page)
        async with self.client.get("/share/image-key") as response:
            text = await response.text()
            self.assertNotIn("PRIVATE SUMMARY", text)
            self.assertNotIn('href="/share/image-key/pdf"', text)
        async with self.client.get("/share/closed-key") as response:
            self.assertIn("暂无可分享内容", await response.text())
        self.state.tasks["task"]["status"] = "queued"
        async with self.client.get("/share/full-key/pdf") as response:
            self.assertEqual(response.status, 404)

    async def test_whiteboard_child_page_requires_image_capability(self):
        # Page 2 contains no homework but is part of the original PDF.
        (self.state.root / "images/task/2.webp").write_bytes(b"RIFF-test-WEBP")
        for key in ("pdf-key", "closed-key", "missing", "task"):
            async with self.client.get(f"/share/{key}/whiteboard") as response:
                self.assertEqual(response.status, 404, key)
        for key in ("image-key", "full-key"):
            async with self.client.get(f"/share/{key}/whiteboard") as response:
                self.assertEqual(response.status, 200)
                html = await response.text()
                self.assertIn('id="board-stage"', html)
                self.assertIn(f"/share/{key}/image/1", html)
                self.assertIn(f"/share/{key}/image/2", html)
                self.assertIn('value="2"', html)
                self.assertNotIn('id="board-rotate"', html)
                self.assertNotIn('id="board-fit"', html)
                self.assertNotIn("PRIVATE SUMMARY", html)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertIn(
                    "script-src 'self'", response.headers["Content-Security-Policy"]
                )
            async with self.client.head(f"/share/{key}/whiteboard") as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(await response.read(), b"")
        async with self.client.get("/share/image-key/image/2") as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers["Content-Type"], "image/webp")
        async with self.client.get("/share/pdf-key/image/2") as response:
            self.assertEqual(response.status, 404)
        async with self.client.get("/share/image-key") as response:
            self.assertNotIn("/image/2", await response.text())
        self.state.tasks["task"]["status"] = "queued"
        async with self.client.get("/share/full-key/whiteboard") as response:
            self.assertEqual(response.status, 404)

    async def test_traversal_missing_files_and_asset_allowlist(self):
        for path in (
            "/share/assets/api.py",
            "/share/assets/share.html",
            "/share/assets/%2e%2e%2fapi.py",
            "/share/assets/.git",
            "/share/assets/GLIGHTBOX-LICENSE.md",
            "/share/assets/KATEX-LICENSE",
        ):
            async with self.client.get(path) as response:
                self.assertEqual(response.status, 404, path)
        # Our assets are independent; do not assert vendor files exist during install.
        for name, content_type in (
            ("share.js", "text/javascript"),
            ("share.css", "text/css"),
        ):
            async with self.client.get(f"/share/assets/{name}") as response:
                self.assertEqual(response.status, 200)
                self.assertIn(content_type, response.headers["Content-Type"])
                self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        for relative in ("../escape.pdf", "/tmp/escape.pdf", "files/missing.pdf"):
            self.state.tasks["task"]["path"] = relative
            async with self.client.get("/share/full-key/pdf") as response:
                self.assertEqual(response.status, 404, relative)
        self.state.tasks["task"]["id"] = "../../escape"
        async with self.client.get("/share/full-key/image/1") as response:
            self.assertEqual(response.status, 404)

    async def test_upload_rejections_cleanup_and_validation_error(self):
        for filename, extra in (("board.txt", False), ("board.pdf", True)):
            body, content_type = multipart(filename=filename, extra=extra)
            async with self.client.post(
                f"{BASE}/upload",
                headers={**AUTH, "Content-Type": content_type},
                data=body,
            ) as response:
                self.assertEqual(response.status, 400)
        async with self.client.post(
            f"{BASE}/upload", headers=AUTH, data=b"not multipart"
        ) as response:
            self.assertEqual(response.status, 400)
        async with self.client.post(
            f"{BASE}/upload",
            headers={**AUTH, "Content-Encoding": "gzip"},
            data=b"compressed",
        ) as response:
            self.assertEqual(response.status, 415)
        self.validate.side_effect = ValueError("invalid PDF fixture")
        body, content_type = multipart()
        async with self.client.post(
            f"{BASE}/upload", headers={**AUTH, "Content-Type": content_type}, data=body
        ) as response:
            self.assertEqual(response.status, 400)
        self.assertEqual(
            list((self.state.root / "files").rglob("*.pdf")),
            [self.state.root / "files/board.pdf"],
        )
        self.assertEqual(list(self.state.tasks), ["task"])

    async def test_declared_limit_before_continue(self):
        reader, writer = await self.connect()
        writer.write(
            self.request(
                "POST",
                f"{BASE}/upload",
                {
                    **AUTH,
                    "Content-Length": str(self.service.MAX_PDF_BYTES + 1024 * 1024 + 1),
                    "Expect": "100-continue",
                },
            )
        )
        await writer.drain()
        self.assertEqual((await self.response(reader))[0], 413)
        self.validate.assert_not_called()

    async def test_chunked_file_limit_and_cleanup(self):
        body, content_type = multipart(payload=b"x" * 1024)

        async def chunks():
            for offset in range(0, len(body), 31):
                yield body[offset : offset + 31]

        with patch.object(self.api_module, "MAX_PDF_BYTES", 128):
            async with self.client.post(
                f"{BASE}/upload",
                headers={**AUTH, "Content-Type": content_type},
                data=chunks(),
            ) as response:
                self.assertEqual(response.status, 413)
        self.validate.assert_not_called()
        self.assertEqual(
            list((self.state.root / "files").rglob("*.pdf")),
            [self.state.root / "files/board.pdf"],
        )

    async def test_upload_wall_timeout(self):
        reader, writer = await self.connect()
        _, content_type = multipart()
        with patch.object(self.service, "UPLOAD_TIMEOUT", 0.05):
            writer.write(
                self.request(
                    "POST",
                    f"{BASE}/upload",
                    {
                        **AUTH,
                        "Content-Type": content_type,
                        "Transfer-Encoding": "chunked",
                    },
                )
            )
            await writer.drain()
            self.assertEqual((await self.response(reader))[0], 408)
        self.validate.assert_not_called()

    async def test_oversized_header_rejected(self):
        reader, writer = await self.connect()
        writer.write(
            self.request("GET", f"{BASE}/health", {**AUTH, "X-Large": "x" * 9000})
        )
        await writer.drain()
        self.assertEqual((await self.response(reader))[0], 400)

    async def test_excessive_header_count_rejected(self):
        reader, writer = await self.connect()
        headers = {**AUTH, **{f"X-Field-{index}": "value" for index in range(70)}}
        writer.write(self.request("GET", f"{BASE}/health", headers))
        await writer.drain()
        self.assertEqual((await self.response(reader))[0], 400)

    async def test_malformed_multipart_is_client_error(self):
        body = b"--boundary\r\nnot-a-valid-header\r\n\r\ncontent\r\n--boundary--\r\n"
        async with self.client.post(
            f"{BASE}/upload",
            headers={
                **AUTH,
                "Content-Type": "multipart/form-data; boundary=boundary",
            },
            data=body,
        ) as response:
            self.assertEqual(response.status, 400)
        self.validate.assert_not_called()

    async def test_cross_class_health_config_tasks_and_legacy_denial(self):
        other = {"Authorization": "Bearer other-secret"}
        self.api.config["groups"].append(
            {"umo": "other-group", "class_name": "Class B", "enabled": True}
        )
        self.api.config["groups"][0]["token"] = "must-not-leak"
        self.state.tasks["other"] = {
            "id": "other",
            "class_name": "Class B",
            "status": "queued",
        }
        self.state.tasks["legacy"] = {
            "id": "legacy",
            "status": "completed",
            "result": {},
            "shares": {"legacy-key": {"pdf": True}},
        }
        for auth, name, own, forbidden in (
            (AUTH, "Class A", "task", "other"),
            (other, "Class B", "other", "task"),
        ):
            async with self.client.get(f"{BASE}/health", headers=auth) as response:
                self.assertEqual(
                    await response.json(), {"status": "ok", "class_name": name}
                )
            async with self.client.get(f"{BASE}/config", headers=auth) as response:
                result = await response.json()
                self.assertEqual([g["class_name"] for g in result["groups"]], [name])
                self.assertNotIn("must-not-leak", str(result))
                self.assertNotIn("secret", str(result))
            async with self.client.get(f"{BASE}/tasks/{own}", headers=auth) as response:
                self.assertEqual(response.status, 200)
            for key in (forbidden, "legacy"):
                async with self.client.get(
                    f"{BASE}/tasks/{key}", headers=auth
                ) as response:
                    self.assertEqual(response.status, 404)
        async with self.client.get("/share/legacy-key") as response:
            self.assertEqual(response.status, 404)
        async with self.client.get(
            f"{BASE}/health", headers={"Authorization": "Bearer legacy-secret"}
        ) as response:
            self.assertEqual(response.status, 401)

    async def test_upload_persists_authenticated_class(self):
        body, content_type = multipart()
        async with self.client.post(
            f"{BASE}/upload",
            headers={
                "Authorization": "Bearer other-secret",
                "Content-Type": content_type,
            },
            data=body,
        ) as response:
            self.assertEqual(response.status, 202)
            key = (await response.json())["id"]
        self.assertEqual(self.state.tasks[key]["class_name"], "Class B")
        async with self.client.get(f"{BASE}/tasks/{key}", headers=AUTH) as response:
            self.assertEqual(response.status, 404)
        restored = importlib.import_module(
            "astrbot_plugin_astrahomework.state"
        ).HomeworkState(self.state.root)
        self.assertEqual(restored.tasks[key]["class_name"], "Class B")

    async def test_ambiguous_registry_denies_all_routes_and_shares(self):
        invalid = [
            [{"class_name": "Class A", "token": ""}],
            [
                {"class_name": "Class A", "token": TOKEN},
                {"class_name": " Class A ", "token": "other"},
            ],
            [
                {"class_name": "Class A", "token": TOKEN},
                {"class_name": "Class B", "token": f" {TOKEN} "},
            ],
        ]
        for entries in invalid:
            self.api.config["classes"] = entries
            for endpoint in ("health", "config", "tasks/task", "upload"):
                async with self.client.request(
                    "POST" if endpoint == "upload" else "GET",
                    f"{BASE}/{endpoint}",
                    headers=AUTH,
                ) as response:
                    self.assertEqual(response.status, 401)
            async with self.client.get("/share/full-key") as response:
                self.assertEqual(response.status, 404)
        self.validate.assert_not_called()

    @unittest.skipUnless(fitz, "Install PyMuPDF for real large PDF uploads")
    async def test_real_large_valid_pdf_uploads_no_validation_stub(self):
        import io
        import os

        # Incompressible embedded data produces a valid one-page PDF, without
        # huge page dimensions or needing rasterization/model calls.
        self.validation.stop()
        real_validate = importlib.import_module(
            "astrbot_plugin_astrahomework.pdf_validation"
        ).validate_pdf
        self.assertEqual(self.api_module.MAX_PDF_BYTES, 30 * 1024 * 1024)
        for size in (6 * 1024 * 1024, 12 * 1024 * 1024):
            with self.subTest(size=size):
                document = fitz.open()
                document.new_page()
                document.embfile_add("payload.bin", os.urandom(size))
                payload = document.tobytes()
                document.close()
                self.assertGreaterEqual(len(payload), size)
                self.assertLess(len(payload), 30 * 1024 * 1024)
                body, content_type = multipart(payload)
                async with self.client.post(
                    f"{BASE}/upload",
                    headers={**AUTH, "Content-Type": content_type},
                    data=io.BytesIO(body),
                ) as response:
                    self.assertEqual(response.status, 202, await response.text())
                    key = (await response.json())["id"]
                path = self.state.file_path(self.state.tasks[key]["path"])
                self.assertEqual(path.stat().st_size, len(payload))
                real_validate(path)
        # Same real PDF format just over 30 MiB exercises the unmodified stream limit.
        document = fitz.open()
        document.new_page()
        document.embfile_add("payload.bin", os.urandom(30 * 1024 * 1024))
        payload = document.tobytes()
        document.close()
        body, content_type = multipart(payload)
        before = set(self.state.tasks)
        async with self.client.post(
            f"{BASE}/upload",
            headers={**AUTH, "Content-Type": content_type},
            data=io.BytesIO(body),
        ) as response:
            self.assertEqual(response.status, 413)
        self.assertEqual(set(self.state.tasks), before)
        self.assertEqual(len(list((self.state.root / "files").rglob("*.pdf"))), 3)


if __name__ == "__main__":
    unittest.main()
