import {Decision, supported, bytes, cached, filename, clearCache} from "./model.js";
import {nextTurn, rescore, context, caseOptions} from "./dialogue.js";

const $ = id => document.getElementById(id);
const ru = document.documentElement.lang === "ru";
const tr = (a,b) => ru ? a : b;
const config = JSON.parse($("live-config").textContent);
const turns = [], custom = [];
const draft = $("draft"), input = $("definition");
const fileInfo = filename + " · " + bytes.toLocaleString(ru ? "ru" : "en") + tr(" байта"," bytes");
$("hf").title = fileInfo;
let role = "customer", model, busy = false, loading;
const speaker = r => r === "agent" ? tr("Оператор","Agent") : tr("Клиент","Customer");
const names = {
  NEW_CASE:tr("Новое обращение","New case"),
  NONE:tr("Нет подходящего действия","No matching action"),
  UNSURE:tr("Недостаточно информации","Unclear"),
  IGNORE:tr("Пропустить","Ignore"),
  MULTIPLE:tr("Несколько вариантов","Multiple"),
  "customer.provide.order_id":tr("Сообщить номер заказа","Provide order ID"),
  "customer.request.status":tr("Узнать статус","Ask for status"),
  "customer.reminder.status":tr("Напомнить о запросе","Follow up on status"),
  "customer.request.topic":tr("Обратиться с вопросом","Start an enquiry"),
  "customer.request.cost":tr("Узнать стоимость","Ask for cost"),
  "customer.request.fee":tr("Узнать комиссию","Ask for fee"),
  "customer.provide.receipt":tr("Прислать чек","Provide receipt"),
  "agent.promise_update.status":tr("Пообещать ответ","Promise a status update"),
  "agent.update.status":tr("Сообщить статус","Update status"),
  "agent.provide.cost":tr("Назвать стоимость","Provide cost"),
  "agent.provide.fee":tr("Назвать комиссию","Provide fee"),
  "agent.request.order_id":tr("Запросить номер заказа","Request order ID"),
  "agent.request.receipt":tr("Запросить чек","Request receipt"),
  "agent.reject.receipt":tr("Отклонить чек","Reject receipt")
};
const nameOf = id => names[id] ?? custom.find(item => item.id === id)?.title ?? id;
const number = id => Number(id.slice(5));
const caseName = id => tr("Обращение ","Case ") + number(id);
const pct = new Intl.NumberFormat(ru ? "ru" : "en", {style:"percent",maximumFractionDigits:2});
function node(tag, cls, text) {
  const el = document.createElement(tag);
  el.className = cls;
  if (text != null) el.textContent = text;
  return el;
}
function error(text = "") {
  $("live-error").textContent = text;
  $("live-error").hidden = !text;
}
function updateControls() {
  $("send").disabled = !model || busy || !draft.value.trim();
  $("clear").disabled = busy;
  $("clear").hidden = !turns.length;
  for (const el of $("add-action").elements) el.disabled = busy;
  draft.readOnly = busy;
  for (const b of $("starter").querySelectorAll("button")) b.disabled = busy;
  $("roles").querySelectorAll("button").forEach(b => {
    b.disabled = busy;
    b.setAttribute("aria-pressed", b.dataset.role === role);
  });
}
async function cacheStatus() {
  const hit = await cached();
  $("forget").hidden = !hit;
  $("load").textContent = hit ? tr("Запустить","Start") : tr("Загрузить и запустить","Download and run");
  $("load").title = hit ? tr("Запустить из кеша","Start from cache") : fileInfo;
  $("load-state").textContent = "";
}
function progress(phase, count) {
  const bar = $("load-progress");
  bar.hidden = false;
  if (phase === "starting") {
    bar.removeAttribute("value");
    $("load-state").textContent = tr("Запуск модели…","Starting model…");
    return;
  }
  bar.value = count;
  const caption = phase === "download" ? tr("Загрузка","Downloading") : tr("Проверка файла","Verifying file");
  $("load-state").textContent = caption + " · " + Math.floor(count / bytes * 100) + "%";
}
async function launch(file) {
  if (loading || model) return;
  error();
  const candidate = new Decision();
  loading = new AbortController();
  const {signal} = loading;
  $("load").hidden = $("pick").hidden = $("forget").hidden = true;
  $("abort").hidden = false;
  let stage = "download";
  try {
    await candidate.load(file, signal, (phase, size) => {
      stage = phase;
      progress(phase, size);
    });
    signal.throwIfAborted();
    // Public first case from the native demo. No user input is used for warmup.
    const state = context([], {m:1,role:"customer",text:"Хочу арендовать автомобиль."});
    const check = await candidate.ask(state, config.case, caseOptions(config, state));
    if (check.choice !== "NEW_CASE") throw Error("check");
    signal.throwIfAborted();
    model = candidate;
    $("backend").hidden = false;
    $("backend").title = model.device.layers + tr(" слоёв на GPU"," layers on GPU");
    $("startup").hidden = true;
    draft.focus({preventScroll:true});
  } catch (e) {
    await candidate.dispose().catch(() => {});
    if (!signal.aborted) {
      if (e.message === "digest" || file && stage !== "starting")
        error(tr("Файл не прошёл проверку. Нужен ","File verification failed. Select ") + filename);
      else if (stage !== "starting")
        error(tr("Не удалось загрузить модель. Повторите или выберите файл ","Download failed. Retry or choose ") + filename);
      else error(tr("Модель не прошла проверку WebGPU. Освободите память и повторите в Chrome.",
                    "WebGPU model check failed. Free some memory and retry in Chrome."));
    }
  } finally {
    $("abort").hidden = $("load-progress").hidden = true;
    $("load").hidden = $("pick").hidden = false;
    await cacheStatus();
    loading = null;
    updateControls();
  }
}
$("load").onclick = () => launch();
$("pick").onclick = () => $("weights").click();
$("weights").onchange = e => {
  const file = e.target.files[0];
  e.target.value = "";
  if (file) launch(file);
};
$("abort").onclick = () => loading?.abort();
$("forget").onclick = async () => {
  try { await clearCache(); await cacheStatus(); }
  catch { error(tr("Не удалось очистить кеш.","Could not clear the cache.")); }
};

