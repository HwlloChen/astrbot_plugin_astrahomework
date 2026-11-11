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
SHARE_HEADERS = {
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Content-Security-Policy": (
        "default-src 'none'; img-src 'self'; script-src 'self'; font-src 'self'; "
        "style-src 'self'; style-src-attr 'unsafe-inline'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}


def render_share(task, permissions, key):
    """Render only capabilities explicitly enabled with literal True.

    Args:
        task: Completed task containing untrusted model text.
        permissions: Independent image, summary and PDF capabilities.
        key: Opaque share capability used only in app-owned resource URLs.

    Returns:
        A complete HTML document with safe, readable no-JavaScript content.
    """
    key = escape(quote(key, safe=""), quote=True)
    cards = summary = pdf = ""
    if permissions.get("images") is True:
        cards = "".join(
            f'<figure class="homework-card"><a class="homework-image" '
            f'data-gallery="homework" data-type="image" '
            f'href="/share/{key}/image/{int(item["page"])}" '
            f'aria-label="放大第 {int(item["page"])} 页作业">'
            f'<img loading="lazy" decoding="async" src="/share/{key}/image/{int(item["page"])}" '
            f'alt="第 {int(item["page"])} 页白板作业">'
            '<span class="zoom" aria-hidden="true">放大浏览 ↗</span></a>'
            f"<figcaption><h3>第 {int(item['page'])} 页</h3>"
            f"<p>{escape(item['content'])}</p></figcaption></figure>"
            for item in task["result"]["homework_pages"]
        )
        cards = (
            '<section id="homework" aria-labelledby="gallery-title">'
            '<div class="section-heading"><h2 id="gallery-title">作业图片</h2>'
            f'<span class="count">{len(task["result"]["homework_pages"])} 页</span></div>'
            f'<div class="gallery">{cards}</div></section>'
            if cards
            else '<section id="homework" class="panel"><h2>暂无作业图片</h2>'
            "<p>本次白板未识别到作业页。请以老师的实际安排为准。</p></section>"
        )
    if permissions.get("summary") is True:
        text = task["result"]["summary"].strip() or "本次白板暂无可用总结。"
        summary = (
            '<section id="summary" class="panel summary" aria-labelledby="summary-title">'
            '<div class="section-heading"><div><p class="eyebrow">课堂回顾</p>'
            '<h2 id="summary-title">今日总结</h2></div>'
            '<button id="copy-summary" class="button secondary" type="button" hidden>复制总结</button></div>'
            '<p class="reading-hint">AI 生成内容，仅供参考。</p>'
            f'<div id="summary-content" class="prose">{MARKDOWN.render(text)}</div>'
            '<details class="summary-source"><summary>查看 / 手动复制 Markdown 原文</summary>'
            f'<pre id="summary-source">{escape(text)}</pre></details>'
            '<p id="summary-status" class="feedback" role="status" aria-live="polite"></p></section>'
        )
    if permissions.get("pdf") is True:
        modified = ""
        try:
            modified = datetime.fromisoformat(task["modified"]).strftime(
                "%Y年%m月%d日 %H:%M:%S"
            )
        except (KeyError, TypeError, ValueError):
            pass
        pdf = (
            '<section id="original" class="panel pdf"><div><h2>原始白板</h2>'
            "<p>完整内容，以原始白板为准。</p>"
            + (f"<p>文件修改时间：{escape(modified)}</p>" if modified else "")
            + "</div>"
            f'<a class="button" href="/share/{key}/pdf">查看 / 下载白板 PDF ↓</a></section>'
        )
    empty = (
        ""
        if cards or summary or pdf
        else (
            '<section class="panel"><h2>暂无可分享内容</h2>'
            "<p>此链接未开放图片、总结或 PDF。如需查看，请联系班级管理员。</p></section>"
        )
    )
    navigation = "".join(
        f'<a href="#{anchor}">{label}</a>'
        for content, anchor, label in (
            (cards, "homework", "作业图片"),
            (summary, "summary", "今日总结"),
            (pdf, "original", "原始白板"),
        )
        if content
    )
    navigation = (
        f'<nav class="section-nav" aria-label="本页内容">{navigation}</nav>'
        if navigation
        else ""
    )
    return TEMPLATE.substitute(
        name=escape(task["name"]),
        cards=cards,
        summary=summary,
        pdf=pdf,
        empty=empty,
        navigation=navigation,
    )
