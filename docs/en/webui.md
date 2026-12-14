# Homework share WebUI

## Class statistics and deletion

Open **班级统计 → 查看班级** for daily trends and per-task opens over 7, 30 or 90 days. Use the slider to inspect individual dates. A loaded, visible homework document reports once to `POST /share/{key}/opened`. Refreshes count again. Preview, PDF and image requests do not count. Daily totals use server dates and store no visitor IDs. Disabled scripts and blocked reports are excluded. Earlier visits cannot be reconstructed.

Confirm **处理记录 → 详情 → 删除任务** to cancel work and remove the local PDF, images, results, shares, daily counters and legacy snapshot entry. Previously sent messages and external backups remain.

![Class statistics](../images/stats-1440.png)
![Mobile statistics](../images/stats-390.png)

## Group homework tool

In **白板作业管理 → 群订阅 → 编辑**, bind a valid class, enable the subscription and turn on **允许群内 AI 查询本群历史作业**. The default is off. The model must support tools and AstrBot must allow `query_group_homework`. Administrators can check the switch with `/homework status`.

The tool takes `limit` (1–20, default 5), inclusive local ISO dates or datetimes `start` and `end` (default last seven calendar days), or a single `board_id` from the list. Time uses upload time or legacy file modification time. Homework text is capped at 2,000 characters per list entry and 20,000 in detail, with a truncation flag. Only explicit detail requests with `include_summary=true` include shared notes.

The caller cannot select a group or class. Completed tasks require the current group's own share. Pending and failed tasks require recorded recipient membership. Unattributed legacy records are skipped. Existing bearer links retain their original access, including classroom notes where enabled. Direct links are null without a public URL or corresponding permission.

## Management and migration

Open **扩展功能 → 白板作业管理** or the view in AstrBot plugin details. Existing settings still manage credentials and providers.

- **处理记录** filters tasks by file, class, ID and status. Active lists refresh every four seconds. Inspect results and delivery failures, retry failed PDFs with current group delivery settings or permanently revoke all links for a task.
- **群订阅** assigns registered groups to classes and edits delivery switches. Register a new group with `/homework subscribe`.
- The plugin logs accepted uploads and processing outcomes. It repairs redundant closing delimiters and trailing commas, retries invalid batches, timeouts and connection failures up to twice, and withholds incomplete results. Failed consolidation falls back to ordered notes within 20,000 characters.
- Stop the plugin and back up the whole data directory and configuration. On first load, one SQLite transaction imports tasks, shares and subscriptions from `state.json` into `homework.sqlite3`. If import fails, correct the source and reload. The old JSON remains a historical snapshot. Removing the database can restore stale links. PDFs and images stay in place. Retry interrupted tasks manually.

![Desktop management](../images/manage-1440.png)
![Mobile management](../images/manage-390.png)

Open a group's share link to read its homework, summary and original PDF, according to that link's independent capabilities. Desktop navigation appears in a sidebar; mobile navigation wraps at the top. Light and dark themes follow the system exclusively, including live preference changes. There is no manual switch, and preferences stored by older versions do not override the system.

| Previous entry | Current entry |
| --- | --- |
| 作业图片 | 作业详情 → 作业内容 |
| 今日总结 | 作业详情 → 课堂总结 |
| 原始白板 | 作业详情 → 原始白板 (PDF) |
| Image enlargement | Clicking an image still opens the lightbox; 白板预览 opens the new child page |

## Whiteboard preview

Each image-enabled share has its own `/share/{key}/whiteboard` page, including **all extracted PDF pages**, even pages without homework. The homework details still list only recognized homework. Existing jobs work as long as their extracted images remain available. Open the preview from the page navigation. URL fragments such as `#page-3` can still select an original page directly.

On mobile, the image comes first and page/zoom controls appear below it. Swipe horizontally at initial zoom to change pages, drag vertically to scroll the page, pinch to zoom and drag to pan when enlarged. Double-tap to enlarge or reset. Thumbnails form a horizontal strip. On desktop, the toolbar appears above the image; wide screens show thumbnails in a scrollable right column. Use the wheel to zoom, drag to pan, double-click to reset, or focus the image region and use left/right keys for pages, `+` / `-` for zoom, `0` to reset and up/down to pan.

