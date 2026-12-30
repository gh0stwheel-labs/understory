"use strict";

const t = (ru, en) => document.documentElement.lang === "en" ? en : ru;
const byId = id => document.getElementById(id);
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const show = (node, text) => {
  node.hidden = !text;
  node.textContent = text;
};
function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}
function action(id, fn, errorId = "notice") {
  const node = byId(id);
  if (!node) return;
  node.onclick = async () => {
    if (node.disabled) return;
    node.disabled = true;
    show(byId(errorId), "");
    try {
      await fn();
    } catch (error) {
      show(byId(errorId), error.message);
    } finally {
      node.disabled = false;
    }
  };
}
async function request(path, method = "GET", body) {
  const headers = {};
  if (method !== "GET") {
    const session = await request("/session");
    headers["X-CSRF-Token"] = session.csrf;
  }
  if (body && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  const response = await fetch(path, {method, body, headers, cache: "no-store"});
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || t("Сервер не принял запрос.", "The server rejected the request."));
  return data;
}

const modal = byId("progress");
let current = null;
let generation = 0;
async function track(run) {
  current = run;
  const turn = ++generation;
  const progress = modal.querySelector("progress");
  if (!modal.open) modal.showModal();
  byId("retry").hidden = byId("stop").hidden = true;
  byId("cancel").hidden = progress.hidden = false;
  const title = byId("progress-title"), info = byId("progress-detail");
  try {
    while (turn === generation) {
      if (["ready", "partial"].includes(run.state)) {
        location.assign("/r/" + encodeURIComponent(run.id));
        return;
      }
      if (["failed", "cancelled"].includes(run.state)) {
        title.textContent = run.state === "failed" ? t("Анализ прерван", "Analysis stopped") : t("Анализ отменён", "Analysis cancelled");
        info.textContent = run.error || t("Можно запустить обработку снова.", "You can try again.");
        byId("retry").hidden = false;
        break;
      }
      title.textContent = run.state === "queued" ? t("Ожидаем модель", "Waiting for the model") : t("Анализируем чаты", "Analysing chats");
      info.textContent = t("Готово чатов · ", "Chats processed · ") + run.done + t(" из ", " of ") + run.total + ".";
      progress.max = run.total;
      if (run.done) progress.value = run.done;
      else progress.removeAttribute("value");
      await pause(1000);
      if (turn !== generation) return;
      run = await request("/runs/" + encodeURIComponent(run.id));
    }
  } catch (error) {
    if (turn !== generation) return;
    title.textContent = t("Не удалось получить результат", "Could not retrieve results");
    info.textContent = error.message;
  }
  if (turn === generation) {
    byId("stop").hidden = false;
    byId("cancel").hidden = progress.hidden = true;
  }
}
modal.oncancel = event => { if (byId("stop").hidden) event.preventDefault(); };
action("cancel", async () => track(await request("/runs/" + current.id + "/cancel", "POST")), "progress-detail");
action("retry", async () => track(await request("/runs/" + current.id + "/retry", "POST")), "progress-detail");
action("stop", () => modal.close());