function scores(title, result, row, isCase) {
  const group = node("section","score-group");
  group.append(node("h3","",title));
  const more = node("details","more");
  const rest = result.ranked.slice(3).filter(x => x.id !== row.added);
  more.append(node("summary","",tr("Все варианты","All options") + " · " + result.ranked.length));
  result.ranked.forEach(({id,p}, index) => {
    let label = nameOf(id);
    if (isCase && id.startsWith("CASE_")) {
      const first = turns.find(t => t.caseId === id);
      label = caseName(id) + " · " + first.text;
    } else if (isCase && id === "NEW_CASE" && row.caseId && index === 0) {
      label += " №" + number(row.caseId);
    }
    const entry = node("div","score" + (index ? "" : " best"));
    const caption = node("span","",label);
    caption.title = label;
    if (id === row.added) caption.prepend(node("b","manual",tr("Новое","New")));
    const value = node("span","percent",p > 0 && p < .0001 ? "< " + pct.format(.0001) : pct.format(p));
    value.title = String(p);
    const bar = node("progress","");
    bar.max = 1;
    bar.value = p;
    bar.setAttribute("aria-label", label);
    entry.append(caption, value, bar);
    (index < 3 || id === row.added ? group : more).append(entry);
  });
  if (rest.length) group.append(more);
  return group;
}

