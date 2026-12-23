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

function drawTwoSettings(columns, published, local) {
  const rows = new Map(published.map(row => [row.name, row.passed]));
  if (local) rows.set("Your model", local);
  const panel = byId("twoSettings");
  panel.hidden = rows.size < 2;
  const list = byId("differences");
  list.replaceChildren();
  const first = byId("firstSetting"), second = byId("secondSetting");
  const previous = [first.value, second.value];
  byId("overlap").textContent = "";
  if (panel.hidden) {
    first.replaceChildren();
    second.replaceChildren();
    return;
  }
  const choices = [...rows.keys()].map(name => [name, name]);
  setOptions(first, choices);
  if (rows.has(previous[0])) first.value = previous[0];
  const others = choices.filter(([name]) => name !== first.value);
  setOptions(second, others);
  if (others.some(([name]) => name === previous[1])) second.value = previous[1];
  const left = rows.get(first.value), right = rows.get(second.value);
  const common = left.filter((v, i) => v && right[i]).length;
  const missed = columns.filter((_, i) => !left[i] && !right[i]);
  byId("overlap").textContent = "Of " + columns.length + " pairs, both passed " + common +
    " and both missed " + missed.length + ".";
  const show = (label, cases) => {
    list.append(element("dt", label + " · " + cases.length),
      element("dd", cases.map(c => c.title).join(" / ") || "None"));
  };
  const label = name => "Only " + (name === "Your model" ? "your model" : name) + " passed";
  show(label(first.value), columns.filter((_, i) => left[i] && !right[i]));
  show(label(second.value), columns.filter((_, i) => !left[i] && right[i]));
  if (missed.length) show("Both missed", missed);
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
