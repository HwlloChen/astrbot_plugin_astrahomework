"""Permission-scoped HTML with untrusted summaries rendered by CommonMark."""

from datetime import datetime
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import quote

from markdown_it import MarkdownIt
from mdit_py_plugins.dollarmath import dollarmath_plugin

MARKDOWN = (
    MarkdownIt("commonmark", {"html": False, "breaks": True, "maxNesting": 32})
    .enable("table")
    .disable("image")
    .use(dollarmath_plugin, allow_labels=False, double_inline=False)
)
# No relative URLs, data URLs, protocol-relative URLs or embedded media. The
# parser applies this check after entity decoding and URL normalization.
MARKDOWN.validateLink = lambda url: (
    url.startswith("#") or url.lower().startswith(("https://", "http://", "mailto:"))
)

TEMPLATE = Template((Path(__file__).parent / "share.html").read_text(encoding="utf-8"))
WHITEBOARD_TEMPLATE = Template(
    (Path(__file__).parent / "whiteboard.html").read_text(encoding="utf-8")
)
SHARE_HEADERS = {
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Content-Security-Policy": (
        "default-src 'none'; connect-src 'self'; img-src 'self'; script-src 'self'; font-src 'self'; "
        "style-src 'self'; style-src-attr 'unsafe-inline'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}


def render_share(
    task, permissions, key, *, preview=False, whiteboard_pages=None, ticket=""
):
    """Render permission-scoped homework or its whiteboard child page.

    Args:
        task: Completed task containing untrusted model text.
        permissions: Independent image, summary and PDF capabilities.
        key: Opaque capability used only in app-owned resource URLs.
        ticket: One-time page load nonce.
        preview: Whether to render the whiteboard child page.
        whiteboard_pages: All extracted pages available to the preview.

    Returns:
        A safe, readable HTML document with a no-JavaScript fallback.
    """
    key = escape(quote(key, safe=""), quote=True)
    cards = summary = pdf = ""
    pages = (
        task["result"]["homework_pages"] if permissions.get("images") is True else []
    )
    if preview and whiteboard_pages is not None and permissions.get("images") is True:
        pages = whiteboard_pages
    modified = ""
    try:
        date = datetime.fromisoformat(task["modified"])
        modified = (
            f'<p class="file-date">文件修改时间 / <time datetime="{escape(date.isoformat())}">'
            f"{date.strftime('%Y.%m.%d / %H:%M')}</time></p>"
        )
    except (KeyError, TypeError, ValueError):
        pass
    if permissions.get("images") is True:
        figures = "".join(
            f'<figure class="homework-card" id="page-{item["page"]}">'
            f'<a class="homework-image" data-gallery="homework" data-type="image" '
            f'href="/share/{key}/image/{item["page"]}" '
            f'aria-label="放大第 {item["page"]} 页作业">'
            f'<img loading="lazy" decoding="async" src="/share/{key}/image/{item["page"]}" '
            f'alt="第 {item["page"]} 页白板作业">'
            '<span class="zoom" aria-hidden="true">放大浏览 ↗</span></a>'
            f'<figcaption><p class="eyebrow">// PAGE {item["page"]:03d}</p>'
            f'<h3>第 {item["page"]} 页</h3><p class="homework-text">{escape(item["content"])}</p>'
            "</figcaption></figure>"
            for item in (pages if not preview else [])
        )
        cards = (
            '<section id="homework" aria-labelledby="gallery-title">'
            '<div class="section-heading"><div><p class="eyebrow">// HOMEWORK</p>'
            '<h2 id="gallery-title">作业内容</h2></div></div>'
            f'<div class="gallery">{figures}</div></section>'
            if pages
            else '<section id="homework" class="empty-state"><p class="eyebrow">// HOMEWORK</p>'
            "<h2>暂无作业图片</h2><p>本次白板未识别到作业页，请以老师的实际安排为准。</p></section>"
        )
        if preview and not pages:
            cards = (
                '<section class="empty-state"><h2>暂无白板图片</h2>'
                "<p>白板图片尚未生成或已被清理，请重新上传 PDF。</p></section>"
            )
        if preview and pages:
            cards = WHITEBOARD_TEMPLATE.substitute(
                key=key,
                first_url=f"/share/{key}/image/{pages[0]['page']}",
                first_alt=f"第 {pages[0]['page']} 页白板",
                options="".join(
                    f'<option value="{item["page"]}">第 {item["page"]} 页 / 共 {len(pages)} 页</option>'
                    for item in pages
                ),
                pages="".join(
                    f'<figure class="board-page" id="page-{item["page"]}">'
                    f'<a href="/share/{key}/image/{item["page"]}">'
                    f'<img loading="lazy" decoding="async" src="/share/{key}/image/{item["page"]}" '
                    f'alt="第 {item["page"]} 页白板"></a>'
                    f"<figcaption><h3>第 {item['page']} 页</h3>"
                    f'<p class="homework-text">{escape(item["content"])}</p></figcaption></figure>'
                    for item in pages
                ),
            )
    if permissions.get("summary") is True and not preview:
        text = task["result"]["summary"].strip() or "本次白板暂无可用总结。"
        summary = (
            '<section id="summary" class="summary" aria-labelledby="summary-title">'
            '<div class="section-heading"><div><p class="eyebrow">// CLASS SUMMARY</p>'
            '<h2 id="summary-title">课堂总结</h2></div>'
            '<button id="copy-summary" class="ef-btn button secondary" type="button" hidden>复制总结</button></div>'
            '<p class="reading-hint">AI 生成内容，仅供参考。</p>'
            f'<div id="summary-content" class="prose">{MARKDOWN.render(text)}</div>'
            '<details class="summary-source"><summary>查看 / 手动复制 Markdown 原文</summary>'
            f'<pre id="summary-source">{escape(text)}</pre></details>'
            '<p id="summary-status" class="feedback" role="status" aria-live="polite"></p></section>'
        )
    if permissions.get("pdf") is True and not preview:
        pdf = (
            '<section id="original" class="pdf"><div><p class="eyebrow">// ORIGINAL FILE</p>'
            "<h2>原始白板</h2><p>查看完整白板内容，核对老师的安排。</p></div>"
            f'<a class="ef-btn button" href="/share/{key}/pdf">查看 / 下载 PDF ↓</a></section>'
        )
    empty = (
        ""
        if cards or summary or pdf
        else (
            '<section class="empty-state"><h2>暂无可分享内容</h2>'
            "<p>此链接未开放图片、总结或 PDF。如需查看，请联系班级管理员。</p></section>"
        )
    )
    navigation = (
        '<nav class="page-nav" aria-label="作业页面">'
        f'<a href="{f"/share/{key}" if preview else "#content"}"'
        + (' aria-current="page"' if not preview else "")
        + "><small>// HOMEWORK</small>作业详情</a>"
    )
    if permissions.get("images") is True:
        navigation += (
            f'<a href="/share/{key}/whiteboard"'
            + (' aria-current="page"' if preview else "")
            + "><small>// WHITEBOARD</small>白板预览</a>"
        )
    navigation += "</nav>"
    if not preview:
        sections = "".join(
            f'<a href="#{anchor}">{label}<span aria-hidden="true">↘</span></a>'
            for content, anchor, label in (
                (cards, "homework", "作业内容"),
                (summary, "summary", "课堂总结"),
                (pdf, "original", "原始白板"),
            )
            if content
        )
        if sections:
            navigation += (
                f'<nav class="section-nav" aria-label="本页内容">{sections}</nav>'
            )
    metric = (
        f'<div class="hero-metric"><span class="metric-number">{len(pages):02d}</span>'
        + (
            "<span>白板总页数</span><small>WHITEBOARD PAGES</small></div>"
            if preview
            else "<span>已识别作业页</span><small>HOMEWORK PAGES</small></div>"
        )
        if permissions.get("images") is True
        else ""
    )
    return TEMPLATE.substitute(
        title="今日白板作业",
        ticket=escape(ticket, quote=True),
        body_class="preview-page" if preview else "homework-page",
        eyebrow="WHITEBOARD PREVIEW" if preview else "CLASS HOMEWORK",
        name=escape(task["name"]),
        modified=modified,
        metric=metric,
        cards=cards,
        summary=summary,
        pdf=pdf,
        empty=empty,
        navigation=navigation,
    )
