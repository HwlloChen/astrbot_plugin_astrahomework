# Changelog

## Unreleased

- Add daily page opens and per-class trends under 班级统计. Add confirmed task deletion in 详情, including active work, local resources and counters.
- Raise WebP quality from 92 to 95 for new extractions.

- Add the opt-in query_group_homework tool for group-scoped history, status, original share links and optional classroom summaries.

- Add 扩展功能 → 白板作业管理 for task search, results, manual retries, link revocation and group settings. Existing dashboard settings remain available.
- Import state.json once into SQLite, preserving share keys and file paths. Log accepted uploads and final processing outcomes.
- Recover redundant JSON delimiters, retry malformed batches independently and fall back to ordered notes if consolidation fails.

- Reduce contour density with padded SVG tiles and staggered right/left rows; retain viewport coverage and parallax without aligning both sides.

- Fix blank contour backgrounds near the page bottom by extending both layers beyond the viewport and repeating their masks vertically; verify long-document scroll coverage.

- Keep whiteboard preview access in page navigation; remove repeated per-image links and the extra button beside 作业内容.

- Rebuild the share WebUI with paper-and-ink styling, a single yellow accent, self-hosted Saira, system-controlled light/dark themes, responsive navigation and accessible controls.
- Add `/share/{key}/whiteboard`: all extracted PDF pages, page selection, thumbnails, automatic fit/zoom, drag, touch pinch, keyboard controls, optional fullscreen and image retry. Image-enabled capabilities now include non-homework pages; PDF downloads remain separately gated. Preserve original page numbers.
- Navigation mapping: 作业图片 → 作业内容; 今日总结 → 课堂总结; 原始白板 remains the PDF section. 白板预览 is a new child page; existing share, image and PDF URLs remain valid.
- Use 今日白板作业 in the top brand and title, remove redundant descriptions and manual theme controls, and credit both GitHub projects in the reading-note footer.
- Add two contour layers with scroll parallax, a lighter single-layer mobile layout and reduced-motion support; place controls below images on mobile and thumbnails beside images on desktop. Remove rotation/fit buttons and add swipe, wheel and double-click controls.
- Compress future extracted images with WebP quality 95 / method 6 at unchanged raster dimensions; keep PNG if smaller or if encoding fails. Preserve existing PNGs and the original PDF.
- Preserve server-rendered summaries and original images without JavaScript; bound image transformations and recover from image/fullscreen failures.
- Add HTTP permission regressions and an optional real-browser suite with synthetic fixtures, desktop/mobile screenshots and bilingual guides.

## v1.0.5

- Analyze page batches independently with at most three concurrent model calls, replacing the sequential cumulative-summary chain.
- Merge per-batch summaries by page order in a single text-only call, skipping it for single-batch PDFs.
- Clarify the prompt so classroom exercises and examples are not reported as homework.
- Repair LaTeX and malformed Unicode escapes in model JSON before parsing, including summary-only responses.
- Truncate only the summary in group messages once the text exceeds 1500 characters, keeping homework and links.
- Name uploads `MM月DD日-NN.pdf`, record the client-reported modification time, and always create one content page per upload.
- Add GitHub Actions CI (tests, Ruff) and a release workflow that packages an installable ZIP.
