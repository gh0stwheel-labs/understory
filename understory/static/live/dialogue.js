// A turn is committed only after all its questions succeed. No inference on history clicks.
const unresolved = new Set(["IGNORE", "UNSURE", "MULTIPLE"]);
const clean = text => text.replaceAll("<|", "＜|");
const turn = ({m, role, text}) => [m, role, clean(text)];

export function context(previous, message) {
  const cases = {};
  for (const row of previous) {
    if (!row.caseId) continue;
    const item = cases[row.caseId] ??= {opened:turn(row), ids:[], objects:[]};
    item.last = turn(row);
    if (row.object && !item.objects.includes(row.object)) item.objects.push(row.object);
  }
  return {current:turn(message), time:null, previous:previous.slice(-6).map(turn), reply_to:null, cases};
}

export function caseOptions(config, state) {
  const existing = Object.entries(state.cases).map(([id, c]) => [id, `Continue ${id}: ${c.opened[2]}`]);
  return existing.concat(config.cases);
}

function optionsFor(config, role, custom) {
  const options = config.actions[role].slice();
  const insert = options.findIndex(([id]) => id === "NONE");
  const extra = custom.filter(item => item.role === role).map(item => [item.id, clean(item.title)]);
  options.splice(insert, 0, ...extra);
  return options;
}

async function scoreAction(model, config, state, message, custom) {
  const options = optionsFor(config, message.role, custom);
  const input = {...state, selected_case:message.owner.choice};
  const action = await model.ask(input, config.action, options);
  const extra = custom.find(item => item.id === action.choice);
  const object = config.objects[action.choice] || (extra && clean(extra.title));
  return {action, object:message.caseId ? object : null};
}

export async function nextTurn(model, config, previous, custom, role, text, onAction) {
  const message = {m:previous.length + 1, role, text};
  const state = context(previous, message);
  const start = performance.now();
  const owner = await model.ask(state, config.case, caseOptions(config, state));
  const caseId = owner.choice === "NEW_CASE" ? "CASE_" + (Object.keys(state.cases).length + 1)
    : unresolved.has(owner.choice) ? null : owner.choice;
  const row = {...message, owner, caseId};
  if (owner.choice !== "IGNORE") {
    onAction();
    Object.assign(row, await scoreAction(model, config, state, row, custom));
  }
  return {...row, ms:performance.now() - start};
}

export async function rescore(model, config, turns, custom, title) {
  const row = turns.at(-1);
  const item = {role:row.role, id:"human_" + (custom.length + 1), title};
  const state = context(turns.slice(0, -1), row);
  const start = performance.now();
  const scores = await scoreAction(model, config, state, row, [...custom, item]);
  return {item, row:{...row, ...scores, added:item.id, ms:performance.now() - start}};
}