function bindUpload(item) {
  byId("file").onchange = event => {
    byId("file-label").textContent = event.target.files[0]?.name || t("Или выберите файл", "Or choose a file");
  };
  const statuses = {
    service: t("Служебные события", "Service events"), media: t("Вложения без текста", "Attachments without text"), duplicate: t("Дубликаты", "Duplicates"),
    conflicting_chats: t("Чаты с конфликтами", "Chats with conflicting IDs"), missing_reply: t("Ссылки на отсутствующие сообщения", "Links to missing messages"),
  };
  action("preview", async () => {
    const file = byId("file").files[0];
    const text = byId("transcript").value;
    if (Boolean(file) === Boolean(text.trim())) throw new Error(t("Выберите один файл или вставьте текст.", "Choose one file or paste text."));
    if (file && file.size > 2097152) throw new Error(t("Файл больше 2 МиБ.", "File exceeds 2 MiB."));
    const body = new FormData();
    if (file) body.set("file", file);
    else body.set("text", text);
    item = await request("/imports", "POST", body);
    byId("transcript").value = byId("file").value = "";
    renderPreview();
    window.scrollTo({top: 0});
  }, "upload-error");
  function renderPreview() {
    byId("upload").hidden = true;
    byId("confirm").hidden = false;
    const p = item.preview;
    byId("counts").textContent = t("Чаты · ", "Chats · ") + p.conversation_count + t(" · Сообщения · ", " · Messages · ") + p.message_count;
    const warnings = byId("warnings");
    warnings.replaceChildren(...t(p.warnings, item.warnings_en).map(w => element("p", w)));
    for (const [code, n] of Object.entries(p.skipped)) warnings.append(element("p", (statuses[code] || code) + " — " + n));
    const roles = byId("roles");
    roles.replaceChildren();
    if (!p.participants.length) roles.append(element("p", t("Роли клиента и оператора уже заданы. Подтвердите их запуском анализа.", "The chats already include customer and agent roles. Start analysis to confirm.")));
    for (const participant of p.participants) {
      const label = element("label", t("Участник ", "Participant ") + participant);
      label.append(element("small", p.samples[participant]));
      const select = document.createElement("select");
      select.name = participant;
      select.onchange = () => show(byId("upload-error"), "");
      select.append(new Option(t("Выберите роль", "Choose a role"), ""), new Option(t("Клиент", "Customer"), "customer"), new Option(t("Оператор", "Agent"), "agent"));
      label.append(select);
      roles.append(label);
    }
  }
  if (item) renderPreview();
  action("start", async () => {
    const roles = {};
    for (const select of document.querySelectorAll("#roles select")) {
      if (!select.value) throw new Error(t("Укажите роль каждого участника.", "Choose a role for each participant."));
      roles[select.name] = select.value;
    }
    const as_of = byId("cutoff").value.trim() || null;
    const complete_window = byId("complete").checked;
    await track(await request("/imports/" + item.id + "/runs", "POST", {roles, as_of, complete_window}));
  }, "upload-error");
  action("discard", async () => {
    await request("/imports/" + item.id, "DELETE");
    location.reload();
  }, "upload-error");
  action("delete-all", async () => {
    if (confirm(t("Удалить все загрузки и отчёты этой сессии? Активные расчёты остановятся.", "Delete all uploads and reports in this session? Any active analyses will stop."))) {
      await request("/imports", "DELETE");
      location.replace("/upload");
    }
  });

  // Keep drafts and file handles in the tab. A language change never uploads the draft.
  const switcher = document.querySelector(".language a:not([aria-current])");
  switcher.onclick = async event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    if (document.querySelector("main button:disabled") || document.body.inert) return;
    document.body.inert = true;
    try {
      const response = await fetch(switcher.href);
      if (!response.ok) throw new Error(t("Не удалось сменить язык", "Could not change language"));
      const next = new DOMParser().parseFromString(await response.text(), "text/html");
      const selected = [...document.querySelectorAll("#roles select")].map(s => s.value);
      const file = byId("file");
      next.getElementById("transcript").value = byId("transcript").value;
      next.getElementById("cutoff").value = byId("cutoff").value;
      next.getElementById("complete").checked = byId("complete").checked;
      next.querySelector("#confirm details").open = document.querySelector("#confirm details").open;
      if (file.files.length) {
        file.setAttribute("aria-label",next.getElementById("file").getAttribute("aria-label"));
        next.getElementById("file").replaceWith(file);
        next.getElementById("file-label").textContent = file.files[0].name;
      }
      document.documentElement.lang = next.documentElement.lang;
      document.title = next.title;
      for (const selector of ["header", "main"]) {
        document.querySelector(selector).replaceWith(next.querySelector(selector));
      }
      for (const id of ["progress-title","cancel","retry","stop"]) byId(id).textContent = next.getElementById(id).textContent;
      modal.querySelector("progress").ariaLabel = next.querySelector("progress").ariaLabel;
      history.replaceState(null, "", response.url);
      bindUpload(item);
      document.querySelectorAll("#roles select").forEach((s,i) => s.value = selected[i]);
    } catch (error) {
      show(byId("upload-error"),error.message);
    } finally {
      document.body.inert = false;
    }
  };
}

if (byId("upload")) bindUpload();

