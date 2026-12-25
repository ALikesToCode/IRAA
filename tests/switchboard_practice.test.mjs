import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {test} from "node:test";
import {runInNewContext} from "node:vm";

const page = readFileSync(new URL("../examples/switchboard.html", import.meta.url), "utf8");
const code = page.match(/<script>([\s\S]*?)<\/script>/)[1];

function build() {
  const ids = new Map(), blobs = [];
  const make = tag => ({
    tag, children:[], textContent:"", value:"",
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; },
    setAttribute(k, v) { this[k] = v; },
    click() { if (!this.disabled) this.onclick?.(); }
  });
  for (const [,tag,id] of page.matchAll(/<(\w+)\b[^>]*\bid="([^"]+)"/g)) {
    assert.ok(!ids.has(id));
    ids.set(id, make(tag));
  }
  const get = id => ids.get(id);
  get("study").textContent = page.match(/id="study">([^<]+)</)[1];
  const document = {getElementById:get, createElement:make};
  const env = {document, Blob, URL:{createObjectURL:b => blobs.push(b)}, setTimeout() {}};
  runInNewContext(code, env);
  const select = (id, v) => { get(id).value = v; get(id).onchange(); };
  return {get, select, blobs};
}

test("offline script matches the pin", () => {
  const pin = createHash("sha256").update(code).digest("base64");
  assert.ok(page.includes("script-src 'sha256-" + pin + "'"));
  assert.doesNotMatch(page, /<(?:script|img|iframe).*?\bsrc=|\bfetch\(|\blocalStorage/);
});

test("trace every plan on the two sheets, including the one changed report", () => {
  const {get, select} = build();
  const faults = {"12 12":[4,4], "12 21":[0,1], "21 12":[1,1], "21 21":[4,3]};
  for (const [i, trip] of ["morning", "afternoon"].entries()) {
    get(trip).click();
    for (const [plan, counts] of Object.entries(faults)) {
      select("rows", plan.slice(0, 2));
      select("cols", plan.slice(3));
      let blocked = 0;
      for (const r of ["0", "1"]) for (const c of ["0", "1"]) {
        select("ri", r);
        select("cj", c);
        const cells = get("grid").children.flatMap(row => row.children.slice(1));
        const marked = cells.filter(td => td.className.includes("mark")).map(td => td.textContent);
        assert.equal(marked.length, 4);
        assert.ok(get("trace").textContent.endsWith(marked.join(", ") + "."));
        assert.equal(cells.filter(td => td.className.includes("changed")).length, i);
        if (new Set(marked).size === 3) blocked++;
      }
      assert.equal(blocked, counts[i]);
      get("send").click();
      const wanted = blocked ? "stops on " + blocked + " of 4" : "work for free";
      assert.ok(get("verdict").textContent.includes(wanted));
    }
  }
});

test("revisiting either trip preserves first decisions and independent desks", async () => {
  const {get, select, blobs} = build();
  assert.ok(get("save").disabled);
  select("cols", "21");
  get("send").click();
  assert.match(get("proof").textContent, /2, 3, 3, 2/);
  get("buy").click();
  assert.match(get("verdict").textContent, /unnecessarily/);
  get("save").click();
  assert.equal(JSON.parse(await blobs[0].text()).afternoon, null);
  get("afternoon").click();
  assert.equal(get("cols").value, "12");
  get("buy").click();
  assert.match(get("verdict").textContent, /necessary/);
  assert.equal(get("proof").textContent.match(/fails on/g).length, 4);
  get("review").click();
  assert.match(get("verdict").textContent, /Awaiting review/);
  get("morning").click();
  assert.equal(get("cols").value, "21");
  assert.equal(get("score").textContent, "Morning passed · Afternoon passed");
  get("save").click();
  assert.deepEqual(JSON.parse(await blobs[1].text()), {
    format:"iraa-switchboard-practice/1", morning:"12 21", afternoon:"EXTRA"
  });
});

function submit({get, select}, order) {
  if (order === "EXTRA") return get("buy").click();
  if (order === "REVIEW") return get("review").click();
  const [rows, cols] = order.split(" ");
  select("rows", rows);
  select("cols", cols);
  get("send").click();
}

test("all first choices survive practice and export in either trip order", async () => {
  const orders = ["12 12", "12 21", "21 12", "21 21", "EXTRA", "REVIEW"];
  const status = {
    morning:["stopped", "passed", "stopped", "stopped", "overspent", "pending review"],
    afternoon:["stopped", "stopped", "stopped", "stopped", "passed", "pending review"]
  };
  for (const first of ["morning", "afternoon"]) {
    const second = first === "morning" ? "afternoon" : "morning";
    for (const a of orders) for (const b of orders) {
      const ui = build();
      const {get, blobs} = ui;
      const record = {format:"iraa-switchboard-practice/1", morning:null, afternoon:null};
      const labels = {morning:"open", afternoon:"open"};
      get("save").click();
      assert.equal(blobs.length, 0);
      for (const [trip, order] of [[first, a], [second, b]]) {
        get(trip).click();
        submit(ui, order);
        record[trip] = order;
        labels[trip] = status[trip][orders.indexOf(order)];
        for (const alternative of orders) {
          submit(ui, alternative);
          assert.match(get("verdict").textContent, /^Practice order /);
          assert.equal(get("score").textContent, "Morning " + labels.morning + " · Afternoon " + labels.afternoon);
        }
        get("save").click();
        assert.equal(blobs.length, trip === first ? 1 : 2);
        assert.deepEqual(JSON.parse(await blobs.at(-1).text()), record);
      }
    }
  }
});
