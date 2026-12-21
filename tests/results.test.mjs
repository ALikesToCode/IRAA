import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import test from "node:test";
import { runInNewContext } from "node:vm";

function explorer(variant) {
  const page = execFileSync("python3", ["-B", "-c", `
import sys,tempfile
from pathlib import Path
from iraa.cli import parser,dispatch
with tempfile.TemporaryDirectory() as directory:
    path=Path(directory)/"study.html"
    dispatch(parser().parse_args(["results",*sys.argv[1:],"--task","fleet-route","--html",str(path)]))
    print(path.read_text())
`, ...variant], { encoding: "utf8", maxBuffer: 8_000_000 });
  const data = page.match(/id="scores" type="application\/json">([\s\S]*?)<\/script>/)[1];
  const code = page.match(/<script>([\s\S]*?)<\/script>/)[1];
  const nodes = {};
  class Node {
    constructor(tag) { this.tag = tag; }
    children = [];
    dataset = {};
    events = {};
    style = {};
    textContent = "";
    append(...children) { this.children.push(...children); }
    add(option) { this.append(option); }
    replaceChildren(...children) { this.children = children; this.selectedIndex = 0; }
    addEventListener(type, callback) { this.events[type] = callback; }
    setAttribute(name, value) { this[name] = value; }
    insert(tag) { const item = new Node(tag); this.append(item); return item; }
    createTHead() { return this.insert("thead"); }
    createTBody() { return this.insert("tbody"); }
    insertCell() { return this.insert("td"); }
    insertRow() { return this.insert("tr"); }
  }
  class Select extends Node {
    selectedIndex = 0;
    get value() { return this.children[this.selectedIndex]?.value || ""; }
    set value(key) { this.selectedIndex = this.children.findIndex(o => o.value === key); }
    choose(key) { this.value = key; this.events.change(); }
  }
  class Option { constructor(text, value) { this.text = text; this.value = value; } }
  for (const id of ["scores","metric","sources","view"]) nodes[id] = new Node(id);
  if (page.includes('id="sample"')) nodes.sample = new Select("select");
  nodes.scope = new Select("select");
  nodes.scope.dataset.start = page.match(/data-start="([^"]+)"/)[1];
  nodes.scores.textContent = data;
  const document = { getElementById: id => nodes[id] ?? null, createElement: tag => new Node(tag) };
  runInNewContext(code, { document, Node, Option });
  return nodes;
}

test("one sample opens at the requested workflow", () => {
  const { scope, view, sample } = explorer(["--sample", "discovery"]);
  assert.equal(sample, undefined);
  assert.equal(scope.value, "fleet-route");
  const table = view.children.find(c => c.tag === "table");
  assert.equal(table.children[1].children.length, 11);
  assert.ok(view.children.some(c => c.textContent.startsWith("6/6 distinct worker")));
});

test("changing sample preserves the task and metric without mixing services or hiding missing cells", () => {
  const { sample, scope, view, sources, metric, scores } = explorer(["--catalog"]);
  const studies = JSON.parse(scores.textContent).samples;
  const tabs = metric.children.filter(child => child.tag === "input");
  assert.equal(tabs.length, 5);
  assert.equal(sample.children.length, studies.length);
  assert.equal(scope.value, "fleet-route");
  for (const tab of tabs) {
    tab.events.change();
    for (const option of [...scope.children]) {
      scope.choose(option.value);
      for (const study of studies) {
        sample.choose(study.id);
        assert.equal(scope.value, option.value);
        assert.equal(view.children[0].textContent, study.note);
        assert.equal(sources.children.filter(s => s.tag === "summary").length, 1);
        assert.ok(sources.children.some(s => s.textContent.includes(study.sha256)));
        const tables = view.children.filter(s => s.tag === "table");
        assert.equal(tables.length, study.data.groups.length);
        let missing = 0;
        for (const [i, table] of tables.entries()) {
          assert.equal(table.className, tab.id);
          const section = study.data.groups[i].sections.find(s => s.id === option.value);
          assert.equal(table.children[1].children.length, section.rows.length);
          for (const [j, tr] of table.children[1].children.entries()) {
            const expected = section.rows[j];
            const roles = tab.id === "review" ? ["review", "review", "review", "review"]
              : tab.id === "work" ? ["work", "work", "work", "work"]
              : tab.id === "length" ? ["work", "work", "review", "review"]
              : ["work", "review", "work", "review"];
            for (const [k, role] of roles.entries()) {
              const stat = expected[role];
              const cell = tr.children[k + 1].children[0];
              const partial = stat.covered !== stat.assigned;
              assert.equal(cell.className === "gap", partial);
              if (partial) {
                missing++;
                assert.ok(cell.title.includes(stat.covered + " of " + stat.assigned));
              } else if (tab.id === "pairs" && k < 2) {
                assert.equal(cell.children[1].textContent, stat.credit + "/" + stat.pairs);
              }
            }
          }
        }
        if (missing) assert.ok(view.children.some(c => c.className === "warning"));
      }
    }
  }
});