Zoom ranges from 100% to 600% relative to initial fit. Rotation and fit buttons have been removed; page changes and viewport resizing automatically fit the image. Fullscreen appears only where supported; Escape or the exit button leaves fullscreen. Open original opens the selected stored image in a new tab. Failed images and loads exceeding 20 seconds offer retry. Without JavaScript, all figures remain readable with direct image links.

**Image-enabled capabilities now expose all extracted whiteboard pages**, including non-homework pages. Summary-only, PDF-only and invalid capabilities still receive 404 for preview/image access. PDF download permission remains independent. Missing or never-generated images show an empty state; browsing does not rerun model analysis.

## Image compression

Future PDF extraction encodes the existing raster into high-quality lossy WebP using Pillow (`quality=95`, `method=6`), preserving its exact width and height. The existing PDF rendering pixel limit still applies; compression adds no downsampling.

PNG lossless encoding must reproduce every pixel. WebP can instead predict image blocks, compress color information and quantize less noticeable details before entropy coding. This is described as **visually lossless**, not mathematically lossless: small text, color and high-contrast edges may change, and imperceptibility is not guaranteed at every magnification.

WebP is adopted only when smaller than the original PNG; encoder errors or larger outputs preserve PNG. Storage, model inputs and group image delivery support both extensions, and HTTP responses use the correct MIME type. Existing PNGs remain readable and are not recompressed automatically. The original PDF remains available for checking details.

A synthetic mixed page containing text, colored fine lines and photograph-like texture measured 282,300 bytes as PNG and 100,874 bytes as WebP, a 64.3% reduction at unchanged 900×600 dimensions. This is a fixture result, not a guaranteed compression ratio. Regressions check dimensions, size, whole-image/text-region pixel error and PNG fallback.

## Background and attribution

The top brand reads 今日白板作业; the sidebar contains navigation without repeated descriptions. Two contour layers scroll at different slow speeds on desktop; mobile retains one layer. Each layer extends 200px above and below the viewport and repeats its texture vertically with quiet gaps and alternating right/left rows, preventing exposed edges at the bottom of long documents. Reduced-motion preferences disable parallax, and a static background remains available without JavaScript. The reading-note footer credits and links to the AstraHomework and astrbot_plugin_astrahomework GitHub repositories.

## Screenshots

Screenshots use synthetic classroom data and generated fixture images.

![Homework details, desktop light](../images/homework-desktop-light.png)

![Whiteboard preview, mobile touch](../images/whiteboard-mobile-light.png)

![Whiteboard preview, desktop dark](../images/whiteboard-desktop-dark.png)

## Updating

Install the updated `requirements.txt` in the AstrBot Python environment (Pillow is new), then reload the plugin, then refresh an existing share link. Fonts, CSS and scripts are self-hosted; no runtime CDN is required. Proxy all of `/share/`, including the new child path and `/share/assets/fonts/Saira.ttf`. No Android API response schema changes are required for these HTML routes.

## Browser regressions

Run from the plugin directory. Install the Python requirements and aiohttp in the interpreter used for tests. Browser dependencies can be isolated outside the plugin:

```sh
npm install --prefix /tmp/astra-ui-browser playwright
node /tmp/astra-ui-browser/node_modules/playwright/cli.js install chromium
NODE_PATH=/tmp/astra-ui-browser/node_modules node test_browser.cjs
```

Set `ASTRA_TEST_PYTHON` to a Python executable with aiohttp, PyMuPDF, Pillow, markdown-it-py and mdit-py-plugins installed if `python3` does not have them. Set `ASTRA_SCREENSHOTS` to an output directory to capture screenshots. Adapt temporary paths and environment-variable syntax to your operating system.

The test runner starts `tests/browser_fixture.py` on a random loopback port with temporary files, uses production rendering and HTTP handlers, and cleans up on exit. It checks 360/390/430/768/1024/1440 widths in both themes, horizontal overflow, CSP, original page selection, zoom, drag, reset, keyboard controls, fullscreen, retry, clipboard, formula rendering, live system theme changes, scroll parallax and reduced motion, touch pinch, portrait/landscape, capability isolation and JavaScript-disabled fallbacks. Touch is simulated through Chromium; physical iOS/Android WebViews and deployed proxies are outside this test.

Also run `python3 -m unittest discover -v -p 'test_*.py'`, `node --test test_share.js`, `ruff format .`, and `ruff check .`.
