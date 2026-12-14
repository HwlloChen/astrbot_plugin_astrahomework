"""Dashboard-only operations for the AstrBot plugin view."""

import asyncio

from .classes import class_credentials, matching_groups
from .state import DEFAULT_OPTIONS

PREFIX = "/astrbot_plugin_astrahomework/"


def register_admin(context, plugin):
    """Bind management routes to the authenticated dashboard.

    Args:
        context: AstrBot star context.
        plugin: Active homework plugin.
    """
    from astrbot.api.web import json_response, request

    async def overview():
        """Return a filtered page of tasks without paths or credentials."""
        if plugin.api.stopping is True:
            return json_response({}, status_code=503)
        if not request.username:
            return json_response({}, status_code=403)
        query = request.query
        key = query.get("id")
        tasks = plugin.state.tasks
        if key:
            task = tasks.get(key)
            if not task:
                return json_response({"status": "error", "message": "任务不存在"})
            return json_response(
                {
                    k: task.get(k)
                    for k in (
                        "result",
                        "error",
                        "delivery_error_details",
                        "finished_at",
                        "duration",
                        "size",
                        "summary_fallback",
                    )
                }
            )
        status = query.get("status", "")
        search = query.get("q", "").strip().casefold()
        name = query.get("class_name", "")
        days = query.get("days", 0, type=int)
        stats = None
        if days in (7, 30, 90):
            classes = set(class_credentials(plugin.config))
            classes.update(
                t["class_name"]
                for t in tasks.values()
                if isinstance(t.get("class_name"), str) and t["class_name"]
            )
            stats = plugin.state.statistics(days, sorted(classes))
        rows = []
        counts = {"queued": 0, "processing": 0, "completed": 0, "failed": 0}
        for key, t in reversed(tasks.items()):
            phase = t.get("status")
            if phase in counts:
                counts[phase] += 1
            if status and phase != status or name and t.get("class_name") != name:
                continue
            if search and not any(
                search in str(v).casefold()
                for v in (key, t.get("name"), t.get("class_name"))
            ):
                continue
            rows.append((key, t))
        page = min(
            max(1, query.get("page", 1, type=int)), max(1, (len(rows) + 14) // 15)
        )
        items = []
        for key, t in rows[(page - 1) * 15 : page * 15]:
            item = {
                k: t.get(k)
                for k in (
                    "name",
                    "class_name",
                    "status",
                    "uploaded_at",
                    "modified",
                    "processed_pages",
                    "total_pages",
                    "summary_fallback",
                )
            }
            item.update(
                opens=stats["tasks"].get(key, 0) if stats else None,
                id=key,
                links=len(t.get("shares") or {}),
                errors=len(t.get("delivery_errors") or []),
            )
            items.append(item)
        if stats:
            stats.pop("tasks")
        groups = [
            {
                k: g.get(k, DEFAULT_OPTIONS.get(k))
                for k in (
                    "umo",
                    "group_name",
                    "enabled",
                    "class_name",
                    *DEFAULT_OPTIONS,
                )
            }
            for g in plugin.config.get("groups", [])
            if isinstance(g, dict) and g.get("umo")
        ]
        return json_response(
            {
                "stats": stats,
                "items": items,
                "total": len(rows),
                "counts": counts,
                "page": page,
                "groups": groups,
                "classes": list(class_credentials(plugin.config)),
            }
        )

    async def change():
        """Apply an authenticated operation against current task or group state."""
        if plugin.api.stopping is True:
            return json_response({}, status_code=503)
        if not request.username:
            return json_response({}, status_code=403)
        body = await request.json()
        try:
            if not isinstance(body, dict):
                raise ValueError("无效请求")
            await apply_change(plugin, body)
        except ValueError as exc:
            return json_response({"status": "error", "message": str(exc)})
        return json_response({"ok": True})

    context.register_web_api(
        PREFIX + "overview", overview, ["GET"], "Homework dashboard"
    )
    context.register_web_api(PREFIX + "change", change, ["POST"], "Manage homework")


async def apply_change(plugin, body):
    """Validate and persist dashboard changes before scheduling work.

    Args:
        plugin: Active homework plugin.
        body: Decoded operation and target.

    Raises:
        ValueError: Invalid request or stale target.
    """
    if plugin.api.stopping is True:
        raise ValueError("插件正在停止")
    action = body.get("action")
    if action == "group":
        async with plugin._config_lock:
            groups = plugin.config.get("groups", [])
            matches = [
                g
                for g in groups
                if isinstance(g, dict) and g.get("umo") == body.get("umo")
            ]
            name = body.get("class_name")
            if (
                len(matches) != 1
                or not body.get("umo")
                or not isinstance(name, str)
                or (name and name not in class_credentials(plugin.config))
                or (not name and body.get("enabled"))
            ):
                raise ValueError("请检查群订阅与班级分配")
            fields = ("enabled", *DEFAULT_OPTIONS)
            if any(type(body.get(k)) is not bool for k in fields):
                raise ValueError("开关值无效")
            updated = {**matches[0], "class_name": name, **{k: body[k] for k in fields}}
            plugin.config["groups"] = [
                updated if g is matches[0] else g for g in groups
            ]
            try:
                if await plugin.config.save_config_async() is False:
                    raise ValueError("配置已被更新，请刷新后重试")
            except BaseException:
                plugin.config["groups"] = groups
                raise
        return
    key = body.get("id")
    task = plugin.state.tasks.get(key) if isinstance(key, str) else None
    if not task:
        raise ValueError("任务不存在")
    if action == "delete":
        if key in plugin.api.deleting:
            raise ValueError("正在删除该任务")
        plugin.api.deleting.add(key)
        try:
            job = plugin.api.jobs.get(key)
            if job and not job.done():
                job.cancel()
                await asyncio.gather(job, return_exceptions=True)
            plugin.state.delete_task(key)
            for ticket, entry in list(plugin.api.pending_opens.items()):
                if entry[1] == key:
                    del plugin.api.pending_opens[ticket]
        except OSError as exc:
            raise ValueError("清理文件失败，请检查权限并重试") from exc
        finally:
            plugin.api.deleting.discard(key)
        return
    if key in plugin.api.deleting:
        raise ValueError("正在删除该任务")
    before = task.copy()
    if action == "retry" and task.get("status") == "failed":
        recipients = matching_groups(plugin.config, task.get("class_name"))
        if not recipients:
            raise ValueError("请先启用当前班级的群订阅")
        if (
            task.get("id") != key
            or not plugin.state.file_path(task.get("path")).is_file()
        ):
            raise ValueError("原始 PDF 不可用")
        for field in ("shares", "finished_at", "duration", "summary_fallback"):
            task.pop(field, None)
        task.update(
            recipient_umos=[g["umo"] for g in recipients],
            status="queued",
            error=None,
            result=None,
            delivery_errors=[],
            delivery_error_details=[],
        )
    elif (
        action == "revoke" and task.get("status") == "completed" and task.get("shares")
    ):
        if key in plugin.api.running:
            raise ValueError("推送仍在进行，请稍后重试")
        task["shares"] = {}
    else:
        raise ValueError("任务状态已变化，请刷新")
    try:
        plugin.state.save(key)
    except Exception:
        task.clear()
        task.update(before)
        raise
    if action == "retry":
        plugin.api.enqueue(key)
