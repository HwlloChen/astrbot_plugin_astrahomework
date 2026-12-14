const bridge = window.AstrBotPluginView ?? window.AstrBotPluginPage;
const $ = (id) => document.getElementById(id),
  dialog = document.querySelector("dialog");
const states = {
  queued: "排队中",
  processing: "处理中",
  completed: "已完成",
  failed: "失败",
};
const switches = {
  enabled: "启用订阅",
  ai_query: "允许群内 AI 查询本群历史作业",
  homework: "提取作业",
  summary: "生成总结",
  send_homework_text: "作业文字",
  send_homework_images: "作业图片附件",
  send_homework_link: "白板全页预览链接",
  send_summary: "发送总结",
  send_pdf: "PDF 附件",
  send_pdf_link: "PDF 链接",
};
let statsMode = false,
  scope = "",
  groupMode = false,
  page = 1,
  sequence = 0,
  timer,
  saving = false;
function add(parent, tag, text) {
  const el = document.createElement(tag);
  el.textContent = text ?? "";
  parent.append(el);
  return el;
}
for (const [key, title] of Object.entries(states))
  $("status").add(new Option(title, key));
function close() {
  if (!saving) dialog.close();
}
$("close").onclick = close;
dialog.oncancel = (e) => {
  if (saving) e.preventDefault();
};
function open(title) {
  $("title").textContent = title;
  $("error").textContent = "";
  $("detail").replaceChildren();
  dialog.showModal();
  dialog.scrollTop = 0;
  return $("detail");
}
function action(root, title, payload, warning) {
  const button = add(root, "button", title);
  button.className = title === "删除任务" ? "danger" : "primary";
  button.onclick = async () => {
    if (saving) return;
    if (warning) {
      add(root, "p", warning);
      warning = null;
      button.textContent = "确认" + title;
      root.append(button);
      button.focus();
      return;
    }
    saving = button.disabled = true;
    try {
      const result = await bridge.apiPost("change", payload());
      if (!result.ok) throw Error(result.message || "保存失败");
      dialog.close();
      await load("已更新");
    } catch (e) {
      $("error").textContent = e.message;
    } finally {
      saving = button.disabled = false;
    }
  };
}
function edit(g, classes) {
  const root = open(g.group_name || g.umo);
  add(root, "p", g.umo);
  const select = add(add(root, "label", "分配班级"), "select");
  select.add(new Option("未分配", ""));
  for (const name of classes) select.add(new Option(name, name));
  select.value = g.class_name || "";
  const fields = {};
  for (const [key, title] of Object.entries(switches)) {
    const input = add(add(root, "label", title), "input");
    input.type = "checkbox";
    input.checked = g[key] === true;
    fields[key] = input;
  }
  action(root, "保存订阅", () => ({
    action: "group",
    umo: g.umo,
    class_name: select.value,
    ...Object.fromEntries(
      Object.entries(fields).map(([k, v]) => [k, v.checked]),
    ),
  }));
}
async function inspect(t) {
  const root = open(t.name),
    pending = add(root, "p", "正在加载…");
  try {
    const d = await bridge.apiGet("overview", { id: t.id });
    if (!pending.isConnected) return;
    pending.textContent = t.id;
    add(
      root,
      "p",
      [
        t.class_name,
        states[t.status],
        d.finished_at?.replace("T", " "),
        d.duration != null ? d.duration + " 秒" : null,
        t.links + " 个分享链接",
      ]
        .filter(Boolean)
        .join(" / "),
    );
    action(
      root,
      "删除任务",
      () => ({ action: "delete", id: t.id }),
      "将停止该任务并永久删除原 PDF、图片、分析结果、分享链接和访问统计。已发送的群消息无法撤回。",
    );
    if (d.error) add(root, "p", d.error);
    for (const x of d.delivery_error_details || [])
      add(root, "p", x.umo + " · " + x.error);
    if (d.summary_fallback)
      add(root, "p", "总结合并失败，已按页序保留分批笔记。");
    for (const x of d.result?.homework_pages || [])
      add(root, "p", "第 " + x.page + " 页\n" + x.content);
    if (d.result?.summary) add(root, "p", d.result.summary);
    if (t.status === "failed")
      action(
        root,
        "重试任务",
        () => ({ action: "retry", id: t.id }),
        "将重新分析原 PDF，并按当前订阅向班级群推送结果。",
      );
    if (t.links)
      action(
        root,
        "撤销分享",
        () => ({ action: "revoke", id: t.id }),
        "此任务的全部分享链接将永久失效。",
      );
  } catch (e) {
    pending.textContent = e.message;
  }
}
async function load(message = "") {
  const token = ++sequence;
  clearTimeout(timer);
  try {
    const data = await bridge.apiGet("overview", {
      page,
      days: statsMode ? Number($("days").value) : 0,
      q: statsMode ? "" : $("q").value,
      status: statsMode ? "" : $("status").value,
      class_name: statsMode ? scope : $("className").value,
    });
    if (token !== sequence) return;
    page = data.page;
    const filter = $("className"),
      chosen = filter.value;
    filter.replaceChildren(new Option("全部班级", ""));
    for (const name of data.classes) filter.add(new Option(name, name));
    if (data.classes.includes(chosen)) filter.value = chosen;
    $("metrics").replaceChildren();
    for (const [k, title] of Object.entries(states)) {
      const box = add($("metrics"), "div", title);
      add(box, "strong", String(data.counts[k]).padStart(2, "0"));
    }
    if (statsMode) {
      const { dates, classes } = data.stats;
      const entries = Object.entries(classes);
      const totals = dates.map((_, i) =>
        entries.reduce((sum, [, values]) => sum + values[i], 0),
      );
      $("scope").textContent = scope || "全部班级";
      $("back").hidden = !scope;
      draw(
        dates,
        scope
          ? Object.hasOwn(classes, scope)
            ? classes[scope]
            : dates.map(() => 0)
          : totals,
      );
      $("breakdown").textContent = scope ? "本班作业" : "各班打开次数";
      $("note").textContent = message;
      if (!scope) {
        $("rows").replaceChildren();
        if (!entries.length) $("note").textContent = "暂无班级";
        for (const [name, values] of entries) {
          const row = add($("rows"), "div");
          row.className = "row";
          add(row, "b", name);
          add(row, "span", values.reduce((x, y) => x + y, 0) + " 次");
          add(row, "button", "查看班级 ↗").onclick = () => {
            location.hash = "class/" + encodeURIComponent(name);
          };
        }
        return;
      }
    }
    const list = groupMode ? data.groups : data.items;
    $("rows").replaceChildren();
    $("note").textContent = list.length
      ? message
      : groupMode
        ? "暂无群订阅，请在班级群发送 /homework subscribe。"
        : "没有符合条件的任务。";
    for (const t of list) {
      const row = add($("rows"), "div");
      row.className = "row";
      const name = add(row, "div");
      add(name, "b", groupMode ? t.group_name || t.umo : t.name);
      add(
        name,
        "small",
        groupMode
          ? t.umo
          : [t.class_name, (t.uploaded_at || t.modified)?.replace("T", " ")]
              .filter(Boolean)
              .join(" / "),
      );
      const state = add(
        row,
        "span",
        groupMode
          ? (t.class_name || "未分配") + " / " + (t.enabled ? "已启用" : "停用")
          : states[t.status],
      );
      if (statsMode) add(state, "small", t.opens + " 次打开");
      if (t.total_pages)
        add(state, "small", t.processed_pages + " / " + t.total_pages + " 页");
      if (t.errors) add(state, "small", t.errors + " 个群推送失败");
      if (t.summary_fallback) add(state, "small", "已使用分批总结");
      add(row, "button", groupMode ? "编辑" : "详情 ↗").onclick = () =>
        groupMode ? edit(t, data.classes) : inspect(t);
    }
    $("count").textContent = "共 " + data.total + " 条 / 第 " + page + " 页";
    $("prev").disabled = page <= 1;
    $("next").disabled = page * 15 >= data.total;
    if (!statsMode && data.counts.queued + data.counts.processing > 0)
      timer = setTimeout(() => load(), 4000);
  } catch (e) {
    if (token === sequence)
      $("note").textContent = "加载失败，请刷新重试。" + e.message;
  }
}
function draw(dates, values) {
  const root = $("chart");
  root.replaceChildren();
  const total = values.reduce((a, b) => a + b, 0),
    max = Math.max(...values);
  add(root, "small", "// DAILY VIEWS");
  add(root, "h2", total + " 次打开");
  const tip = add(root, "output", "");
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  root.append(svg);
  const w = Math.max(
      220,
      root.clientWidth - 2 * parseFloat(getComputedStyle(root).paddingLeft),
    ),
    h = 164,
    top = Math.ceil(Math.max(2, max) / 2) * 2;
  svg.setAttribute("viewBox", "0 0 " + w + " 205");
  svg.setAttribute("aria-hidden", "true");
  function mark(tag, attrs, label = "") {
    const el = document.createElementNS(svg.namespaceURI, tag);
    for (const [key, val] of Object.entries(attrs)) el.setAttribute(key, val);
    el.textContent = label;
    svg.append(el);
    return el;
  }
  const x = (i) => 34 + (i * (w - 61)) / (dates.length - 1),
    y = (n) => h - (146 * n) / top;
  for (const n of [0, top / 2, top]) {
    mark("line", {
      x1: 34,
      x2: w - 27,
      y1: y(n),
      y2: y(n),
      stroke: "var(--line)",
    });
    mark("text", { x: 29, y: y(n) + 4, "text-anchor": "end" }, n);
  }
  for (const i of [0, Math.floor(dates.length / 2), dates.length - 1])
    mark(
      "text",
      { x: x(i), y: 190, "text-anchor": "middle" },
      dates[i].slice(5),
    );
  mark("polyline", {
    points: values.map((v, i) => x(i) + "," + y(v)).join(" "),
    stroke: "currentColor",
    "stroke-width": 2,
    fill: "none",
  });
  if (values.length <= 30)
    values.forEach((v, i) =>
      mark("circle", { cx: x(i), cy: y(v), r: 3, fill: "currentColor" }),
    );
  const dot = mark("circle", {
    r: 6,
    fill: "var(--yellow)",
    stroke: "#191919",
    "stroke-width": 2,
  });
  const range = add(root, "input");
  range.type = "range";
  range.min = 0;
  range.max = dates.length - 1;
  range.value = range.max;
  range.setAttribute("aria-label", "查看每日打开次数");
  range.oninput = () => {
    const i = Number(range.value);
    dot.setAttribute("cx", x(i));
    dot.setAttribute("cy", y(values[i]));
    tip.textContent = dates[i] + " / " + values[i] + " 次";
    range.setAttribute("aria-valuetext", tip.textContent);
  };
  range.oninput();
  svg.onpointermove = svg.onclick = (e) => {
    const rect = svg.getBoundingClientRect();
    range.value = Math.round(
      ((((e.clientX - rect.left) * w) / rect.width - 34) / (w - 61)) *
        (dates.length - 1),
    );
    range.oninput();
  };
  add(root, "small", "按作业详情页打开次数统计，刷新会重复计数。");
}
function route() {
  const hash = location.hash.slice(1);
  groupMode = hash === "groups";
  statsMode = hash === "stats" || hash.startsWith("class/");
  scope = "";
  if (hash.startsWith("class/"))
    try {
      scope = decodeURIComponent(hash.slice(6));
    } catch {}
  page = 1;
  for (const id of ["tasks", "groups", "stats"])
    $(id).setAttribute(
      "aria-pressed",
      id === (statsMode ? "stats" : groupMode ? "groups" : "tasks"),
    );
  $("analytics").hidden = !statsMode;
  $("metrics").hidden = statsMode;
  $("filters").hidden = groupMode || statsMode;
  document.querySelector("footer").hidden = groupMode || (statsMode && !scope);
  $("rows").replaceChildren();
  $("chart").replaceChildren();
  $("note").textContent = "正在加载…";
  load();
}
for (const id of ["tasks", "groups", "stats"])
  $(id).onclick = () => {
    location.hash = id;
  };
$("back").onclick = () => {
  location.hash = "stats";
};
$("days").onchange = () => load();
window.addEventListener("hashchange", route);
$("filters").onsubmit = (e) => {
  e.preventDefault();
  page = 1;
  load();
};
for (const id of ["status", "className"])
  $(id).onchange = () => {
    page = 1;
    load();
  };
$("prev").onclick = () => {
  page--;
  load();
};
$("next").onclick = () => {
  page++;
  load();
};
$("refresh").onclick = () => load();
try {
  await bridge.ready();
  route();
} catch {
  $("note").textContent = "请从 AstrBot 的扩展功能打开白板作业管理。";
}
