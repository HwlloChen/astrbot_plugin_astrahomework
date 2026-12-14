"""Read-only history scoped to the calling AstrBot group."""

from datetime import datetime, time, timedelta
from urllib.parse import quote, urlsplit

from .classes import matching_groups


def query_history(config, tasks, event, limit, start, end, board_id, include_summary):
    """Return only records addressed to the current group in its active class.

    Args:
        config: Current plugin configuration.
        tasks: Persisted and in-flight task map.
        event: Trusted AstrBot conversation context.
        limit: Maximum history rows.
        start: Optional inclusive local ISO date or datetime.
        end: Optional inclusive local ISO date or datetime.
        board_id: Exact task ID for detail mode.
        include_summary: Explicit request for the group's classroom notes.

    Returns:
        A bounded result or an error without private task diagnostics.
    """
    denied = {"error": "当前会话未获授权查询群作业。"}
    group_id = event.get_group_id()
    umo = event.unified_msg_origin
    if (
        not group_id
        or event.is_private_chat()
        or not isinstance(umo, str)
        or not umo.strip()
    ):
        return denied
    groups = config.get("groups")
    if not isinstance(groups, list):
        return denied
    matches = [g for g in groups if isinstance(g, dict) and g.get("umo") == umo]
    if len(matches) != 1:
        return denied
    group = matches[0]
    name = group.get("class_name")
    if (
        group.get("ai_query") is not True
        or (group.get("group_id") and str(group["group_id"]) != str(group_id))
        or not any(g["umo"] == umo for g in matching_groups(config, name))
    ):
        return denied
    if type(limit) is not int or not 1 <= limit <= 20:
        return {"error": "limit 必须是 1 至 20 的整数。"}
    if (
        not all(isinstance(v, str) and len(v) <= 128 for v in (start, end, board_id))
        or type(include_summary) is not bool
    ):
        return {"error": "参数格式错误。"}
    if board_id and (start or end) or include_summary and not board_id:
        return {
            "error": "详情请只传 board_id，可选 include_summary。时间范围仅用于列表。"
        }
    now = datetime.now()
    try:
        upper = datetime.fromisoformat(end) if end else now
        if len(end) == 10:
            upper = datetime.combine(upper.date(), time.max)
        lower = (
            datetime.fromisoformat(start)
            if start
            else datetime.combine(upper.date() - timedelta(days=6), time.min)
        )
        if lower.tzinfo or upper.tzinfo or lower > upper:
            raise ValueError
    except (ValueError, OverflowError):
        return {
            "error": "请输入有效的本地时间范围，格式 YYYY-MM-DD 或 YYYY-MM-DDTHH:MM:SS，开始不能晚于结束。"
        }
    origin = str(config.get("public_url") or "").strip().rstrip("/")
    try:
        url = urlsplit(origin)
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
        ):
            origin = ""
    except ValueError:
        origin = ""
    rows = []
    for key, task in tasks.items():
        if (board_id and key != board_id) or task.get("class_name") != name:
            continue
        status = task.get("status")
        share = None
        if status == "completed":
            shares = task.get("shares")
            if not isinstance(shares, dict):
                continue
            own = [
                (k, s)
                for k, s in shares.items()
                if isinstance(s, dict) and s.get("umo") == umo
            ]
            if len(own) != 1:
                continue
            share = own[0]
        elif status in ("queued", "processing", "failed"):
            recipients = task.get("recipient_umos")
            if not isinstance(recipients, list) or umo not in recipients:
                continue
        else:
            continue
        try:
            stamp = datetime.fromisoformat(
                task.get("uploaded_at") or task.get("modified")
            )
            if stamp.tzinfo:
                stamp = stamp.astimezone().replace(tzinfo=None)
        except (TypeError, ValueError, OverflowError):
            continue
        if board_id or lower <= stamp <= upper:
            rows.append((stamp, key, task, share))
    rows.reverse()
    rows.sort(key=lambda x: x[0], reverse=True)
    if board_id and not rows:
        return {"error": "未找到本群的这份作业。"}
    items = []
    for stamp, key, task, share in rows[:limit]:
        result = (task.get("result") or {}) if share else {}
        permissions = share[1] if share else {}
        link = f"{origin}/share/{quote(share[0], safe='')}" if share and origin else ""
        images = link and permissions.get("images") is True
        item = {
            "board_id": key,
            "datetime": stamp.isoformat(timespec="seconds"),
            "class_name": name,
            "status": task["status"],
            "share_url": link or None,
            "whiteboard_url": f"{link}/whiteboard" if images else None,
            "pdf_url": f"{link}/pdf"
            if link and permissions.get("pdf") is True
            else None,
            "homework_pages": [],
        }
        budget = 20000 if board_id else 2000
        for page in result.get("homework_pages", []):
            number = page["page"]
            content = page["content"]
            if len(content) > budget:
                item["truncated"] = True
            item["homework_pages"].append(
                {
                    "page": number,
                    "content": content[:budget],
                    "image_url": f"{link}/image/{number}" if images else None,
                }
            )
            budget = max(0, budget - len(content))
        if board_id:
            item.update(
                filename=task.get("name"),
                modified=task.get("modified"),
                finished_at=task.get("finished_at"),
                processed_pages=task.get("processed_pages"),
                total_pages=task.get("total_pages"),
            )
            if include_summary and permissions.get("summary") is True:
                item["summary"] = result.get("summary", "")[:20000]
        items.append(item)
    return {"items": items, "has_more": len(rows) > limit}