const editor = byId("editor");
if (editor) {
  const original = JSON.parse(byId("edit-input").textContent);
  const chats = structuredClone(original);
  const select = byId("edit-chat");
  const fields = byId("edit-fields");
  function render() {
    const chat = chats[Number(select.value)];
    fields.replaceChildren(...chat.map(message => {
      const label = element("label", "№" + message[0] + " · " + (message[1] === "customer" ? t("Клиент", "Customer") : t("Оператор", "Agent")));
      const text = document.createElement("textarea");
      text.value = message[2];
      text.rows = 2;
      text.spellcheck = false;
      text.autocomplete = "off";
      text.oninput = () => { message[2] = text.value; };
      label.append(text);
      return label;
    }));
    fields.scrollTop = 0;
  }
  select.onchange = render;
  action("edit-open", () => { render(); editor.showModal(); });
  action("rerun", async () => {
    const changes = chats.flatMap((rows, chat) => rows.flatMap(([m, , text], i) =>
      text === original[chat][i][2] ? [] : [{chat, m, text}]));
    const run = await request(editor.dataset.endpoint, "POST", {changes});
    editor.close();
    await track(run);
  }, "edit-error");
}
for (const button of document.querySelectorAll("[data-close]")) {
  button.onclick = () => button.closest("dialog").close();
}
const recording = byId("recording");
if (recording && typeof recording.showModal === "function") {
  const template = recording.querySelector("template");
  function syncRecording() {
    if (location.hash !== "#walkthrough") return recording.close();
    if (recording.open) return;
    if (!recording.querySelector("img")) template.after(template.content.cloneNode(true));
    recording.showModal();
  }
  recording.addEventListener("close", () => {
    if (recording.open) return;
    recording.querySelector("img")?.parentElement.remove();
    if (location.hash === "#walkthrough") history.replaceState(null, "", location.pathname + location.search);
  });
  window.addEventListener("hashchange", syncRecording);
  const watch = byId("watch-upload");
  watch.href = "#walkthrough";
  watch.setAttribute("aria-haspopup", "dialog");
  watch.addEventListener("click", event => {
    if (location.hash !== "#walkthrough") return;
    event.preventDefault();
    syncRecording();
  });
  syncRecording();
}
if (byId("select-chat")) byId("select-chat").onchange = event => location.assign(event.target.value);

action("delete", async () => {
  if (confirm(t("Удалить эту загрузку и отчёт?", "Delete this upload and its report?"))) {
    await request("/imports/" + byId("delete").dataset.id, "DELETE");
    location.replace("/");
  }
});
const mini = byId("mini");
if (mini) {
  const init_data = new URLSearchParams(location.hash.slice(1)).get("tgWebAppData") || "";
  history.replaceState(null, "", location.pathname);
  request("/session/telegram", "POST", {init_data})
    .then(() => location.replace("/r/" + encodeURIComponent(mini.dataset.run)))
    .catch(error => { mini.querySelector("p").textContent = error.message; });
}
document.addEventListener("click", event => {
  const menu = byId("examples");
  if (menu && !menu.contains(event.target)) menu.open = false;
  const language = event.target.closest(".language a");
  if (language && !event.defaultPrevented) {
    if (language.hasAttribute("aria-current")) event.preventDefault();
    else language.hash = location.hash;
  }
});
document.addEventListener("keydown", event => {
  const menu = byId("examples");
  if (menu && event.key === "Escape") menu.open = false;
});
window.addEventListener("pageshow", event => {
  if (event.persisted) location.reload();
});


if (byId("lookup")) {
  const lookup = byId("lookup"), dataset = byId("dataset");
  function filter() {
    let found = false;
    const query = lookup.value.trim().toLowerCase();
    const matches = node => node.textContent.toLowerCase().includes(query);
    for (const item of document.querySelectorAll(".entity")) {
      const process = matches(item.querySelector("summary .term"));
      for (const src of item.querySelectorAll("[data-source]")) {
        src.hidden = Boolean(dataset.value) && src.dataset.source !== dataset.value;
      }
      const maps = [...item.querySelectorAll(".maps a:not([hidden])")];
      const total = maps.reduce((n, link) => n + Number(link.dataset.size), 0);
      let actions = 0;
      for (const relation of item.querySelectorAll(".relation")) {
        const match = process || matches(relation.querySelector(".term")) || matches(relation.querySelector(".actor"));
        relation.hidden = !match || !relation.querySelector("a:not([hidden])");
        if (!relation.hidden) actions++;
      }
      item.hidden = !maps.length || !(process || actions);
      if (item.hidden) continue;
      found = true;
      item.querySelector(".relation-count").textContent =
        t("Обращения · ", "Cases · ") + total + t("　Действия · ", "　Actions · ") + actions;
      item.open = Boolean(query || dataset.value);
    }
    byId("nothing").hidden = found;
  }
  lookup.oninput = dataset.onchange = filter;
  filter();
}
