"use strict";

(() => {
  const menu = byId("export");
  const modal = byId("exporting"), stop = byId("export-stop"), title = byId("export-title");
  const notify = text => { byId("export-status").textContent = text; };
  const language = document.documentElement.lang;
  const numbers = indices => indices.map(i => i + 1);
  const evidence = hits => Object.fromEntries(Object.entries(hits).map(([i, ms]) => [+i + 1, ms]));

  // Serialise the actual prefix tree, including early exits. IDs are one-based within a map.
  function project(scope, activities, data, key) {
    const {members, skipped, routes} = scope;
    const {root, leaves} = processTree(routes, (i, depth) => data.cases[i].messages[depth], data.recommendations);
    const nodes = [], paths = [], activityIds = new Map();
    const status_counts = {};
    for (const i of members) {
      const status = data.cases[i].status;
      status_counts[status] = (status_counts[status] || 0) + 1;
    }
    for (const leaf of leaves) {
      const chain = [];
      for (let n = leaf; n !== root; n = n.parent) chain.push(n);
      const path = [];
      for (const n of chain.reverse()) {
        if (!n.id) {
          n.id = nodes.length + 1;
          const end = n.key === null;
          if (!end && !activityIds.has(n.key)) activityIds.set(n.key, activityIds.size+1);
          nodes.push({
            id: n.id, parent_id: n.parent.id ?? null,
            activity_id: end ? null : activityIds.get(n.key),
            name: end ? t("Конец записи", "End of record") : activities[n.key].name,
            role: end ? null : activities[n.key].role, end,
            count: n.ids.length,
            from_count: n.parent === root ? members.length - skipped.length : n.parent.ids.length,
            repeat: Boolean(n.repeat), recommendation_ids: [...n.alerts].map(f => f.id)
          });
        }
        path.push(n.id);
      }
      const {cases, timed, median} = leaf.end;
      paths.push({id: paths.length + 1, path, case_ids: numbers(cases), count: cases.length, timed, median});
    }
    return {key, name: scope.name, case_ids: numbers(members), incomplete_case_ids: numbers(skipped),
      status_counts, nodes, routes: paths};
  }

  async function collect(signal) {
    async function read(query) {
      const params = new URLSearchParams({part:"report", lang:language, ...query});
      const response = await fetch(menu.dataset.report || menu.dataset.base + "?" + params, {signal, cache:"no-store"});
      if (!response.ok) throw new Error(String(response.status));
      return response.json();
    }
    const {general, maps, ...data} = await read({view:"actions"});
    data.recommendations.forEach((f, i) => { f.id = i + 1; });
    const across_processes = general ? project(general, general.activities, data, null) : null;
    const processes = [];
    let activities = general?.activities;
    for (let i = 0; i < data.totals.processes; i++) {
      let scope = maps?.[i];
      // A worker serving an in-memory run can still provide separate dashboard slices.
      if (!maps) {
        notify(t("Процесс ", "Process ") + (i + 1) + t(" из ", " of ") + data.totals.processes);
        scope = await read({process:i});
        if (scope.created_at !== data.created_at || scope.index !== i) throw new Error("Dataset changed");
        if (i === 0) activities = scope.activities;
      }
      processes.push(project(scope, activities, data, data.cases[scope.members[0]].process));
    }
    if (data.cases.length !== data.totals.cases ||
        processes.reduce((n, p) => n + p.routes.length, 0) !== data.totals.routes) {
      throw new Error("Incomplete analysis");
    }
    data.recommendations = data.recommendations.map(({cases, eligible, hits, markers, ...f}) => ({
      ...f, process_key: data.cases[cases[0]].process, case_ids:numbers(cases),
      eligible_case_ids:numbers(eligible), hits:evidence(hits), markers:evidence(markers)
    }));
    return {schema_version:1, language, ...data, processes, across_processes};
  }

  function save(blob, name) {
    const link = document.createElement("a");
    link.download = name;
    link.href = URL.createObjectURL(blob);
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  }

  async function download(format) {
    menu.open = false;
    menu.querySelector("summary").focus();
    const controller = new AbortController();
    const {signal} = controller;
    stop.textContent = t("Отменить", "Cancel");
    stop.onclick = () => { controller.abort(); modal.close(); };
    modal.oncancel = () => controller.abort();
    title.textContent = t("Подготовка отчёта", "Preparing report");
    notify(t("Собираем данные…", "Collecting results…"));
    modal.setAttribute("aria-busy", "true");
    modal.showModal();
    try {
      const report = await collect(signal);
      let file;
      if (format === "pdf") {
        notify(t("Создаём PDF…", "Creating PDF…"));
        const {createPDF} = await import("./report-pdf.js");
        signal.throwIfAborted();
        file = await createPDF(report, signal, notify);
      } else {
        file = new Blob([JSON.stringify(report, null, 2)], {type:"application/json"});
      }
      signal.throwIfAborted();
      const stamp = report.created_at.slice(0, 19).replaceAll(":", "-");
      save(file, "understory-" + stamp + "-" + language + "." + format);
      modal.close();
    } catch {
      if (signal.aborted) return;
      title.textContent = t("Не удалось скачать отчёт", "Download failed");
      notify(t("Проверьте соединение и убедитесь, что отчёт ещё доступен.",
        "Check your connection and make sure the report is still available."));
      stop.textContent = t("Закрыть", "Close");
    } finally {
      if (!signal.aborted) modal.removeAttribute("aria-busy");
    }
  }

  for (const button of menu.querySelectorAll("[data-format]")) {
    button.onclick = () => download(button.dataset.format);
  }
  document.addEventListener("click", e => { if (!menu.contains(e.target)) menu.open = false; });
  document.addEventListener("keydown", e => {
    if (menu.open && e.key === "Escape") {
      menu.open = false;
      menu.querySelector("summary").focus();
    }
  });
})();
