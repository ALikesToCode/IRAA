// The same workflow can have a different outcome on another seed. Keep the
// sample index with each column even when only one type of change is selected.
function pairColumns(packets, level) {
  const columns = [];
  packets.forEach(({ kit }, index) => {
    const tasks = new Map();
    for (const form of kit.forms) {
      for (const task of Object.values(form.tasks)) tasks.set(task.workflow, task);
    }
    for (const [key, title] of Object.entries(kit.titles)) {
      const task = tasks.get(key);
      const tags = [task.level, task.change, task.seed, task.depth, task.width, task.length, task.size, task.edit];
      if (level !== "all" && !tags.some(tag => String(tag) === level)) continue;
      const prefix = packets.length === 1 ? "" : kit.seed + " · ";
      columns.push({ index, key, title: prefix + title });
    }
  });
  return columns;
}

function pairOutcomes(columns, records, totals) {
  const passed = columns.map(({ index, key }) => !records[index].missed.includes(key));
  if (passed.length !== totals.pairs || passed.filter(Boolean).length !== totals.pairs_verified) {
    throw new Error("Pair outcomes disagree with the selected score.");
  }
  return passed;
}

function pairSummary(columns, published) {
  const misses = columns.map((_, i) => published.filter(row => !row.passed[i]).map(row => row.name));
  const all = misses.filter(names => names.length === 0).length;
  const none = misses.filter(names => names.length === published.length).length;
  return { all, split: columns.length - all - none, none, misses };
}

function drawPairs(columns, published, local) {
  const panel = byId("pairList");
  const list = byId("pairRows");
  list.replaceChildren();
  panel.hidden = !published.length;
  if (panel.hidden) return;
  const { all, split, none, misses } = pairSummary(columns, published);
  const count = published.length + (published.length === 1 ? " setting" : " settings");
  byId("pairSummary").textContent = "Pairs across " + count + " · " + all + " passed by all · " +
    split + " split · " + none + " passed by none";
  columns.forEach(({ title }, i) => {
    const who = misses[i];
    const split = who.length && who.length < published.length;
    const item = element("li", "", split ? "split" : "");
    const result = !who.length ? "All passed" : who.length === published.length ? "None passed" :
      "Missed by " + who.join(", ");
    const suffix = local ? (local[i] ? " · Your model passed" : " · Your model missed") : "";
    item.append(element("strong", title), element("span", result + suffix));
    list.append(item);
  });
}
