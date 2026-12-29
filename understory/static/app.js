"use strict";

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
  if (!response.ok) throw new Error(data.detail || "Сервер не принял запрос.");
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
        title.textContent = run.state === "failed" ? "Анализ прерван" : "Анализ отменён";
        info.textContent = run.error || "Можно запустить обработку снова.";
        byId("retry").hidden = false;
        break;
      }
      title.textContent = run.state === "queued" ? "Ожидаем модель" : "Разбираем переписку";
      info.textContent = "Готово чатов: " + run.done + " из " + run.total + ". Локальная Qwen читает каждый чат целиком.";
      progress.max = run.total;
      if (run.done) progress.value = run.done;
      else progress.removeAttribute("value");
      await pause(1000);
      if (turn !== generation) return;
      run = await request("/runs/" + encodeURIComponent(run.id));
    }
  } catch (error) {
    if (turn !== generation) return;
    title.textContent = "Не удалось получить результат";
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

if (byId("upload")) {
  let item;
  byId("file").onchange = event => {
    byId("file-label").textContent = event.target.files[0]?.name || "Или выберите файл";
  };
  const statuses = {
    service: "Служебные события", media: "Вложения без текста", duplicate: "Дубликаты",
    conflicting_chats: "Чаты с конфликтами", missing_reply: "Ссылки на отсутствующие сообщения",
  };
  action("preview", async () => {
    const file = byId("file").files[0];
    const text = byId("transcript").value;
    if (Boolean(file) === Boolean(text.trim())) throw new Error("Выберите один файл или вставьте текст.");
    if (file && file.size > 2097152) throw new Error("Файл больше 2 МиБ.");
    const body = new FormData();
    if (file) body.set("file", file);
    else body.set("text", text);
    item = await request("/imports", "POST", body);
    byId("transcript").value = byId("file").value = "";
    byId("upload").hidden = true;
    byId("confirm").hidden = false;
    window.scrollTo({top: 0});
    const p = item.preview;
    byId("counts").textContent = "Чатов: " + p.conversation_count + " · Сообщений: " + p.message_count;
    const warnings = byId("warnings");
    warnings.replaceChildren(...p.warnings.map(w => element("p", w)));
    for (const [code, n] of Object.entries(p.skipped)) warnings.append(element("p", (statuses[code] || code) + " — " + n));
    const roles = byId("roles");
    roles.replaceChildren();
    if (!p.participants.length) roles.append(element("p", "Роли клиента и оператора заданы в переписке. Подтвердите их запуском анализа."));
    for (const participant of p.participants) {
      const label = element("label", "Участник " + participant);
      label.append(element("small", p.samples[participant]));
      const select = document.createElement("select");
      select.name = participant;
      select.onchange = () => show(byId("upload-error"), "");
      select.append(new Option("Выберите роль", ""), new Option("Клиент", "customer"), new Option("Оператор", "agent"));
      label.append(select);
      roles.append(label);
    }
  }, "upload-error");
  action("start", async () => {
    const roles = {};
    for (const select of document.querySelectorAll("#roles select")) {
      if (!select.value) throw new Error("Укажите роль каждого участника.");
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
}

const editor = byId("editor");
if (editor) {
  const original = JSON.parse(byId("edit-input").textContent);
  const chats = structuredClone(original);
  const select = byId("edit-chat");
  const fields = byId("edit-fields");
  function render() {
    const chat = chats[Number(select.value)];
    fields.replaceChildren(...chat.map(message => {
      const label = element("label", "№" + message[0] + " · " + (message[1] === "customer" ? "Клиент" : "Оператор"));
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
  // Explicit source edits for the public finance example; neither changes any labels.
  action("remove-number", () => {
    select.value = "0";
    chats[0][0][2] = original[0][0][2].replace(", заявка [ORDER_1]", "");
    render();
    fields.querySelector("textarea").focus();
  });
  action("ask-time", () => {
    select.value = "0";
    chats[0][1][2] = "Добрый день! Подскажите, пожалуйста, время операции.";
    render();
    fields.querySelectorAll("textarea")[1].focus();
  });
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
for (const button of document.querySelectorAll("[data-reveal]")) {
  button.onclick = () => {
    const panel = byId(button.dataset.reveal);
    panel.open = !panel.open;
    if (panel.open) panel.scrollIntoView({block: "nearest"});
  };
}
if (byId("select-chat")) byId("select-chat").onchange = event => location.assign(event.target.value);

action("delete", async () => {
  if (confirm("Удалить эту загрузку и отчёт?")) {
    await request("/imports/" + byId("delete").dataset.id, "DELETE");
    location.replace("/");
  }
});
action("delete-all", async () => {
  if (confirm("Удалить все загрузки и отчёты этой сессии? Активные расчёты остановятся.")) {
    await request("/imports", "DELETE");
    location.replace("/upload");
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
const menu = byId("examples");
document.addEventListener("click", event => {
  if (!menu.contains(event.target)) menu.open = false;
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape") menu.open = false;
});
window.addEventListener("pageshow", event => {
  if (event.persisted && location.pathname.startsWith("/r/")) location.reload();
});
