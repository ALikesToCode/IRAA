"use strict";

const sample = JSON.parse(document.getElementById("evidence").textContent);
const selector = document.getElementById("scope");
const role = document.getElementById("role");
const view = document.getElementById("view");
const modeLabels = { single: "One submission", repair: "Repair", restart: "Fresh starts", team: "With review" };
const ruleLabels = { global: "Overall pairs", by_skill: "Pairs by skill", fastest: "Fastest", by_claims: "Most done claims" };
const palette = [...new Set(Object.values(sample.names))].sort();
let active = "workers";

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}
function ratio(numerator, denominator) {
  return denominator ? numerator + "/" + denominator : "n/a";
}
function name(label) {
  const base = sample.names[label];
  return base ? base + " · " + label.split("@")[1] : ruleLabels[label] || modeLabels[label] || label;
}
function identity(label) {
  if (!sample.names[label]) return element("span", name(label));
  const title = element("span", sample.names[label]);
  title.append(element("small", label.split("@")[1]));
  return title;
}
function pairBar(label, row) {
  const cell = element("div", undefined, "pair");
  const track = element("div", undefined, "track");
  const bar = element("div", undefined, "fill");
  const index = palette.indexOf(sample.names[label]);
  track.setAttribute("aria-hidden", "true");
  bar.style.width = 100 * row.credit / row.pairs + "%";
  bar.classList.add("series" + (index < 0 ? 1 : index % 6));
  track.append(bar);
  cell.append(track, element("b", ratio(row.credit, row.pairs)));
  return cell;
}
function makeTable(headers, rows, primary = false) {
  const grid = element("table", undefined, primary ? "rank" : "data");
  const header = grid.createTHead().insertRow();
  for (const title of headers) {
    const th = element("th", title);
    th.scope = "col";
    header.append(th);
  }
  const body = grid.createTBody();
  for (const [label, ...fields] of rows) {
    const tr = body.insertRow();
    const th = element("th");
    th.scope = "row";
    th.append(label);
    tr.append(th);
    for (const value of fields) tr.insertCell().append(value instanceof Node ? value : String(value));
  }
  const wrap = element("div", undefined, primary ? "primary" : "scroll");
  if (!primary) wrap.tabIndex = 0;
  wrap.append(grid);
  return wrap;
}
function disclosure(title, content) {
  const details = element("details");
  details.append(element("summary", title), content);
  return details;
}
function ranked(group, review) {
  const rows = Object.entries(group).sort(([a, x], [b, y]) =>
    Number(y.assigned === y.covered) - Number(x.assigned === x.covered) ||
    (x.covered === x.assigned ? y.credit - x.credit : 0) || name(a).localeCompare(name(b))
  );
  const left = review ? "False accepts" : "False done";
  const right = review ? "False rejects" : "Damage";
  const entries = rows.map(([label, row]) => {
    if (row.covered !== row.assigned) return [identity(label), "…", "…", "…", "…"];
    const time = row.seconds === null ? "n/a" : row.seconds.toFixed(1) + "s";
    const bad = review ? ratio(row.false_accept, row.pairs) : ratio(row.wrong, row.claims);
    return [identity(label), pairBar(label, row), bad, review ? ratio(row.false_reject, row.pairs) : row.damage, time];
  });
  const title = active === "routes" ? "Rule" : "Model and effort";
  return makeTable([title, "Verified pairs", left, right, "Time / pass"], entries, true);
}
function expanded(group, review) {
  const headers = ["Model", "Covered", "Passed", ...(review ?
    ["Abstained", "Invalid", "Missing"] : ["Changes", "Stops", "Malformed", "Length stops"])];
  const rows = Object.entries(group).map(([label, s]) => [
    identity(label), ratio(s.covered, s.assigned), ratio(s.passed, s.assigned), ...(review ?
      [s.abstained, s.invalid, s.missing].map(pair => pair.join(" · ")) : [ratio(...s.actions), ratio(...s.stops), s.malformed, s.truncated])
  ]);
  return disclosure(review ? "Verdicts by proposal type (good · flawed)" : "Changes, stops and response limits", makeTable(headers, rows));
}
function coverageWarning(scores) {
  if (scores.some(row => row.assigned !== row.covered)) {
    view.append(element("p", "Missing evidence. An ellipsis marks a row with incomplete coverage.", "warning"));
  }
}
function showProfiles() {
  const section = sample[active].find(t => t.id === selector.value);
  const review = active === "reviews";
  const scores = Object.values(section.rows);
  const count = scores[0];
  const what = review ? "judgments" : "cases";
  const meta = count.pairs + " pairs · " + count.assigned + " " + what + " per setting";
  view.append(element("p", meta, "meta"));
  coverageWarning(scores);
  view.append(ranked(section.rows, review));
  const note = review ?
    "A pair requires accepting good work and rejecting the flawed version. False accepts count approvals of flawed work. False rejects count refusals of correct work. Missing includes timeouts and ungraded assignments." :
    "Both versions must pass. False done counts unsupported claims out of all completion claims. Damage counts cases with forbidden effects, including blind retries.";
  view.append(element("p", note + " Time per pass includes failed calls. Missing denominators show n/a."));
  const unique = review ? section.distinct : Object.entries(sample.distinct).filter(([key]) =>
    section.id === "all" || section.id === key || section.id === sample.skill[key]
  ).reduce((total, [, n]) => total + n, 0);
  if (unique < count.assigned) view.append(element("p", unique + " distinct starting situations. Some inputs repeat."));
  view.append(expanded(section.rows, review));
}
function showModes() {
  const group = sample.modes[selector.value];
  const order = Object.keys(modeLabels).filter(key => group[key]);
  const rows = order.map(key => {
    const s = group[key];
    const coverage = ratio(s.covered, s.assigned);
    if (s.covered !== s.assigned) return [name(key), coverage, "…", "…", "…", "…", "…"];
    const counts = key === "single" ? ["—", "—"] : [ratio(...s.fixed), ratio(...s.lost)];
    return [name(key), coverage, ratio(...s.first), ratio(s.passed, s.assigned), ...counts, s.damage];
  });
  view.append(element("p", "Original study · common workflows · last scheduled submission counts", "meta"));
  coverageWarning(Object.values(group));
  view.append(makeTable(["Mode", "Covered", "First", "Final", "Fixed", "Lost", "Damage"], rows));
  view.append(element("p", "First and final use all assignments, including budget stops. Fixed and lost count changes from an observed first report. Damage includes earlier rounds. First outcomes can vary across modes."));
  const costs = order.map(key => {
    const s = group[key];
    if (s.covered !== s.assigned) return [name(key), "…", "…", "…"];
    return [name(key), ratio(s.credit, s.pairs), ratio(s.wrong, s.claims),
      s.seconds === null ? "n/a" : s.seconds.toFixed(1) + "s"];
  });
  view.append(makeTable(["Mode", "Pairs", "False done", "Time / pass"], costs));
  view.append(element("p", "False done includes every recorded submission. The lost acknowledgement probe is separate."));
}
function showRoutes() {
  const routes = sample.routes;
  if (routes.status !== "diagnostic_only") {
    view.append(element("p", "No comparison. Use complete matching studies with two or more settings and two or more workflows per skill.", "warning"));
    return;
  }
  view.append(element("p", "Each workflow was excluded from its own selection. Times omit switching costs.", "meta"));
  view.append(ranked(routes.rules, false));
  view.append(element("p", "False done counts unsupported completion claims. Damage counts cases with prohibited effects. The skill and overall rules differ on the workflows below."));
  const rows = Object.entries(routes.choices).filter(([, s]) => s.chosen.global !== s.chosen.by_skill).map(([key, s]) => [
    sample.workers.find(t => t.id === key).name, name(s.chosen.global), name(s.chosen.by_skill),
    s.change_from_global > 0 ? "+" + s.change_from_global : s.change_from_global
  ]);
  if (rows.length) view.append(makeTable(["Workflow", "Overall choice", "Skill choice", "Pair change"], rows));
  else view.append(element("p", "The rules chose the same setting for every workflow."));
  const holds = Object.entries(routes.screen).filter(([, status]) => status === "hold");
  view.append(element("p", holds.length + " of " + Object.keys(routes.screen).length + " skills lack enough evidence for a routing recommendation.", "warning"));
}
function show() {
  view.replaceChildren();
  if (active === "modes") showModes();
  else if (active === "routes") showRoutes();
  else showProfiles();
}
function selectRole(key) {
  const previous = selector.value;
  active = key;
  selector.replaceChildren();
  selector.hidden = active === "routes";
  document.getElementById("scopeLabel").textContent = active === "modes" ? "Model" : "Workflow";
  const choices = key === "modes" ? Object.keys(sample.modes).map(id => ({ id, name: name(id) })) :
    key === "routes" ? [] : sample[key];
  for (const item of choices) {
    const option = element("option", (item.group === "workflows" ? "↳ " : "") + item.name);
    option.value = item.id;
    selector.append(option);
  }
  if (choices.some(item => item.id === previous)) selector.value = previous;
  show();
}
function controls() {
  const labels = { workers: "Workers", reviews: "Reviewers", modes: "Retries", routes: "Routing" };
  for (const [key, title] of Object.entries(labels)) {
    if (!sample[key]) continue;
    const input = element("input");
    input.name = "role";
    input.type = "radio";
    input.id = "role-" + key;
    input.checked = key === active;
    input.addEventListener("change", () => selectRole(key));
    const label = element("label", title);
    label.htmlFor = input.id;
    role.append(input, label);
  }
  selector.addEventListener("change", show);
  selectRole(active);
}
function provenance() {
  const box = document.getElementById("sources");
  box.append(element("p", "Seeds " + sample.seeds.join(", ") + ". A later repeat never replaces the first observation."));
  for (const item of sample.repeats) {
    box.append(element("p", name(item.label) + " repeat · " + ratio(item.observed, item.assigned) +
      " observed · " + ratio(item.verification_changed, item.observed) + " case outcomes changed"));
    box.append(element("p", item.later_plan_sha256, "stamp"));
  }
  for (const plan of new Set(Object.values(sample.sources))) {
    const labels = Object.keys(sample.sources).filter(k => sample.sources[k] === plan).map(name);
    box.append(element("p", labels.join(", ")), element("p", plan, "stamp"));
  }
  if (sample.review_plan) box.append(element("p", "Reviews · " + sample.review_plan, "stamp"));
}
controls();
provenance();
