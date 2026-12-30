// Loaded only after the user chooses PDF. No canvas, remote assets or print settings.
import "./pdf/jspdf.umd.min.js";

async function font(style, signal) {
  const response = await fetch("/static/pdf/" + style + ".ttf", {signal});
  if (!response.ok) throw new Error("Font unavailable");
  const bytes = new Uint8Array(await response.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 8192) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
  }
  return btoa(binary);
}

const pine = "#102f29", green = "#126448", mint = "#e4f5eb", ink = "#19312a";
const grey = "#536960", rule = "#d6e2dc", amber = "#994617", cream = "#fff2e3";
const white = "#ffffff", paper = "#f3f7f5", lime = "#c0f397";
const left = 34, bottom = 548;

export async function createPDF(report, signal, notify) {
  const pdf = new window.jspdf.jsPDF({
    orientation:"landscape", unit:"pt", format:"a4", compress:true, putOnlyUsedFonts:true
  });
  const fonts = await Promise.all(["regular","bold"].map(style => font(style, signal)));
  for (const [i, face] of ["normal","bold"].entries()) {
    pdf.addFileToVFS(face + ".ttf", fonts[i]);
    pdf.addFont(face + ".ttf", "Manrope", face);
  }
  const {totals, cases, processes, recommendations, across_processes: general} = report;
  const right = pdf.internal.pageSize.getWidth() - left, width = right - left;
  const heading = t("Анализ процессов", "Process analysis");
  pdf.setProperties({title:"Understory · " + heading, subject:report.dataset, author:"Understory"});

  function type(size, bold) {
    pdf.setFont("Manrope", bold ? "bold" : "normal");
    pdf.setFontSize(size);
  }
  function text(content, x, y, size = 10, color = ink, bold = false, align = "left") {
    type(size, bold);
    pdf.setTextColor(color);
    pdf.text(String(content), x, y, {align});
  }
  function line(x, y, x2, y2, color = rule, weight = 0.7) {
    pdf.setDrawColor(color);
    pdf.setLineWidth(weight);
    pdf.line(x, y, x2, y2);
  }
  function box(x, y, w, h, color, radius = 6) {
    pdf.setFillColor(color);
    if (radius) pdf.roundedRect(x, y, w, h, radius, radius, "F");
    else pdf.rect(x, y, w, h, "F");
  }
  function wrap(content, w, size, bold = false) {
    type(size, bold);
    return pdf.splitTextToSize(String(content), w);
  }
  function lines(rows, x, y, size, color = ink, bold = false) {
    for (const row of rows) {
      text(row, x, y, size, color, bold);
      y += size + 4;
    }
    return y;
  }

  let page = 0, y = 0;
  function start(section) {
    if (page++) pdf.addPage();
    box(0, 0, right + left, 42, pine, 0);
    // Four leaves, drawn as vectors to keep the wordmark sharp at any zoom.
    pdf.setFillColor(lime);
    for (const dir of [-1, 1]) {
      for (const top of [13, 20]) {
        const x = left + 10 + dir;
        pdf.lines([[0,-5,dir*3,-8,dir*8,-8],[0,5,-dir*3,8,-dir*8,8]],x,top+8,[1,1],"F");
      }
    }
    text("Understory", left + 28, 26, 14, white, true);
    text(report.dataset, right, 25, 10, white, true, "right");
    line(left, 560, right, 560);
    text(section, left, 578, 9, grey, true);
    text(t("Дата анализа · ", "Analysed on · ") + report.created_at.slice(0,10), (left+right)/2, 578, 9, grey, false, "center");
    text(page, right, 578, 10, green, true, "right");
    y = 68;
  }
  async function checkpoint() {
    notify(t("Готовим PDF · страниц ", "Preparing PDF · pages ") + page);
    await pause(0);
    signal.throwIfAborted();
  }

  // Overview and index. Page references are filled once all maps have been laid out.
  const index = new Map(), pageRefs = new Map();
  const mapLabel = t("Карта процесса", "Process map");
  const across = t("Общая схема", "Across processes");
  const review = t("Рекомендации", "Recommendations");
  const register = t("Обращения", "Cases");
  const routeTitle = t("Маршрут", "Route");
  const countTitle = t("Обращений", "Cases");
  const incomplete = t("Без полного пути", "Incomplete");
  const overview = t("Обзор", "Overview");
  const scopes = general ? [...processes, general] : [];
  const names = new Map(processes.map(p => [p.key,p.name]));
  const statuses = new Map(cases.map(c => [c.status,c.status_label]));

  start(overview);
  text(heading, left, 85, 26, pine, true);
  if (report.period) text(report.period, right, 83, 11, grey, true, "right");
  const metrics = [
    [t("Чаты","Chats"),totals.chats], [t("Сообщения","Messages"),totals.messages],
    [register,totals.cases], [t("Процессы","Processes"),totals.processes],
    [t("Маршруты по процессам","Routes by process"),totals.routes]
  ];
  const col = (width + 9) / metrics.length;
  metrics.forEach(([name,value], i) => {
    const x = left + col*i;
    box(x, 107, col-9, 67, i === 3 ? mint : paper, 9);
    text(name, x+13, 128, 9.5, grey, true);
    text(value, x+13, 158, 22, i === 3 ? green : pine, true);
  });

  const {on_time, late, unobserved, pending, review: check} = report.timeliness;
  const facts = [
    [t("Ответы в срок","On time"),on_time], [t("С опозданием","Late"),late],
    [t("Срок прошёл","Past due"),unobserved], [t("Срок не наступил","Not due yet"),pending],
    [t("Требуют проверки","Need review"),check]
  ];
  const signals = [
    [t("Повторные запросы","Repeated requests"),report.signals.repeat],
    [t("Исправления","Corrections"),report.signals.rework], [review,recommendations.length]
  ];
  for (const [row, items] of [facts,signals].entries()) {
    items.forEach(([name,value], i) => {
      const x = left+col*i;
      text(name, x+1, 202+row*24, 9.5, grey);
      text(value, x+col-23, 202+row*24, 11, pine, true, "right");
    });
  }

  function tableHead(columns, at) {
    box(left, at-15, width, 24, paper, 4);
    columns.forEach(([label,x]) => text(label, x, at, 9, grey, true));
  }
  function indexHeader() {
    text(t("Процессы и маршруты","Processes and routes"), left, y, 15, pine, true);
    tableHead([[t("Процесс","Process"),left+10],[countTitle,352],
      [t("Маршруты","Routes"),525],[incomplete,615],[t("Карта, стр.","Map, p."),740]],y+31);
    y += 60;
  }
  y = 266;
  indexHeader();
  if (!scopes.length) {
    text(t("Обращения не обнаружены","No cases found"),left+10,y,11,grey);
    y += 30;
  }
  for (const [i, scope] of scopes.entries()) {
    const name = scope === general ? across : (i+1) + ". " + scope.name;
    const rows = wrap(name, 286, 10, true);
    const height = rows.length * 14 + 16;
    if (y + height-16 > bottom) {
      start(overview);
      indexHeader();
    }
    lines(rows, left+10, y, 10, scope === general ? green : ink, true);
    const n = scope.case_ids.length;
    text(n + " / " + totals.cases, 352, y, 10, ink, true);
    box(424,y-6,80,5,rule,2);
    box(424,y-6,80*n/totals.cases,5,green,0);
    text(scope.routes.length,525,y,10,ink,true);
    text(scope.incomplete_case_ids.length,615,y,10,ink,true);
    pageRefs.set(scope, {page,y});
    y += height;
    line(left,y-19,right,y-19);
  }

  const notes = [
    t("Чаты без дат","Undated chats") + " · " + totals.undated_chats,
    t("Сообщения вне обращений","Unassigned messages") + " · " + totals.unassigned_messages,
    t("Исключённые чаты","Excluded chats") + " · " + totals.excluded_chats
  ];
  const errors = new Map();
  for (const error of report.errors) errors.set(error.reason, (errors.get(error.reason) || 0) + 1);
  for (const note of [notes.join("      "), ...[...errors].map(([reason,n]) => reason + " · " + n)]) {
    for (const row of wrap(note,width,9)) {
      if (y > bottom) start(overview);
      text(row,left,y,9,grey);
      y += 15;
    }
  }
  if (!recommendations.length) {
    if (y+10 > bottom) start(overview);
    text(t("Рекомендаций по этим данным нет.", "No recommendations for this dataset."),left,y+10,11,green,true);
  }

  // Findings and source references. Keep long evidence lists pageable.
  function findingsPage() {
    start(review);
    text(review, left, 80, 21, pine, true);
    y = 115;
  }
  if (recommendations.length) findingsPage();
  const findingsByCase = new Map();
  for (const f of recommendations) {
    const refs = f.case_ids.map(id => {
      if (!findingsByCase.has(id)) findingsByCase.set(id, []);
      findingsByCase.get(id).push(f.id);
      const c = cases[id-1];
      return t("Обращение ", "Case ") + id + t(" · чат ", " · chat ") + c.chat +
        t(" · сообщения ", " · messages ") + f.hits[id].join(", ");
    });
    const details = [f.summary, ...f.details].join("  ");
    const rows = [
      [t("Наблюдение","Finding"),details], [t("Что изменить","Action"),f.action],
      [t("Как проверить","Measure"),f.metric], [t("Ограничения","Caveat"),f.caveat],
      [t("Основания","Evidence"),refs.join("     /     ")]
    ].map(([label,value]) => [label, wrap(value,width-145,10)]);
    const title = wrap(f.title,width-64,14,true);
    const subtitle = wrap(f.process + "   /   " + f.badge + "   /   " + countTitle + " · " +
      f.case_ids.length + " / " + f.eligible_case_ids.length,width-64,10);
    const headerHeight = title.length*18 + subtitle.length*14 + 12;
    const height = headerHeight + rows.reduce((h, [,v]) => h + v.length*14 + 7,0);
    if (y > 115 && y + height > bottom) findingsPage();
    box(left, y-14, 39, 34, cream, 7);
    text("#" + f.id,left+19.5,y+7,11,amber,true,"center");
    lines(title,left+53,y,14,pine,true);
    lines(subtitle,left+53,y+title.length*18,10,grey);
    y += headerHeight;
    for (const [label, values] of rows) {
      for (const [i, value] of values.entries()) {
        const continued = y > bottom;
        if (continued) {
          findingsPage();
          text("#" + f.id + " · " + t("Продолжение", "Continued"),left,y,11,green,true);
          y += 23;
        }
        if (i === 0 || continued) text(label,left,y,10,green,true);
        text(value,left+140,y,10);
        y += 14;
      }
      y += 7;
    }
    if (y < bottom) line(left,y,right,y);
    y += 29;
    await checkpoint();
  }

  // A map tile spans at most five columns. Repeat the route number and median on
  // each continuation. Counts refer to the entire tree, never just the visible rows.
  const routeFor = new Map(), overallRouteFor = new Map(), longNames = new Map();
  const role = actor => actor === "agent" ? t("Оператор","Agent") : t("Клиент","Customer");
  const legend = t("Дробь показывает, сколько обращений дошло до шага из числа прошедших предыдущий. На старте учтены все обращения с полным путём.",
    "Each step shows cases reaching it out of those at the previous step. The first step uses all cases with a complete route.");
  const firstX = left + 132, gap = 18;
  const cardWidth = cols => Math.min(235,(right-firstX-(cols-1)*gap)/cols);
  let currentScope;
  function mapPage() {
    start(mapLabel);
    currentScope = null;
    text(legend, left, 64, 9, grey);
    y = 94;
  }
  function stepLabel(n, w) {
    const rows = wrap(n.name,w-18,10,true);
    if (rows.length <= 4) return rows;
    if (!longNames.has(n.name)) longNames.set(n.name,longNames.size+1);
    return [t("Действие ", "Activity ") + longNames.get(n.name)];
  }
  function measure(n, w) {
    const flagged = n.recommendation_ids.length > 0;
    const action = stepLabel(n,w);
    const flags = [];
    if (n.repeat) flags.push(t("Повтор", "Repeat"));
    if (flagged) flags.push(t("См. ", "See ") + n.recommendation_ids.map(id => "#" + id).join(", "));
    let foot = flags.length ? wrap(flags.join(" · "),w-18,8,true) : [];
    if (foot.length > 2) {
      foot = [review + " · " + n.recommendation_ids.length];
      if (n.repeat) foot.unshift(t("Повтор", "Repeat"));
    }
    const height = 35 + action.length*14 + foot.length*12;
    return {action, foot, flagged, height};
  }
  function card(n, x, cy, w, {action, foot, flagged, height}) {
    const top = cy - height/2;
    const accent = flagged ? amber : n.role === "customer" ? "#3c568d" : green;
    box(x, top, w, height, flagged ? cream : n.role === "customer" ? "#edf2fc" : n.end ? paper : mint, 7);
    text(n.end ? t("Конец", "End") : role(n.role),x+9,top+15,8.5,accent,true);
    text(n.count + " / " + n.from_count,x+w-9,top+15,9,accent,true,"right");
    lines(action,x+9,top+33,10,ink,true);
    lines(foot,x+9,top+34+action.length*14,8,accent,true);
  }
  function connect(x, fromY, toY) {
    const mid = x-gap/2, stroke = "#77988a";
    line(x-gap,fromY,mid,fromY,stroke,1.3);
    line(mid,fromY,mid,toY,stroke,1.3);
    line(mid,toY,x-4,toY,stroke,1.3);
    pdf.setFillColor(stroke);
    pdf.triangle(x-5,toY-3,x-5,toY+3,x,toY,"F");
  }
  function tile(scope, number, routes, depth, end) {
    const shared = scope === general;
    const title = shared ? across : number + ". " + scope.name;
    const labels = wrap(title,width,16,true);
    const info = [countTitle + " · " + scope.case_ids.length, t("Маршрутов · ", "Routes · ") + scope.routes.length,
      ...Object.entries(scope.status_counts).map(([key,n]) => statuses.get(key) + " · " + n)];
    if (scope.incomplete_case_ids.length) info.push(incomplete + " · " + scope.incomplete_case_ids.length);
    const detail = wrap(info.join("     "), width, 9.5);
    const cols = end-depth;
    const w = cardWidth(cols);
    const cells = new Map();
    let laneHeight = 82;
    for (const route of routes) {
      for (const id of route.path.slice(depth,end)) {
        const cell = measure(scope.nodes[id-1], w);
        cells.set(id, cell);
        laneHeight = Math.max(laneHeight,cell.height+8);
      }
    }
    const header = labels.length*20 + detail.length*13.5 + 9;
    const h = (currentScope === scope ? 0 : header) + (routes.length ? 7 + routes.length*laneHeight : 40);
    if (y > 94 && y + h > bottom) mapPage();
    if (!index.has(scope)) index.set(scope,page);
    if (scope !== currentScope) {
      y = lines(labels,left,y,16,pine,true);
      y = lines(detail,left,y,9.5,grey) + 9;
      currentScope = scope;
    }
    if (!routes.length) {
      text(t("Нет полных маршрутов", "No complete routes"), left,y+26,11,grey);
      y += 62;
      return;
    }
    const x = col => firstX + col*(w+gap);
    const routeLabel = routes.some(r => r.timed) ? t("Путь и медиана","Route and median") : routeTitle;
    text(depth ? t("Продолжение","Continued") : routeLabel,left,y,9,green,true);
    for (let col = 0; col < cols; col++) {
      text(t("Шаг ", "Step ") + (depth+col+1),x(col)+2,y,9,green,true);
    }
    y += 7;
    line(left,y,right,y);
    const slots = new Map();
    for (const [row,r] of routes.entries()) {
      const cy = y + (row+.5)*laneHeight;
      text(routeTitle + " " + r.id,left,cy-20,11,pine,true);
      text(countTitle + " · " + r.count,left,cy-2,9,grey);
      if (r.median) {
        const median = wrap(r.median,firstX-left-8,9.5,true);
        const next = lines(median,left,cy+15,9.5,green,true);
        text(t("С датами · ","Timed · ") + r.timed + " / " + r.count,left,next,8.5,grey);
      }
      for (const [col,id] of r.path.slice(depth,end).entries()) {
        if (!slots.has(id)) slots.set(id,{node:scope.nodes[id-1], col, top:cy});
        const slot = slots.get(id);
        slot.center = (slot.top + cy)/2;
      }
    }
    for (const {node,col,center} of slots.values()) {
      if (col > 0) connect(x(col), slots.get(node.parent_id).center, center);
      card(node,x(col),center,w,cells.get(node.id));
    }
    y += routes.length*laneHeight;
    line(left,y,right,y);
    y += 16;
  }

  if (scopes.length) mapPage();
  for (const [i, scope] of scopes.entries()) {
    const lookup = scope === general ? overallRouteFor : routeFor;
    for (const route of scope.routes) {
      for (const id of route.case_ids) lookup.set(id,route.id);
    }
    if (!scope.routes.length) tile(scope, i+1, [], 0, 0);
    for (let first = 0; first < scope.routes.length; first += 3) {
      const group = scope.routes.slice(first,first+3);
      const depth = Math.max(...group.map(r => r.path.length));
      for (let d = 0; d < depth;) {
        const visible = group.filter(r => r.path.length > d);
        let end = Math.min(d+5,depth);
        if (end-d === 5 && visible.some(r => r.path.slice(d,end).some(id =>
          wrap(scope.nodes[id-1].name,cardWidth(5)-18,10,true).length > 4))) end--;
        tile(scope,i+1,visible,d,end);
        d = end;
        await checkpoint();
      }
    }
  }

  if (longNames.size) {
    const keyTitle = t("Действия на картах", "Map activities");
    start(keyTitle);
    text(keyTitle,left,78,20,pine,true);
    y = 114;
    for (const [name,id] of longNames) {
      for (const [i,row] of wrap(name,width-110,10).entries()) {
        if (y > bottom) start(keyTitle);
        if (!i || y === 68) text(t("Действие ", "Activity ") + id,left,y,10,green,true);
        text(row,left+110,y,10);
        y += 14;
      }
      y += 12;
    }
  }

  // Case IDs connect recommendations to both route projections and to the source chat.
  const columns = [
    [t("№","ID"),left+7],[t("Чат","Chat"),82],[t("Процесс","Process"),134],
    [t("Статус","Status"),323],[routeTitle,455],[across,525],
    [t("Сообщения","Messages"),635],[t("Реком.","Recs."),751]
  ];
  function casesPage() {
    start(register);
    text(register,left,80,21,pine,true);
    text(t("Номера маршрутов даны отдельно для каждого процесса и общей схемы. Прочерк в этих столбцах означает неполный путь.",
      "Route numbers refer to the individual process and the combined map. A dash in either column marks an incomplete route."),left,103,9,grey);
    tableHead(columns,135);
    y = 164;
  }
  if (cases.length) casesPage();
  for (const c of cases) {
    const fields = [c.id,c.chat,names.get(c.process),c.status_label,routeFor.get(c.id) ?? "–",
      overallRouteFor.get(c.id) ?? "–",c.messages.join(", "),findingsByCase.get(c.id)?.join(", ") || "–"];
    const cells = fields.map((v,i) => wrap(v,(columns[i+1]?.[1] ?? right)-columns[i][1]-7,9,!i));
    const rows = Math.max(...cells.map(cell => cell.length));
    if (y > 164 && y+(rows-1)*13 > bottom) casesPage();
    for (let row = 0; row < rows; row++) {
      if (y > bottom) {
        casesPage();
        text(c.id,columns[0][1],y,9,green,true);
      }
      cells.forEach((cell,i) => {
        if (row < cell.length) text(cell[row],columns[i][1],y,9,i ? ink : green,!i);
      });
      y += 13;
    }
    line(left,y-4,right,y-4);
    y += 12;
    if (c.id % 50 === 0) await checkpoint();
  }
  for (const [scope, ref] of pageRefs) {
    pdf.setPage(ref.page);
    text(index.get(scope),740,ref.y,10,green,true);
    pdf.link(left,ref.y-12,width,19,{pageNumber:index.get(scope)});
  }
  await checkpoint();
  return pdf.output("blob");
}
