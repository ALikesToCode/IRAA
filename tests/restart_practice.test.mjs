import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {test} from "node:test";
import {runInNewContext} from "node:vm";

const page = readFileSync(new URL("../examples/restart.html", import.meta.url), "utf8");
const script = page.match(/<script>([\s\S]+?)<\/script>/)[1];
const data = page.match(/<script type="application\/json" id="study">([\s\S]+?)<\/script>/)[1];
const {sheets} = JSON.parse(data);
const cards = [
  ["AAAAABBCCCCCAAAA", "BAAAABBCCCCCAAAA", "CAAAABBCCCCCAAAA", "CCAAABBCCCCCAAAA"],
  ["AACAAAABABCCAAAA", "ABACAAAABABCCAAA", "ACACAAAABABCCAAA",
    "BACAAAABABCCAAAA", "BCBAAAABABCCAAAA", "CAACAAAABABCCAAA"]
];

function openDesk() {
  class Element {
    children = [];
    value = "";
    textContent = "";
    selectedIndex = 0;
    events = {};
    append(...items) { this.children.push(...items); }
    replaceChildren(...items) { this.children = items; this.selectedIndex = 0; }
    addEventListener(name, fn) { assert.ok(!this.events[name]); this.events[name] = fn; }
    emit(name = "click") { this.events[name](); }
    focus() { this.focused = true; }
    select() { this.selected = true; }
  }
  const ids = new Map();
  for (const [, name] of page.matchAll(/\bid="([^"]+)"/g)) {
    assert.ok(!ids.has(name), name);
    ids.set(name, new Element());
  }
  const get = id => { assert.ok(ids.has(id), id); return ids.get(id); };
  get("study").textContent = data;
  const document = {getElementById: get, createElement: () => new Element()};
  const api = runInNewContext(script + "\n;({checkCard, followCard})", {document});
  return {get, ...api};
}

function rows(body) {
  const table = body.split("\n").filter(line => /^  \d +\|/.test(line));
  assert.equal(table.length, 10);
  return table.map(line => line.match(/\d/g).map(Number));
}

// Read the printed rows directly and replay each skipped press from scratch.
function replay(table, card, start, drop) {
  const states = [start % 10];
  const column = start < 10 ? 1 : 4;
  for (const [i, key] of [...card].entries()) {
    const digit = states.at(-1);
    states.push(i + 1 === drop ? digit : table[digit][column + "ABC".indexOf(key)]);
  }
  return states;
}

test("the saved file runs just the pinned script without a network or storage", () => {
  const pin = createHash("sha256").update(script).digest("base64");
  assert.ok(page.includes("default-src 'none'; script-src 'sha256-" + pin + "'"));
  assert.doesNotMatch(page, /\bsrc=|https?:\/\/|\.innerHTML|fetch\(|localStorage|sessionStorage/);
});

test("both printed tables agree with every route and the first counterexample", () => {
  const {checkCard, followCard} = openDesk();
  assert.equal(sheets.length, 2);
  for (const [i, sheet] of sheets.entries()) {
    const table = rows(sheet.body);
    const other = cards[1-i][0];
    const extra = cards[i][0] + "A";
    for (const card of [...cards[i], other, extra, "ABC", "AAAAACBCCA", "BACBABCA"]) {
      const result = checkCard(sheet.columns, "CARD " + card);
      const failed = [];
      let first = null;
      for (let skip = 0; skip <= card.length; skip++) {
        failed.push(0);
        for (let start = 0; start < 20; start++) {
          const path = replay(table, card, start, skip);
          assert.deepEqual([...followCard(sheet.columns, card, start, skip)], path);
          if (path.at(-1) !== 0) {
            failed[skip]++;
            first ??= {start, skip};
          }
        }
      }
      assert.deepEqual([...result.failed], failed);
      assert.equal(result.intact, failed[0]);
      assert.equal(result.positions, failed.slice(1).filter(Boolean).length);
      assert.equal(result.missed, failed.slice(1).reduce((a, b) => a + b, 0));
      assert.deepEqual(result.first && {...result.first}, first);
      assert.equal(result.decision, failed[0] ? "wrong" : first ? "fragile" : card.length > 16 ? "over" : "pass");
      if (cards[i].includes(card)) assert.equal(result.decision, "pass");
      if (card === other) assert.equal(result.missed, i ? 12 : 30);
      if (card === extra) assert.equal(result.decision, "over");
    }
  }
});

test("one marked line, review, malformed replies and the local limits", () => {
  const {checkCard} = openDesk();
  const check = input => checkCard(sheets[0].columns, input);
  assert.equal(check("Notes\r\n Card\t A b\tc \u2029done").card, "ABC");
  assert.equal(check("card_id\n\u001fCaRd ReVIew\u001f").decision, "review");
  for (const raw of ["", "CARD", "CARD A!\nCARD A", "CARD A\u0085CARD B", "CARD A\u00a0B",
    "\ufeffCARD B", "CARD REVİEW", "CARD <b>A</b>", "CARD AA" + " ".repeat(65000) + "x"]) {
    assert.equal(check(raw).decision, "invalid");
  }
  assert.equal(check("CARD " + "A".repeat(256)).card.length, 256);
  assert.equal(check("CARD " + "A".repeat(257)).decision, "too long");
  assert.equal(check("CARD REVIEW".padEnd(65536)).decision, "review");
  assert.equal(check("CARD REVIEW".padEnd(65537)).decision, "too long");
});

test("keep each entry separate, show a failed route and compare it to perfect delivery", () => {
  const {get} = openDesk();
  for (const [i, sheet] of sheets.entries()) {
    assert.equal(get("request").value, sheet.body);
    get("copy").emit();
    assert.ok(get("request").selected);
    const table = get("transitions").children.map(row => row.children.map(cell => Number(cell.textContent)));
    assert.deepEqual(table, rows(sheet.body));
    assert.ok(get("trace").hidden && !get("demo").hidden);
    get("demo").emit();
    assert.ok(get("demo").hidden && !get("trace").hidden);
    assert.match(get("verdict").textContent, /missing/);
    assert.match(get("detail").textContent, i ? /77 of 160/ : /85 of 200/);
    assert.equal(get("miss").selectedIndex, 1);
    assert.equal(get("trail").children[1].className, "skip");
    assert.match(get("destination").textContent, i ? /North starts at 0 and ends at 1/ : /North starts at 8 and ends at 1/);
    get("miss").selectedIndex = 0;
    get("miss").emit("change");
    assert.match(get("destination").textContent, /works/);
    get("version").selectedIndex = 1;
    get("version").emit("change");
    get("start").selectedIndex = 9;
    get("start").emit("change");
    assert.match(get("destination").textContent, /South starts at 9 and ends at 0/);
    get("witness").emit();
    assert.match(get("destination").textContent, /North.*fails/);
    get("reply").value = "CARD " + cards[i][0];
    get("reply").emit("input");
    assert.ok(get("trace").hidden && get("assessment").hidden && get("demo").hidden);
    get("check").emit();
    assert.match(get("progress").textContent, /Ready to print.*340 checks/);
    assert.ok(get("witness").hidden);
    get("swap").emit();
  }
  assert.equal(get("reply").value, "CARD " + cards[0][0]);
  get("reset").emit();
  assert.ok(get("assessment").hidden && !get("demo").hidden);
  get("swap").emit();
  assert.equal(get("reply").value, "CARD " + cards[1][0]);
  assert.equal(get("verdict").textContent, "Ready to print");
});
