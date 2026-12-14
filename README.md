# astrbot_plugin_astrahomework / 班级白板作业

Upload a whiteboard PDF, analyze it in configurable concurrent multimodal LLM batches (default four images), and send homework/summary to subscribed groups. The plugin targets AstrBot v4.28.2 with `Context.llm_generate`, Python 3.14, and the dependencies in `requirements.txt` (PyMuPDF, Pillow, markdown-it-py and mdit-py-plugins). It uses AstrBot's aiohttp dependency.

## Group AI queries

Enable `ai_query` per subscribed group with a valid class to use [query_group_homework](docs/en/webui.md#group-homework-tool). Default off. Requests use the current conversation and reuse only that group’s own share links.

## Dashboard and upgrade

**班级统计** shows daily opens and per-class task lists over 7, 30 or 90 days. Allow POST requests to `/share/{key}/opened` through the reverse proxy. **详情 → 删除任务** permanently removes the task, its counters, local files and any matching legacy snapshot entry.

Open **扩展功能 → 白板作业管理** in AstrBot to inspect jobs, retry failures, revoke links and edit subscriptions. See the [Chinese guide](docs/zh/webui.md) or [English guide](docs/en/webui.md).

On first load the plugin imports the original state.json into homework.sqlite3 transactionally. Keep the full data directory and native config together when backing up. The original JSON is a pre-upgrade snapshot only. Restoring it alone loses later changes and can reactivate revoked links.

## Setup in AstrBot

Install/reload this plugin in **Extensions → Plugins**, then open its **Configuration** panel. AstrBot generates the form from `_conf_schema.json` and persists values in `data/config/astrbot_plugin_astrahomework_config.json`:

- **classes**: native `template_list`; add each unique **class_name** and independent long random **token**, then save. Put only that class's token in its Android client. Class names are case-sensitive stable identities: **do not rename or reuse them** (create a new name instead); rotating a token preserves task ownership. Names/tokens are trimmed; empty names/tokens, normalized duplicates, malformed entries or tokens containing whitespace/non-printable/non-ASCII characters fail closed for **all classes**, including delivery and existing share access. Fix invalid entries before use. Tokens are masked with `secret`, not encrypted on disk; protect config files. Legacy **api_token** is retained hidden solely to prevent schema-upgrade deletion and never authorizes requests.
- **bind_host**, **port**: default `127.0.0.1:59178`; route the public HTTPS endpoint to this address. Avoid binding directly to the Internet without a TLS/auth-aware reverse proxy.
- **provider_id**: choose a multimodal chat provider from AstrBot's provider selector. If blank, the first subscribed group's current chat provider is used; without either, analysis fails.
- **analysis_batch_size**: number of page images per model call, default **4**, strictly an integer **1–16**. Lower it if your provider limits images or requests time out; larger values require sufficient provider context/image capacity. Invalid values fail with a configuration diagnostic before PDF extraction.
- **public_url**: optional public HTTPS origin, e.g. `https://school.example.com`. Proxy all of `/share/`, including `/share/assets/`, to the plugin service to enable share links; leave blank to omit them. Keep the original paths (do not strip `/share/`) and proxy the API prefix separately if Android clients use that origin.
- **groups**: native `template_list` entries (one per UMO) with **class_name**, **enabled** (default false), group name/ID, and independent `homework`, `summary`, `send_homework_text`, `send_homework_images`, `send_homework_link`, `send_summary`, `send_pdf`, and `send_pdf_link` switches. Subscribe from a group to register a **disabled, unassigned** entry. Save classes first, reopen configuration, choose the class from the actual dropdown, then explicitly enable the group. Repeated subscribe never changes existing settings or re-enables a disabled group. Missing/invalid class or missing/non-boolean enabled grants nothing. Analysis runs once per upload for enabled groups of **only its class**; recipient settings are snapshotted and revalidated after analysis/before delivery. Duplicate UMOs are denied altogether (even across classes). The dropdown is populated by updating the in-memory `AstrBotConfig.schema` options on plugin creation; core's config service returns this runtime schema and `ConfigItemRenderer` renders `options` with `v-select`. Dashboard save reloads the plugin, so save/reopen is necessary; unsaved edits cannot update the dropdown. No core/dashboard files or on-disk schema are rewritten. PDF processing is serialized to bound worker concurrency. No rendering or model call is performed when both analysis features are disabled; enabled analysis splits pages into ceil(pages / analysis_batch_size) batches. Batches run **independently with at most three in flight**, each receiving only its own page texts/images and a 180-second timeout, so no earlier page can bias later homework detection. Batch summaries are merged by page order in one extra text-only call (skipped for a single batch); homework keeps original PDF page numbers. Any failed/invalid batch cancels the remaining calls and fails the whole analysis without partial delivery or automatic retries. Long PDFs can exceed the Android polling window: resume polling the existing task ID instead of uploading again; the server task continues independently. Uploads are stored as `files/YY/MM/MM月DD日-NN.pdf`, and each successful upload gets one content page whose group message truncates only the summary once the text would exceed 1500 characters.

### Rename migration

The plugin ID, import package, installation directory and ZIP root are all exactly **astrbot_plugin_astrahomework**; install `astrbot_plugin_astrahomework.zip` with a single `astrbot_plugin_astrahomework/` root as `data/plugins/astrbot_plugin_astrahomework/`. Author **etaris**, version **v1.0.5**, group commands and existing functionality are unchanged. There are no old-name aliases, redirects or automatic config/data-directory fallbacks.

Before first loading the renamed plugin:

1. Stop the plugin (preferably stop AstrBot) and back up its existing configuration and entire plugin data directory outside the installation. Do not run both installations together: they share the listener port and group commands.
2. Move `data/config/astrahomework_config.json` (or the configuration JSON belonging to an earlier installation name) to `data/config/astrbot_plugin_astrahomework_config.json`, preserving all values, class names/tokens and group settings. If the destination already exists, back it up and reconcile it manually; do not silently overwrite either configuration.
3. Move `data/plugin_data/astrahomework/` (or the **entire** data directory belonging to an earlier installation name) to `data/plugin_data/astrbot_plugin_astrahomework/`, including `homework.sqlite3` when present, `state.json`, `files/` and `images/`, preserving their relative paths. Do not copy only `state.json` or merge task directories blindly. This retains task IDs and class/share identities; interrupted tasks still fail on restart as before.
4. Rename `data/plugins/astrahomework/` to `data/plugins/astrbot_plugin_astrahomework/` (or remove the previous installation and install the new directory/package), then start AstrBot and verify the configuration and stored tasks before accepting uploads. Loading before migration would create separate empty config/state rather than discover the previous location.
5. Reverse-proxy API locations to `/api/plugin/astrahomework` (append `/health`, `/upload`, `/tasks/{id}` or `/config` as needed). The HTTP prefix is deliberately **independent of the plugin ID** so that already-deployed Android clients keep working; only the plugin ID, import package, installation directory, ZIP root, AstrBot config file and data directory use `astrbot_plugin_astrahomework`. Existing class tokens remain valid. `/share/` paths are unchanged when the public origin and migrated state/files remain the same.

**Android compatibility:** The Android app sends `/api/plugin/astrahomework`, which is exactly the served prefix. Do not change the server prefix to the plugin ID: that breaks health checks and uploads for existing clients. If you previously deployed the plugin-ID prefix, revert it or add a reverse-proxy rewrite to `/api/plugin/astrahomework`.

### Upgrade safely

Back up config/state first. Legacy `state.json` subscriptions migrate **disabled and unassigned**, persisted to native config before removal from state; existing groups are not auto-enabled or assigned. Legacy global flags may seed content switches, never authorization. Existing native entries without class assignment cannot receive anything even if their old enabled flag is true. Add valid classes with new independent tokens, save/reopen, explicitly assign and enable each intended group, and update each client credential. Legacy tasks without class identity, including their old public shares, are denied; re-upload under a class token. There is no wildcard token or automatic assignment to the first class. Existing class task/share identity is not rewritten. Configuration changes affect subsequent tasks; reload for listener address/port changes.

There are no environment variables required. Uploaded PDFs, rendered images, and task metadata live in `data/plugin_data/astrbot_plugin_astrahomework/`; configuration remains managed by AstrBot. Files and task history are retained until manually removed (stop plugin before cleaning). Interrupted tasks are marked failed on restart; re-upload to retry.

## API

All `/api/plugin/astrahomework/*` endpoints require `Authorization: Bearer <class token>`; each credential resolves exactly one class:

- `GET /api/plugin/astrahomework/health`: authenticated health check returning `{"status":"ok","class_name":"your class"}` for Android.
- `POST /api/plugin/astrahomework/upload`: multipart with one `file` part ending in `.pdf`; maximum 30 MiB, 1–80 unencrypted pages. Returns HTTP 202 and task `id`.
- `GET /api/plugin/astrahomework/tasks/{id}`: status `queued` / `processing` / `completed` / `failed`, analysis `result`, failure `error`, `delivery_errors` (the original failed-UMO list), and `delivery_error_details` (entries `{umo, error}`). Processing errors include stage, original exception type/reason, and batch/page range when applicable; timeouts have an explicit reason. Logs include the task ID and sanitized traceback. Known credentials, bearer tokens and share capabilities are redacted; do not expose diagnostic logs publicly. Existing persisted tasks may omit the new details field. Tasks persist `class_name`; only that class can read them. Cross-class/missing-class/unknown IDs return 404. A completed task with delivery errors means analysis succeeded but at least one platform delivery failed.
- `GET /api/plugin/astrahomework/config`: read-only `class_name` and allowlisted group settings for this class only (including disabled assigned groups); never tokens, the class registry, or other classes' settings. Change subscriptions in group commands and switches in the AstrBot dashboard. PUT is no longer supported.

Public capability routes: `GET /share/{key}` (responsive homework details), `GET /share/{key}/whiteboard` (a dedicated, image-permission-scoped preview with page selection, zoom, drag and optional fullscreen), `GET /share/{key}/image/{page}` (all extracted whiteboard pages when that group's image links are enabled), and `GET /share/{key}/pdf` (only when that group's PDF links are enabled). Each group gets a distinct capability key; the task ID is not a share key. The summary is visible only for groups with summary delivery enabled. Capabilities may be forwarded: treat them as private bearer links. Group changes do not revoke already-created capabilities; removing/invalidating the owning class denies share access, but restoring it restores access. Stop the plugin and delete the task to permanently revoke links. Share creation and push are restricted to explicitly enabled, valid matching-class groups.

### HTTP transport and limits

`http_service.py` owns the aiohttp application factory and listener; `api.py` owns authenticated handlers and capability permissions. aiohttp provides HTTP/1.1 persistent connections, chunked request framing and streaming multipart parsing. Upload `Expect: 100-continue` is authenticated and its declared size checked **before** sending `100 Continue`; unsupported expectations receive 417. File responses support HEAD (headers without a body), byte ranges (206 / unsatisfiable 416), ETag/Last-Modified conditional requests (304), and date-based If-Range. This is not a claim of HTTP/2, every optional HTTP feature, or browser lightbox certification; terminate TLS/HTTP/2 at the reverse proxy.

Uploads must contain exactly one `file` part with a `.pdf` filename. The streamed PDF limit is 30 MiB; the declared whole-request/application limit allows an additional 1 MiB for multipart overhead. Compressed request bodies are rejected (415). The upload handler has a 120-second wall-clock timeout (408), including slow/chunked input and validation; PDF/model jobs are separate. The listener uses a 30-second idle keepalive timeout, 10-second shutdown drain, backlog 128, 8190-byte request-line/header-field parser bounds and a configured 64-header bound. Configure proxy body/time limits consistently; parser limits and exact behavior depend on the installed aiohttp version. Failed uploads remove their partial PDF and do not create a queued task.

### FRP TCP with PROXY protocol v2 (opt-in)

For the confirmed FRP INI mapping below, set the plugin configuration **proxy_protocol_version** to **v2** (default **disabled**), **bind_host** to **127.0.0.1**, and **port** to **59178**. Save configuration and **reload the plugin** in Extensions → Plugins (restart AstrBot if your deployment does not reload on save). Restart/reload frpc after editing its mapping. Keep your existing section name and server/login settings:

```ini
[your-existing-proxy-name]
type=tcp
local_ip=127.0.0.1
local_port=59178
remote_port=59178
auto_https=auto
proxy_protocol_version=v2
```

The plugin and **frpc must be colocated**, with frpc's connection reaching the plugin from an actual loopback TCP peer. Containers with different network namespaces are not automatically colocated in this sense; do not change the plugin bind to `0.0.0.0` to bypass the boundary. Enabled mode requires a literal loopback bind (`127.0.0.1` or `::1`, not `localhost`) and separately validates the actual TCP peer before accepting a v2 header. Do not expose the loopback listener through an untrusted local forwarding service. Local processes can send headers, but **source/destination addresses are discarded**, never installed as the request peer or used for authorization. All API requests still require the same class Bearer token; capability/share permissions are unchanged.

One listener serves the same port: a bounded asyncio protocol adapter consumes the binary preface before handing the real transport and remaining bytes to aiohttp's public server protocol factory. No extra proxy port, private HTTP parser patch, forwarded-IP authentication, or TLS decoding is used. Ordinary direct HTTP starting with a normal method (e.g. `GET`, `POST`) still works in enabled mode; a connection starting with `CR` commits to PROXY v2 detection and a signature mismatch is closed, not retried as HTTP. Prefaces must finish within **5 seconds from connection acceptance** (including silent connections). Canonical v2 `LOCAL/UNSPEC` with zero payload and `PROXY/STREAM` IPv4 (12-byte address block) / IPv6 (36-byte address block) are supported. TLVs, noncanonical LOCAL payloads, v1, other versions/commands/families, datagrams, malformed/oversized headers and incomplete/timed-out headers fail closed without an HTTP response. The maximum retained preface is 52 bytes; HTTP/body bytes following it go directly to aiohttp. Keepalive requests on an established connection do not repeat the preface.

**PROXY v2 is not TLS.** `auto_https=auto` is a provider-specific extension, not proof that HTTPS is terminated upstream. Keep that line only according to your FRP provider's instructions and verify where certificates/TLS terminate. The bytes *after* the PROXY header must be plaintext HTTP for this listener. If the tunnel instead forwards a TLS ClientHello, terminate TLS in a suitable trusted reverse proxy (for example Nginx with appropriate PROXY support) and forward ordinary HTTP, or use your provider's documented TLS termination. Enabling v2 fixes the binary preface / `Invalid method b'\\x00'` mismatch only; it does not itself solve HTTPS configuration. Public upload tokens and share links require a verified HTTPS endpoint.

To disable this feature, set the plugin to **disabled** and remove/disable `proxy_protocol_version=v2` in the frpc mapping, then reload both. Default mode remains the ordinary aiohttp HTTP listener.

### Nginx HTTPS proxy example

Inside your TLS `server` block (TLS certificates/configuration omitted):

```nginx
client_max_body_size 32m;
client_body_timeout 120s;
location /api/plugin/astrahomework/ {
    proxy_pass http://127.0.0.1:59178;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header Authorization $http_authorization;
    proxy_set_header Connection "";
    proxy_connect_timeout 10s;
    proxy_send_timeout 150s;
    proxy_read_timeout 150s;
}
location /share/ {
    proxy_pass http://127.0.0.1:59178;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header Connection "";
    proxy_connect_timeout 10s;
    proxy_send_timeout 150s;
    proxy_read_timeout 150s;
}
```

No trailing URI on `proxy_pass`: preserve both full API and share/assets paths. The 32m proxy limit accommodates multipart framing; it **does not raise** the plugin's 30 MiB PDF limit (31 MiB declared request budget). The plugin limit is known from code/tests. A production failure around 6 MiB is **not yet attributed** to Nginx, a CDN, client, or plugin: inspect actual response status/body and proxy/plugin logs, compare a direct localhost upload with public HTTPS, and check all intermediary body/time limits. No production error source was verified here.

### Image preprocessing

After rasterizing each page with the existing resolution/pixel bounds, extraction tries WebP at quality 95 and method 6 without changing image dimensions. This is visually lossless **lossy** encoding, not pixel-exact compression. Only smaller outputs replace PNG; encoder failure or larger outputs retain PNG. New jobs use the actual PNG/WebP path for model input and image delivery; existing PNGs remain readable. The original PDF is retained. See the [compression explanation](docs/en/webui.md#image-compression) for tradeoffs and a measured fixture example. Install the updated requirements (including Pillow) before reloading.

### Separate share WebUI

`webui/share.html` and the renderer in `webui/__init__.py` are separate from HTTP handling. The permission-scoped page uses a paper-and-ink reading layout, one yellow accent, self-hosted Saira, desktop sidebar navigation, wrapping mobile navigation, system-controlled light/dark themes, subtle contour scroll parallax (static with reduced motion), formatted summaries, original PDF access and print styles. Each share with image permission has a separate **白板预览** child page; that image capability now exposes all extracted PDF pages, including pages without homework. The preview preserves original page numbers and supports page selection, thumbnails, 100–600% zoom relative to fit, automatic fitting, bounded dragging, two-finger pinch, keyboard controls, optional fullscreen and retry on image failures. Without JavaScript it remains a list of readable images with original links. See [中文使用说明](docs/zh/webui.md) / [WebUI guide](docs/en/webui.md) for navigation mappings and screenshots. Summaries use server-side CommonMark (headings, lists, tables, quotes and code) with raw HTML, embedded images and unsafe URL schemes disabled. Math supports `$...$` inline and `$$...$$` block notation via **official KaTeX 0.16.22**, vendored with fonts and license under `webui/assets/`; no runtime CDN is required. KaTeX runs with untrusted commands disabled and bounded expansion. Invalid/unsupported formulas retain readable TeX with a status message. Native source disclosure works without JavaScript; secure-context clipboard copying falls back to manual source selection on failure.

The image lightbox remains **official GLightbox v3.3.1**, unchanged and vendored locally. The wrapper preserves keyboard/touch navigation, focus restoration, reduced motion and escaped descriptions. Without JavaScript, image anchors still open originals and server-rendered Markdown remains readable. Static serving uses exact asset/font allowlists, without directory listings or plugin-source access. Proxy all of `/share/assets/` including `fonts/`; responses retain restrictive CSP, no-store, no-referrer and nosniff. Install the updated `requirements.txt` before reloading the plugin.

Regression suites: `test_errors.py` covers sanitized diagnostics and delivery failures, `test_webui.py` covers Markdown/math safety and static assets, and `node --test test_share.js` checks the lightbox wrapper, resource failures and clipboard fallback. The optional `test_browser.cjs` suite starts a disposable fixture through production HTTP routes and runs Chromium checks for desktop/mobile layouts, both themes, CSP/font loading, controls, clipboard, fullscreen, touch pinch, error recovery and no-JavaScript fallbacks. Its setup is documented in the WebUI guide. Physical-device and embedded-browser behavior still needs deployment-specific checking.

## Regression tests

From this plugin directory run `python3 -m unittest discover -v -p 'test_*.py'`, or isolate dependencies with `uv run --isolated --no-project --with aiohttp --with PyMuPDF --with markdown-it-py --with mdit-py-plugins --with Pillow python -m unittest discover -v -p 'test_*.py'`. The plugin repository intentionally has no CI workflows; run the suite and `ruff check .` locally before tagging a release. `test_proxy_protocol.py` reruns the HTTP contract on the enabled BaseSite listener and tests fragmented/coalesced v2 prefaces, LOCAL/IPv4/IPv6, direct HTTP on the same port, unchanged token authorization, malformed/unsupported/oversized/truncated inputs, timeouts, disconnect and shutdown cleanup, real-socket large-file/backpressure and Expect/upload persistence. Nonlocal TCP peer rejection and flow-control callback delegation are also checked with transport doubles; this is not a real FRP provider/TLS integration test. `test_http.py` uses real aiohttp TestServer/TestClient listeners plus raw TCP sockets for keepalive, chunked multipart and Expect ordering. It covers authorization/capability isolation, HEAD/ranges/conditionals, traversal, upload rejection/cleanup, byte limits and timeouts. Protocol tests normally stub PDF validation so they need aiohttp but not AstrBot/PyMuPDF. When fitz is available, a non-stubbed real HTTP test uploads valid one-page PDFs with 6 MiB and 12 MiB incompressible embedded payloads and rejects a valid-format PDF just over 30 MiB; limits are not inflated. `test_batch_processing.py` loads real processor logic with isolated AstrBot import doubles and AsyncMock model responses: 1/4/5/8/9-page batches, independent per-batch page/image contents, concurrency capped at three, page-ordered summary merging, summary-only and LaTeX-repair JSON parsing, original page numbering, disabled outputs, provider fallback, failure/cancellation of sibling batches, message truncation, and a real nine-page PDF extraction with simulated model calls. These are not live-provider quality or latency tests. `test_classes.py` checks fail-closed credentials, runtime dropdown options, subscription defaults/migration and cross-class processing/delivery with lightweight AstrBot doubles (not real platform/LLM integration). `test_package.py` verifies metadata/data-directory consistency, admin-only command registration, schema/default switch parity and state path safety without any optional dependency. Renderer assertions check local wrapper/template integration. The vendored JS/CSS and license were verified byte-for-byte against the upstream v3.3.1 release; the JS also passed `node --check`. These checks do not replace browser interaction testing.

## Group commands

Only an **AstrBot administrator** configured under **Config → Platform → General → Administrator IDs** can use any `/homework` command. Group owner/admin status on the messaging platform alone does not grant access. In the target group, send:

- `/homework subscribe`: register this group disabled/unassigned; dashboard class selection and explicit enable are required. Repeated calls preserve existing settings.
- `/homework unsubscribe`: unsubscribe this group.
- `/homework status`: check this group's subscription (administrator-only).

Use the configured wake prefix in place of `/` if you changed AstrBot's default. Run `/sid` to check the sender UID and group UMO, and `/help` to confirm the `homework` command group is registered. If `/homework subscribe` is still answered by AI, check **Extensions → Handlers → Command**: ensure the `homework` group and `subscribe` subcommand are enabled, have not been renamed, and are not in conflict with another plugin. Also confirm this plugin is enabled for the current session/profile. AstrBot saves the group's `unified_msg_origin` and sends proactive messages via `context.send_message`. File and image attachment support differs across platforms; turn off `send_pdf` / `send_homework_images` and use links for platforms that cannot deliver them.