function editor(open) {
  $("new-action").hidden = !open;
  $("add").hidden = open;
  if (open) {
    $("definition-label").textContent = tr("Новое действие","New action") + " · " + speaker(turns.at(-1).role);
    input.focus();
  } else {
    input.value = "";
    input.setCustomValidity("");
  }
}
function select(index) {
  const row = turns[index];
  for (const [i, b] of [...$("turns").children].entries()) b.setAttribute("aria-pressed", i === index);
  $("elapsed").textContent = row ? (row.added ? tr("Действие · ","Action · ") : "") + Math.round(row.ms) + tr(" мс"," ms") : "";
  $("response-title").textContent = tr("Вероятности","Probabilities") + (row ? " · №" + row.m : "");
  document.querySelector(".response").scrollTop = 0;
  editor(false);
  $("add-action").hidden = !row?.action || index !== turns.length - 1;
  if (!row) return $("results").replaceChildren();
  $("results").replaceChildren(scores(tr("Обращение","Case"), row.owner, row, true));
  if (row.action) $("results").append(scores(tr("Действие","Action"), row.action, row, false));
  if (!row.caseId) $("results").append(node("p","fine",tr("Модель не привязала реплику к обращению.","No case assigned to this message.")));
}
function append(row) {
  const button = node("button","live-turn " + row.role);
  const meta = node("span","turn-meta","№" + row.m + " · " + speaker(row.role));
  if (row.caseId) meta.append(node("span","case-pill t"+(number(row.caseId)-1)%6,caseName(row.caseId)));
  button.append(meta, node("span","utterance",row.text));
  button.onclick = () => { if (!busy) select(row.m - 1); };
  $("starter").hidden = true;
  $("turns").append(button);
  select(turns.length - 1);
  $("messages").scrollTop = $("messages").scrollHeight;
}
async function run(label, fn) {
  if (!model || busy) return;
  error();
  busy = true;
  updateControls();
  $("activity").hidden = false;
  $("activity").textContent = label;
  try {
    await fn();
  } catch (e) {
    if (e.message === "length") error(tr("Вопрос не помещается в 4 096 токенов. Сократите текст или начните заново.",
                                         "The question exceeds the 4,096 token context. Shorten the message or start over."));
    else if (e.message === "labels") error(tr("Проверьте варианты. Доступно до 256 меток.","Check the options. Up to 256 labels are supported."));
    else {
      await model.dispose().catch(() => {});
      model = null;
      $("startup").hidden = false;
      $("backend").hidden = true;
      error(tr("Не удалось получить полное распределение. Запустите модель снова. Сообщения сохранены на странице.",
               "Could not get a complete distribution. Restart the model. Your conversation is still on this page."));
    }
  } finally {
    busy = false;
    $("activity").hidden = true;
    updateControls();
  }
}
$("roles").onclick = e => {
  const target = e.target.closest("button");
  if (target && !busy) { role = target.dataset.role; updateControls(); draft.focus(); }
};
draft.oninput = updateControls;
draft.onkeydown = event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!$("send").disabled) $("compose").requestSubmit();
  }
};
$("starter").onclick = event => {
  if (event.target.tagName !== "BUTTON" || busy) return;
  role = "customer";
  draft.value = event.target.textContent;
  updateControls();
  draft.focus();
};
const actionStatus = tr("Оцениваем действия…","Scoring actions…");
$("compose").onsubmit = event => {
  event.preventDefault();
  if (!draft.value.trim()) return;
  run(tr("Определяем обращение…","Identifying case…"), async () => {
    const row = await nextTurn(model, config, turns, custom, role, draft.value, () => {
      $("activity").textContent = actionStatus;
    });
    turns.push(row);
    append(row);
    draft.value = "";
    role = role === "customer" ? "agent" : "customer";
    draft.focus({preventScroll:true});
  });
};
$("add").onclick = () => editor(true);
$("dismiss").onclick = () => editor(false);
$("add-action").onsubmit = event => {
  event.preventDefault();
  const title = input.value.trim();
  const actor = turns.at(-1).role;
  const existing = config.actions[actor].map(([id]) => nameOf(id)).concat(
    custom.filter(item => item.role === actor).map(item => item.title));
  if (!title || existing.some(name => name.toLowerCase() === title.toLowerCase())) {
    input.setCustomValidity(tr("Укажите новое название","Use a new name"));
    input.reportValidity();
    return;
  }
  run(actionStatus, async () => {
    const result = await rescore(model, config, turns, custom, title);
    custom.push(result.item);
    turns[turns.length - 1] = result.row;
    select(turns.length - 1);
  });
};
input.oninput = () => input.setCustomValidity("");
$("clear").onclick = () => {
  if (busy) return;
  turns.length = custom.length = 0;
  $("turns").replaceChildren();
  $("starter").hidden = false;
  draft.value = "";
  role = "customer";
  error();
  select(-1);
  updateControls();
  draft.focus();
};
window.addEventListener("pagehide", e => {
  if (!e.persisted) { loading?.abort(); model?.dispose(); }
});
// The HTML can be visible before the browser finishes loading this module.
updateControls();
if (await supported().catch(() => false)) {
  await cacheStatus();
  $("load").disabled = false;
  $("pick").hidden = false;
} else {
  $("load").hidden = true;
  $("load-state").textContent = tr("Для чата нужен WebGPU и JSPI. Откройте в Chrome по HTTPS или на localhost.",
                                    "Chat needs WebGPU and JSPI. Open in Chrome over HTTPS or localhost.");
}
