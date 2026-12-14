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
let groupMode = false,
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
  button.className = "primary";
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
      q: $("q").value,
      status: $("status").value,
      class_name: $("className").value,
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
    if (data.counts.queued + data.counts.processing > 0)
      timer = setTimeout(() => load(), 4000);
  } catch (e) {
    if (token === sequence)
      $("note").textContent = "加载失败，请刷新重试。" + e.message;
  }
}
function switchMode(groups) {
  groupMode = groups;
  $("groups").setAttribute("aria-pressed", groups);
  $("tasks").setAttribute("aria-pressed", !groups);
  $("filters").hidden = document.querySelector("footer").hidden = groups;
  $("rows").replaceChildren();
  load();
}
$("groups").onclick = () => switchMode(true);
$("tasks").onclick = () => switchMode(false);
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
  await load();
} catch {
  $("note").textContent = "请从 AstrBot 的扩展功能打开白板作业管理。";
}
