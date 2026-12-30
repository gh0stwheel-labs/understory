"use strict";

(() => {
  const {cases, members, activities, routes, skipped, findings, focus, general} = JSON.parse(byId("data").textContent);
  const chats = JSON.parse(byId("edit-input").textContent);
  const process = byId("process-title").textContent;
  const role = who => who === "agent" ? t("Оператор", "Agent") : t("Клиент", "Customer");
  const inflect = new Intl.PluralRules(document.documentElement.lang);
  const count = n => n + " " + ({one: t("обращение", "case"), few: t("обращения", "cases"), many: t("обращений", "cases"), other: "cases"})[inflect.select(n)];
  const part = (tag, cls, text = "") => {
    const el = element(tag, text);
    el.className = cls;
    return el;
  };
  const button = (cls, text, click) => {
    const el = part("button", cls, text);
    el.onclick = click;
    return el;
  };
  const icon = name => {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    const use = document.createElementNS(ns, "use");
    svg.classList.add("icon");
    svg.setAttribute("aria-hidden", "true");
    use.setAttribute("href", "/static/icons.svg#" + name);
    svg.append(use);
    return svg;
  };
  const group = (ids, field) => {
    const groups = new Map();
    for (const i of ids) {
      const k = cases[i][field];
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(i);
    }
    return [...groups].sort((a,b) => b[1].length - a[1].length);
  };
  const drawer = byId("drawer"), content = byId("content");
  const stack = [];
  function panel(title, crumb, render) {
    if (!drawer.open) stack.length = 0;
    else {
      stack.push({children: [...content.children], top: drawer.scrollTop,
        focus: document.activeElement, crumb: byId("crumb").textContent});
    }
    byId("return").hidden = !stack.length;
    byId("crumb").textContent = crumb;
    const h = element("h2", title);
    h.id = "detail-title";
    h.tabIndex = -1;
    content.replaceChildren(h);
    render();
    if (!drawer.open) drawer.showModal();
    drawer.scrollTop = 0;
    h.focus({preventScroll:true});
  }
  byId("return").onclick = () => {
    const previous = stack.pop();
    content.replaceChildren(...previous.children);
    byId("return").hidden = !stack.length;
    byId("crumb").textContent = previous.crumb;
    previous.focus.focus({preventScroll:true});
    drawer.scrollTop = previous.top;
  };
  drawer.onclose = () => {
    // A queued close event can arrive after the next step was opened.
    if (drawer.open) return;
    stack.length = 0;
    content.replaceChildren();
  };
  drawer.onclick = e => {
    if (e.target === drawer && e.clientX < drawer.getBoundingClientRect().left) drawer.close();
  };

  // Python offsets index Unicode code points, not UTF-16 code units.
  function excerpt(text, spans) {
    const chars = Array.from(text);
    const body = part("div", "body-text");
    let end = 0;
    for (const [a,b] of spans) {
      if (b <= end) continue;
      if (a > end) body.append(chars.slice(end,a).join(""));
      body.append(element("mark", chars.slice(Math.max(a,end),b).join("")));
      end = b;
    }
    body.append(chars.slice(end).join(""));
    return body;
  }
  function transcript(i, positions, full = false, fragments) {
    const c = cases[i], chat = chats[c.chat];
    const steps = new Map(c.steps.map(s => [s.m, s]));
    const selected = new Set(positions);
    const membership = new Set(c.positions);
    let target;
    panel(full ? t("Весь чат ", "Full chat ") + (c.chat+1) : c.goal, t("Чат ", "Chat ") + (c.chat+1) + t(" · Обращение ", " · Case ") + (c.index+1), () => {
      const controls = part("div", "case-bar");
      controls.append(element("span", c.status));
      if (!full) controls.append(button("link", t("Весь чат", "Full chat"), () => transcript(i, positions, true, fragments)));
      const link = part("a","link",t("К чатам", "Go to chats"));
      const {chats, revision} = byId("export").dataset;
      const chatURL = chats ? chats + c.chat + ".html?v=" + revision : "?view=chat&chat=" + c.chat;
      link.href = chatURL + "#m" + (positions[0] || c.positions[0]);
      controls.append(link);
      content.append(controls);
      for (const [m,who,text,stamp] of chat) {
        if (!full && !membership.has(m)) continue;
        const s = steps.get(m);
        const hit = selected.has(m);
        const quote = part("article","turn" + (hit ? " hit" : ""));
        const meta = part("div","byline");
        meta.append(icon(who === "agent" ? "headset" : "person"), role(who) + " · №" + m);
        quote.append(meta);
        if (stamp) quote.append(element("small",stamp));
        if (s) quote.append(element("strong",activities[s.key].name));
        quote.append(excerpt(text, hit && s ? (fragments?.[m] || s.spans) : []));
        content.append(quote);
        if (hit && !target) target = quote;
      }
    });
    if (target && target.offsetTop > drawer.clientHeight * .55) {
      drawer.scrollTop = target.offsetTop - drawer.clientHeight / 3;
    }
  }

  function list(title, ids, {description, hits = {}, highlights, info, crumb = process} = {}) {
    panel(title, crumb, () => {
      if (description) content.append(element("p", description));
      if (info) info();
      const totals = part("div","totals");
      for (const [status,rows] of group(ids,"status")) totals.append(element("span",status+" · "+rows.length));
      content.append(totals,element("h3",count(ids.length)));
      const items = part("div","case-list");
      for (const i of ids) {
        const c = cases[i], positions = hits[i] || [];
        const b = button("case-row","",() => transcript(i,positions,false,highlights?.[i]));
        const text = element("span","");
        text.append(element("small",t("Чат ", "Chat ") + (c.chat+1) + " · №" + (c.index+1) + " · " + c.status),
          element("strong",c.goal));
        if (general && positions.length) text.append(element("small",c.process));
        if (positions.length) text.append(part("span","sample", chats[c.chat][positions[0]-1][2]));
        else text.append(element("small",c.process));
        b.append(text, icon("right"));
        items.append(b);
      }
      content.append(items);
    });
  }
  byId("all-cases").onclick = () => list(t("Все обращения", "All cases"), cases.map((_,i) => i), {crumb:t("Набор данных", "Dataset")});
  byId("members").onclick = () => list(process,members,{crumb:general ? t("Все обращения", "All cases") : t("Все обращения процесса", "All cases in process")});
  if (skipped.length) byId("skipped").onclick = () => list(t("Без полного пути", "Incomplete routes"),skipped,{
    description:t("У части сообщений нет действия или однозначной связи с обращением. Эти обращения не включены в маршруты.", "Some messages lack actions or an unambiguous case. These cases are excluded from route counts.")
  });

  for (const [status,ids] of group(members,"status")) {
    byId("statuses").append(button("status",status + " · " + ids.length,() => list(status,ids)));
  }
  const search = byId("search");
  if (search) {
    byId("browse").onclick = () => byId("library").showModal();
    search.oninput = () => {
      const value = search.value.trim().toLowerCase();
      const links = [...document.querySelectorAll(".results a")];
      for (const a of links) a.hidden = !a.querySelector("strong").textContent.toLowerCase().includes(value);
      document.querySelector(".results p").hidden = links.some(a => !a.hidden);
    };
  }
  const active = document.querySelector("#catalog > [aria-current]");
  if (active) byId("catalog").scrollLeft = active.offsetLeft - byId("catalog").offsetLeft;

  function finding(f, ids = f.cases) {
    list(f.title, ids, {
      hits:f.hits, description:f.summary, info:() => {
        for (const line of f.details) content.append(element("small",line));
        const box = part("div","proposal");
        box.append(element("h3",t("Что проверить", "Review")),element("p",f.action),element("small",f.caveat));
        const more = element("details","");
        more.append(element("summary",t("Как проверить эффект", "How to measure impact")),element("p",f.metric));
        box.append(more);
        if (ids.length !== f.cases.length) {
          box.append(button("link",t("Во всём процессе · ", "Whole process · ") + count(f.cases.length), () => finding(f)));
        } else if (f.eligible.length > f.cases.length) {
          box.append(button("link",t("Все подходящие обращения · ", "All eligible cases · ") + f.eligible.length,
            () => list(t("Подходящие обращения", "Eligible cases"),f.eligible,{hits:f.hits})));
        }
        content.append(box);
      }
    });
  }
  if (findings.length === 1) {
    const f = findings[0];
    byId("statuses").append(button("status issue", f.badge + " · " + f.cases.length, () => finding(f)));
  } else if (findings.length) {
    byId("statuses").append(button("status issue", t("Что проверить · ", "Review · ") + findings.length, () => {
      panel(t("Что проверить", "Review"),process,() => {
        for (const f of findings) {
          const entry = button("notice-row", f.title + " · " + count(f.cases.length), () => finding(f));
          entry.append(icon("right"));
          content.append(entry);
        }
      });
    }));
  }
  for (const f of findings) {
    const card = part("div","sheet opportunity");
    const badge = part("span","emblem");
    badge.append(icon("bulb"));
    const copy = element("div","");
    if (general) copy.append(element("small",f.process));
    copy.append(element("h3",f.title),element("p",f.action));
    const cta = button("link",count(f.cases.length),() => finding(f));
    cta.append(icon("arrow"));
    card.append(badge, copy, cta);
    byId("findings").append(card);
  }
  if (!findings.length) {
    byId("findings").append(part("p","fine",t("Нет рекомендаций по результатам проверки.", "No recommendations for this selection.")));
  }

  if (focus) {
    const ids = Object.keys(focus.highlights).map(Number);
    const hits = Object.fromEntries(ids.map(i => [i, Object.keys(focus.highlights[i]).map(Number)]));
    list(focus.name, ids, {crumb: process + " · " + focus.role, hits, highlights: focus.highlights});
    drawer.addEventListener("close", () => {
      const url = new URL(location.href);
      url.searchParams.delete("activity");
      if (byId("export").dataset.chats) url.pathname = url.pathname.replace(/-activity-\d+\.html$/, ".html");
      history.replaceState(null, "", url);
      for (const link of document.querySelectorAll(".language a")) {
        const dest = new URL(link.href);
        dest.searchParams.delete("activity");
        if (byId("export").dataset.chats) dest.pathname = dest.pathname.replace(/-activity-\d+\.html$/, ".html");
        link.href = dest;
      }
    }, {once:true});
  }
  if (!routes.length) return;
  const {root, leaves} = processTree(routes, (i, depth) => cases[i].steps[depth].m, findings);

  function openStep(n) {
    const step = activities[n.key];
    const parent = n.parent === root ? members.length-skipped.length : n.parent.ids.length;
    const hits = Object.fromEntries(n.ids.map(i => [i,[cases[i].steps[Math.min(n.depth,cases[i].steps.length-1)].m]]));
    list(step ? step.name : t("Конец записи", "End of record"), n.ids, {
      hits,
      crumb: step ? t("Шаг ", "Step ") + (n.depth+1) + " · " + role(step.role) : process,
      description:n.ids.length+t(" из ", " of ")+parent+(n.parent === root ? t(" в начале процесса.", " at the start of the process.") : t(" после предыдущего шага.", " after the previous step.")) +
        (n.repeat ? (general ? t(" Такой тип действия уже встречался на этом пути.", " This action type already occurred on this route.") : t(" Действие уже встречалось на этом пути.", " This action already occurred on this route.")) : ""),
      info:() => {
        for (const f of n.alerts) {
          const atNode = n.ids.filter(i => f.markers[i]?.includes(hits[i][0]));
          const detail = button("notice-row", f.title + " · " + atNode.length, () => finding(f,atNode));
          detail.append(icon("right"));
          content.append(detail);
        }
      }
    });
  }

  function openTransition(n) {
    const start = activities[n.parent.key];
    const end = activities[n.key];
    const hits = Object.fromEntries(n.ids.map(i => [
      i, cases[i].steps.slice(n.depth-1,n.depth+1).map(s => s.m)
    ]));
    const title = start.name + " → " + (end ? end.name : t("Конец записи", "End of record"));
    list(title,n.ids,{
      hits, crumb:t("После шага ", "After step ") + n.depth,
      description:t("Обращения на ветке · ", "Cases on this branch · ") + n.ids.length + t(" из ", " of ") + n.parent.ids.length +
        t(". В чате выделены связанные сообщения.", ". Related messages are highlighted in the chat.")
    });
  }

  function stepButton(n) {
    const step = activities[n.key];
    const warn = [...n.alerts].some(f => f.state !== "pending");
    const b = button("step " + (step ? step.role : "end") + (warn ? " alert" : "") +
      (n.repeat ? " repeat" : ""), "", () => openStep(n));
    const top = part("span","actor");
    if (step) top.append(icon(step.role === "agent" ? "headset" : "person"),role(step.role));
    else top.append(t("Без продолжения", "No further steps"));
    top.append(element("b",String(n.ids.length)));
    const name = step ? step.name : t("Конец записи", "End of record");
    b.append(top,element("strong",name));
    if (warn || n.repeat) {
      const label = part("small","flag");
      label.append(icon(n.repeat ? "repeat" : "info"));
      const badges = new Set([...n.alerts].map(f => f.badge));
      label.append([n.repeat && (general ? t("Повтор типа", "Repeated type") : t("Повтор", "Repeat")), ...badges].filter(Boolean).join(" · "));
      b.append(label);
    }
    b.title = name + " · " + count(n.ids.length);
    b.setAttribute("aria-label", (step ? role(step.role)+" · " : "") + b.title +
      (n.repeat ? t(" · Повтор", " · Repeat") : "") + (warn ? t(" · Проверить", " · Review") : ""));
    return b;
  }

  const canvas = byId("canvas"), tree = byId("tree"), tools = byId("map-tools");
  const pathList = byId("routes");
  let first = 0, capacity = 3, expanded = false;
  function draw() {
    const width = canvas.clientWidth;
    if (!width) return;
    const vertical = width < 700;
    capacity = vertical ? 2 : 3;
    first = Math.floor(first/capacity)*capacity;
    const page = expanded ? leaves : leaves.slice(first, first+capacity);
    // Only clip the visible lanes. A shared prefix always counts its entire cohort.
    const lanes = new Map();
    page.forEach((leaf, lane) => {
      for (let n=leaf; n!==root; n=n.parent) {
        if (!lanes.has(n)) lanes.set(n, [lane,lane]);
        lanes.get(n)[1] = lane;
      }
    });
    const nodes = [...lanes.keys()].sort((a,b) =>
      a.depth-b.depth || lanes.get(a)[0]-lanes.get(b)[0]);
    const depth = nodes.at(-1).depth+1;
    const inset = vertical ? 10 : width < 960 ? 14 : 20;
    const compact = !vertical && width < 960;
    const ratios = new Map();
    tree.replaceChildren();
    for (const n of nodes) {
      if (n.parent === root) continue;
      const ratio = button("ratio", n.ids.length + "/" + n.parent.ids.length, () => openTransition(n));
      ratio.setAttribute("aria-label", t("Переход после шага ", "Transition after step ") + n.depth + " · " +
        n.ids.length + t(" из ", " of ") + n.parent.ids.length);
      ratio.classList.toggle("on-focus", n.parent.kids.size === 1 || compact);
      ratios.set(n, ratio);
      tree.append(ratio);
    }
    const gap = vertical ? 10 : compact ? 32 : [...ratios.values()].reduce(
      (size,ratio) => ratio.classList.contains("on-focus") ? size : Math.max(size,ratio.offsetWidth + 10), 50);
    const columns = vertical ? page.length : depth;
    const available = Math.floor((width - 2*inset - (columns-1)*gap)/columns);
    const w = vertical ? Math.max(136,Math.min(280,available)) : Math.min(238,Math.max(157,available));
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns,"svg");
    tree.prepend(svg);
    const boxes = nodes.map(n => {
      const b = stepButton(n);
      b.style.width = w + "px";
      tree.append(b);
      return b;
    });
    const h = boxes.reduce((max,b) => Math.max(max,b.offsetHeight),0);
    const rowGap = vertical ? 30 : 15;
    const rows = vertical ? depth : page.length;
    tree.style.width = (2*inset+columns*w+(columns-1)*gap)+"px";
    tree.style.height = (2*inset+rows*h+(rows-1)*rowGap)+"px";
    const positions = new Map();
    nodes.forEach((n,i) => {
      const [a,b] = lanes.get(n), center = (a+b)/2;
      const x = inset + (vertical ? center : n.depth)*(w+gap);
      const y = inset + (vertical ? n.depth : center)*(h+rowGap);
      const el = boxes[i];
      el.style.left = x + "px";
      el.style.top = y + "px";
      el.style.height = h + "px";
      positions.set(n,{x,y});
      if (n.parent === root) return;
      const p = positions.get(n.parent);
      const x0 = p.x + (vertical ? w/2 : w), y0 = p.y + (vertical ? h : h/2);
      const x1 = x + (vertical ? w/2 : 0), y1 = y + (vertical ? 0 : h/2);
      const midX = (x0+x1)/2, midY = (y0+y1)/2;
      const path = document.createElementNS(ns,"path");
      const controls = vertical ? [x0,midY,x1,midY] : [midX,y0,midX,y1];
      path.setAttribute("d","M"+x0+" "+y0+" C"+controls.join(" ")+" "+x1+" "+y1);
      path.setAttribute("stroke-width",1+2*n.ids.length/n.parent.ids.length);
      if (n.key === null) path.setAttribute("stroke-dasharray","4 4");
      if (n.repeat || n.alerts.size) path.classList.add("attention");
      svg.append(path);
      const tip = document.createElementNS(ns,"path");
      tip.setAttribute("d","M"+x1+" "+y1+(vertical ? "l-4 -6h8z" : "l-6 -4v8z"));
      tip.classList.add("tip");
      svg.append(tip);
      const ratio = ratios.get(n);
      const target = document.createElementNS(ns,"path");
      target.setAttribute("d",path.getAttribute("d"));
      target.classList.add("transition");
      const title = document.createElementNS(ns,"title");
      title.textContent = ratio.getAttribute('aria-label');
      target.append(title);
      target.onclick = ratio.onclick;
      svg.append(target);
      ratio.style.left = midX + "px";
      ratio.style.top = midY + "px";
      el.before(ratio);
    });
    const total = page.reduce((sum,n) => sum+n.end.cases.length,0);
    byId("coverage").textContent = (routes.length === 1 ? t("Один наблюдаемый путь", "One observed route") :
      t("Обращения на карте · ", "Cases on this map · ") + total + t(" из ", " of ") + members.length) +
      (page.length < leaves.length ? t(" · Числа на шагах учитывают все маршруты", " · Step counts include all routes") : t(" · Нажмите на шаг, чтобы увидеть сообщения", " · Select a step to view messages"));
    tools.querySelector(".paging").hidden = routes.length <= capacity;
    byId("range").textContent = expanded ? t("Все маршруты · ", "All routes · ") + routes.length : t("Пути ", "Routes ") + (first+1) +
      (page.length>1 ? "–"+(first+page.length) : "") + t(" из ", " of ") + routes.length;
    byId("prev").disabled = first === 0;
    byId("next").disabled = first+capacity >= routes.length;
    byId("advance").hidden = canvas.scrollWidth <= width;
  }

  function showPage(start) {
    first = start;
    canvas.scrollTo(0,0);
    draw();
  }
  byId("expand").onclick = () => {
    expanded = !expanded;
    byId("expand").setAttribute("aria-pressed", expanded);
    byId("expand").textContent = expanded ? t("Свернуть", "Collapse") : t("Все пути", "All routes");
    showPage(first);
  };
  byId("next").onclick = () => showPage(first+capacity);
  byId("prev").onclick = () => showPage(first-capacity);
  const advance = button("link",t("Дальше по карте", "Further along"),() => {
    if (canvas.scrollLeft + canvas.clientWidth >= canvas.scrollWidth-1) canvas.scrollLeft = 0;
    else canvas.scrollLeft += canvas.clientWidth - 140;
  });
  advance.id = "advance";
  canvas.onscroll = () => {
    advance.textContent = canvas.scrollLeft + canvas.clientWidth >= canvas.scrollWidth-1 ?
      t("К началу карты", "Start of map") : t("Дальше по карте", "Further along");
  };
  tools.insertBefore(advance, tools.querySelector(".paging"));

  function showRoutes() {
    for (const [i,leaf] of leaves.entries()) {
      const route = leaf.end;
      const title = t("Маршрут ", "Route ") + (i+1);
      const b = button("route","",() => list(title,route.cases,{
        description:route.median ? t("Медиана от первого до последнего шага — ", "Median from first to last step — ") + route.median +
          t(". С надёжным временем — ", ". Reliable timestamps for ") + route.timed + t(" из ", " of ") + route.cases.length + "." : "",
      }));
      const info = element("span","");
      info.append(element("strong",title),element("small",count(route.cases.length)));
      if (route.median) info.append(element("small",t("Медиана · ", "Median · ") + route.median));
      const steps = part("span","route-steps");
      for (const key of route.path) {
        const s = activities[key];
        const item = part("span",s.role);
        item.append(element("small",role(s.role)),s.name);
        if (steps.childNodes.length) steps.append(icon("arrow"));
        steps.append(item);
      }
      b.append(info,steps,icon("right"));
      pathList.append(b);
    }
  }
  function switchView(map) {
    byId("map").setAttribute("aria-pressed",map);
    byId("variants").setAttribute("aria-pressed",!map);
    pathList.hidden = map;
    canvas.hidden = tools.hidden = !map;
    if (!map && !pathList.childElementCount) showRoutes();
  }
  byId("map").onclick = () => switchView(true);
  byId("variants").onclick = () => switchView(false);
  let lastWidth = 0;
  new ResizeObserver(() => {
    if (canvas.clientWidth !== lastWidth) {
      lastWidth = canvas.clientWidth;
      draw();
    }
  }).observe(canvas);
  document.fonts.ready.then(draw);
})();
