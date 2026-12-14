"""Authenticated upload/configuration handlers and capability-based share routes."""

import asyncio
import logging
import secrets
from collections import OrderedDict
from datetime import datetime
from time import monotonic

from aiohttp import web
from aiohttp.http_exceptions import BadHttpMessage

from .classes import authenticated_class, class_credentials, matching_groups
from .http_service import HttpService
from .pdf_validation import MAX_PAGES, MAX_PDF_BYTES, validate_pdf
from .state import DEFAULT_OPTIONS
from .webui import SHARE_HEADERS, render_share

# Stages a client may display. Anything else (raw diagnostics) is withheld.
REPORTABLE_STAGES = frozenset(
    {
        "configuration validation",
        "PDF path resolution",
        "PDF extraction",
        "provider resolution",
        "LLM generation",
        "output parsing",
        "page analysis",
        "summary consolidation",
    }
)


class HomeworkApi:
    def __init__(self, state, process, config):
        self.state = state
        self.process = process
        self.config = config
        self.jobs = {}
        self.pending_opens = OrderedDict()
        self.running = set()
        self.deleting = set()
        self.stopping = False
        self.logger = logging.getLogger(__name__)
        self.http = HttpService(self)
        self._processing_lock = asyncio.Lock()

    async def run_job(self, key):
        """Serialize PDF work to bound memory and avoid concurrent PyMuPDF workers."""
        try:
            async with self._processing_lock:
                self.running.add(key)
                try:
                    await self.process(key)
                finally:
                    self.running.discard(key)
        except asyncio.CancelledError:
            task = self.state.tasks[key]
            if task.get("status") == "queued":
                task.update(status="failed", error="Processing interrupted")
                self.state.save(key)
                self.logger.info(
                    f"Task {key} processing finished status=failed (queue interrupted)"
                )
            raise

    def authorized(self, request):
        return (
            authenticated_class(self.config, request.headers.get("Authorization", ""))
            is not None
        )

    def require_auth(self, request):
        class_name = authenticated_class(
            self.config, request.headers.get("Authorization", "")
        )
        if class_name is None:
            raise web.HTTPUnauthorized()
        return class_name

    async def start(self):
        self.stopping = False
        await self.http.start()

    async def stop(self):
        """Drain HTTP handlers before cancelling a stable snapshot of queued work."""
        self.stopping = True
        await self.http.stop()
        jobs = tuple(self.jobs.values())
        for job in jobs:
            job.cancel()
        if jobs:
            await asyncio.gather(*jobs, return_exceptions=True)
        for key, task in self.state.tasks.items():
            if task.get("status") == "queued":
                task.update(status="failed", error="Processing interrupted")
                self.state.save(key)
                self.logger.info(
                    f"Task {key} processing finished status=failed (queue interrupted)"
                )

    async def health(self, request):
        class_name = self.require_auth(request)
        return web.json_response({"status": "ok", "class_name": class_name})

    async def configuration(self, request):
        """Return group settings without exposing API token or writable global flags."""
        class_name = self.require_auth(request)
        allowed = {
            "umo",
            "group_id",
            "group_name",
            "class_name",
            "enabled",
            *DEFAULT_OPTIONS,
        }
        groups = [
            {k: v for k, v in group.items() if k in allowed}
            for group in matching_groups(self.config, class_name, enabled_only=False)
        ]
        return web.json_response({"class_name": class_name, "groups": groups})

    async def upload(self, request):
        class_name = self.require_auth(request)
        if request.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise web.HTTPUnsupportedMediaType(
                text="Compressed uploads are unsupported"
            )
        if request.content_type != "multipart/form-data":
            raise web.HTTPBadRequest(text="Multipart PDF required")
        try:
            reader = await request.multipart()
            part = await reader.next()
        except (ValueError, AssertionError, BadHttpMessage) as exc:
            raise web.HTTPBadRequest(text="Invalid multipart upload") from exc
        if (
            part is None
            or part.name != "file"
            or not (part.filename or "").lower().endswith(".pdf")
        ):
            raise web.HTTPBadRequest(text="PDF file required")
        today = datetime.now()
        folder = self.state.root / "files" / today.strftime("%y") / today.strftime("%m")
        folder.mkdir(parents=True, exist_ok=True)
        sequence = 1
        while True:
            path = folder / f"{today.month:02d}月{today.day:02d}日-{sequence:02d}.pdf"
            try:
                output = path.open("xb")
                break
            except FileExistsError:
                sequence += 1
        size = 0
        source_modified = None
        try:
            with output:
                while chunk := await part.read_chunk(64 * 1024):
                    size += len(chunk)
                    if size > MAX_PDF_BYTES:
                        raise web.HTTPRequestEntityTooLarge(
                            max_size=MAX_PDF_BYTES, actual_size=size
                        )
                    output.write(chunk)
            metadata = await reader.next()
            if metadata is not None and metadata.name == "modified":
                milliseconds = int((await metadata.read(decode=True)).decode("ascii"))
                if milliseconds > 0:
                    source_modified = datetime.fromtimestamp(milliseconds / 1000)
                metadata = await reader.next()
            if metadata is not None:
                raise web.HTTPBadRequest(text="Only one PDF file is allowed")
            validation = asyncio.create_task(asyncio.to_thread(validate_pdf, path))
            try:
                # A cancelled handler must not unlink a file still read by a worker.
                await asyncio.shield(validation)
            except asyncio.CancelledError:
                await asyncio.gather(validation, return_exceptions=True)
                raise
            except (ValueError, RuntimeError) as exc:
                raise web.HTTPBadRequest(text=str(exc)) from exc
        except (ValueError, AssertionError, BadHttpMessage) as exc:
            path.unlink(missing_ok=True)
            raise web.HTTPBadRequest(text="Invalid multipart upload") from exc
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        key = secrets.token_urlsafe(24)
        task = {
            "id": key,
            "recipient_umos": [
                g["umo"] for g in matching_groups(self.config, class_name)
            ],
            "uploaded_at": today.isoformat(timespec="seconds"),
            "size": size,
            "name": path.name,
            "modified": (
                source_modified or datetime.fromtimestamp(path.stat().st_mtime)
            ).isoformat(timespec="seconds"),
            "class_name": class_name,
            "path": str(path.relative_to(self.state.root)),
            "status": "queued",
            "result": None,
            "error": None,
            "delivery_errors": [],
            "delivery_error_details": [],
        }
        try:
            self.state.tasks[key] = task
            self.state.save(key)
        except Exception:
            self.state.tasks.pop(key, None)
            path.unlink(missing_ok=True)
            raise
        self.logger.info(f"Task {key} upload accepted ({size} bytes)")
        self.enqueue(key)
        return web.json_response({"id": key, "status": "queued"}, status=202)

    def enqueue(self, key):
        """Schedule a persisted upload or a manual retry."""
        job = asyncio.create_task(self.run_job(key))
        self.jobs[key] = job

        def finished(done):
            if self.jobs.get(key) is done:
                del self.jobs[key]

        job.add_done_callback(finished)

    async def task_status(self, request):
        """Return status plus coarse progress for the owning class only.

        Internal paths, share capabilities and diagnostics stay server-side. The
        progress object lets clients show per-page analysis progress for PDFs that
        span several model batches instead of an indeterminate spinner.
        """
        class_name = self.require_auth(request)
        task = self.state.tasks.get(request.match_info["id"])
        if not task or task.get("class_name") != class_name:
            raise web.HTTPNotFound()
        allowed = (
            "id",
            "name",
            "modified",
            "status",
            "result",
            "error",
            "delivery_errors",
            "delivery_error_details",
        )
        payload = {key: value for key, value in task.items() if key in allowed}
        payload["progress"] = {
            # Only user-facing stages are published; diagnostics stay server-side.
            "stage": task.get("processing_stage")
            if task.get("processing_stage") in REPORTABLE_STAGES
            else None,
            "batch": task.get("processing_batch"),
            "processed_pages": task.get("processed_pages"),
            "total_pages": task.get("total_pages"),
        }
        return web.json_response(payload)

    def shared_task(self, request):
        key = request.match_info["key"]
        for task in self.state.tasks.values():
            if (
                isinstance(task.get("class_name"), str)
                and task["class_name"] in class_credentials(self.config)
                and task.get("status") == "completed"
                and isinstance(task.get("result"), dict)
                and isinstance(task.get("shares"), dict)
                and isinstance(task["shares"].get(key), dict)
            ):
                return task, task["shares"][key]
        raise web.HTTPNotFound()

    async def share(self, request):
        task, permissions = self.shared_task(request)
        ticket = ""
        if request.method == "GET":
            ticket = secrets.token_urlsafe(18)
            self.pending_opens[ticket] = (
                request.match_info["key"],
                task["id"],
                monotonic() + 1800,
            )
            if len(self.pending_opens) > 8192:
                self.pending_opens.popitem(last=False)
        return web.Response(
            text=render_share(
                task, permissions, request.match_info["key"], ticket=ticket
            ),
            content_type="text/html",
            headers=SHARE_HEADERS,
        )

    async def opened(self, request):
        """Accept one visible page-load report per issued HTML document."""
        key = request.match_info["key"]
        ticket = request.headers.get("X-Page-Open", "")
        entry = self.pending_opens.get(ticket)
        if not entry or entry[0] != key or entry[2] < monotonic():
            raise web.HTTPNotFound()
        task, _ = self.shared_task(request)
        if task["id"] != entry[1]:
            raise web.HTTPNotFound()
        del self.pending_opens[ticket]
        self.state.record_open(task["id"])
        return web.Response(status=204)

    async def whiteboard(self, request):
        """Render the preview using the same image capability as direct images.

        Args:
            request: Request containing an opaque share key.

        Returns:
            Permission-scoped HTML for the whiteboard child page.

        Raises:
            web.HTTPNotFound: The share or its image capability is unavailable.
        """
        task, permissions = self.shared_task(request)
        if permissions.get("images") is not True:
            raise web.HTTPNotFound()
        # Existing jobs already extracted all pages, including non-homework pages.
        # Enumerate only bounded numeric filenames inside the task's safe directory.
        try:
            folder = self.state.file_path(f"images/{task['id']}")
            descriptions = {
                item["page"]: item["content"]
                for item in task["result"]["homework_pages"]
            }
            pages = [
                {"page": number, "content": descriptions.get(number, "")}
                for number in range(1, MAX_PAGES + 1)
                if any(
                    (folder / f"{number}.{extension}").is_file()
                    for extension in ("webp", "png")
                )
            ]
        except (ValueError, KeyError) as exc:
            raise web.HTTPNotFound() from exc
        return web.Response(
            text=render_share(
                task,
                permissions,
                request.match_info["key"],
                preview=True,
                whiteboard_pages=pages,
            ),
            content_type="text/html",
            headers=SHARE_HEADERS,
        )

    async def pdf(self, request):
        task, permissions = self.shared_task(request)
        if permissions.get("pdf") is not True:
            raise web.HTTPNotFound()
        try:
            path = self.state.file_path(task["path"])
            if not path.is_file():
                raise ValueError("Shared PDF is unavailable")
        except (ValueError, KeyError) as exc:
            raise web.HTTPNotFound() from exc
        return web.FileResponse(
            path,
            headers={
                **SHARE_HEADERS,
                "Content-Type": "application/pdf",
                "Content-Security-Policy": "sandbox; frame-ancestors 'none'",
            },
        )

    async def image(self, request):
        task, permissions = self.shared_task(request)
        page = request.match_info["page"]
        if (
            permissions.get("images") is not True
            or not page.isascii()
            or not page.isdecimal()
            or len(page) > 3
            or not 1 <= int(page) <= MAX_PAGES
        ):
            raise web.HTTPNotFound()
        try:
            path = self.state.file_path(f"images/{task['id']}/{int(page)}.png")
            webp = self.state.file_path(f"images/{task['id']}/{int(page)}.webp")
            if webp.is_file():
                path = webp
            if not path.is_file():
                raise ValueError("Shared image is unavailable")
        except (ValueError, KeyError) as exc:
            raise web.HTTPNotFound() from exc
        return web.FileResponse(
            path,
            headers={
                **SHARE_HEADERS,
                "Content-Type": "image/webp" if path.suffix == ".webp" else "image/png",
            },
        )
