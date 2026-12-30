"use strict";

// The dashboard and both exports share the same order, branch counts and end markers.
function processTree(routes, messageAt, findings) {
  const marks = new Map();
  for (const f of findings) {
    for (const i of f.cases) {
      for (const m of f.markers[i]) {
        const k = i + ":" + m;
        if (!marks.has(k)) marks.set(k, new Set());
        marks.get(k).add(f);
      }
    }
  }
  if (!routes.length) return {root:null, leaves:[]};
  // Equal prefixes share one node. A path ending inside another has a distinct leaf.
  function branch(key, parent) {
    return {key, parent, depth: parent ? parent.depth+1 : -1,
      kids:new Map(), ids:[], end:null, alerts:new Set()};
  }
  const root = branch(null,null);
  for (const route of routes) {
    let node = root;
    const seen = new Set();
    for (const key of route.path) {
      if (!node.kids.has(key)) node.kids.set(key, branch(key,node));
      node = node.kids.get(key);
      node.repeat = seen.has(key);
      seen.add(key);
      for (const i of route.cases) {
        node.ids.push(i);
        const m = messageAt(i, node.depth);
        for (const f of marks.get(i + ":" + m) || []) node.alerts.add(f);
      }
    }
    node.end = route;
  }
  const leaves = [], pending = [root];
  while (pending.length) {
    const node = pending.pop();
    if (node.end && node.kids.size) {
      const stop = branch(null,node);
      stop.ids = node.end.cases;
      stop.end = node.end;
      node.kids.set(null, stop);
    }
    if (node.kids.size) {
      const sorted = [...node.kids.values()].sort((a,b) => b.ids.length - a.ids.length);
      pending.push(...sorted.reverse());
    } else leaves.push(node);
  }
  return {root, leaves};
}
