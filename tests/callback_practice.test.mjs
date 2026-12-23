import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {test} from "node:test";
import {runInNewContext} from "node:vm";

const page = readFileSync(new URL("../examples/callbacks.html", import.meta.url), "utf8");
const code = page.match(/<script>([\s\S]*?)<\/script>/)[1];

function build() {
  const ids = new Map(), blobs = [];
  function make(tag) {
    return {
      tag, children:[], textContent:"", value:"",
      append(...nodes) { this.children.push(...nodes); },
      replaceChildren(...nodes) { this.children = nodes; },
      setAttribute(k, v) { this[k] = v; },
      focus() { this.focused = true; },
      click() { if (!this.disabled) this.onclick?.(); },
      querySelector(selector) {
        assert.equal(selector, "button:not(:disabled)");
        return this.children.map(row => row.children[0].children[0]).find(b => !b.disabled);
      }
    };
  }
  for (const [,tag,id] of page.matchAll(/<(\w+)\b[^>]*\bid="([^"]+)"/g)) {
    assert.ok(!ids.has(id));
    ids.set(id, make(tag));
  }
  const get = id => { assert.ok(ids.has(id), id); return ids.get(id); };
  get("study").textContent = page.match(/id="study">(.*?)<\/script>/)[1];
  const document = {getElementById:get, createElement:make};
  const URL = {createObjectURL(blob) { blobs.push(blob); return "blob:local"; }, revokeObjectURL() {}};
  const view = runInNewContext(code + "\n;({desk, trace, review})", {document, URL, Blob, setTimeout:fn => fn()});
  const button = p => get("people").children[view.desk.people.indexOf(p)].children[0].children[0];
  const call = sequence => { for (const p of sequence) button(p).click(); };
  const field = index => get("choices").children[index].children[0];
  function release(team) {
    for (const [i, p] of [...team].entries()) {
      field(i).value = p;
      field(i).onchange();
    }
    get("check").click();
  }
  return {...view, get, call, button, field, release, blobs};
}

test("the saved desk runs just the pinned script", () => {
  const pin = createHash("sha256").update(code).digest("base64");
  assert.ok(page.includes("script-src 'sha256-" + pin + "'"));
  assert.doesNotMatch(page, /<(?:script|img|iframe).*?\bsrc=|\bfetch\(|\blocalStorage/);
});

test("same calls until the incoming ticket matters, then two different proofs", async () => {
  const {get, call, button, field, release, blobs} = build();
  assert.equal(get("decision").hidden, true);
  assert.equal(get("download").disabled, true);
  assert.match(get("coaching").textContent, /F 9/);
  call("FFB");
  assert.equal(get("time").textContent, "5 of 9 min left");
  assert.equal(button("F").disabled, true);
  assert.equal(get("check").disabled, true);
  release("BEFAC");
  assert.match(get("verdict").textContent, /^Proved within/);
  assert.equal(button("C").disabled, true);
  get("other").click();
  assert.equal(get("decision").hidden, true);
  call("FBCE");
  get("hold").click();
  field(4).checked = true;
  field(4).onchange();
  get("check").click();
  assert.match(get("proof").textContent, /0 possible reviewers/);
  assert.match(get("pair").textContent, /Visit 1 passed · Visit 2 passed/);
  get("download").click();
  assert.deepEqual(JSON.parse(await blobs[0].text()), {
    format:"iraa-callback-practice/1", X:{calls:"FB", decision:{assign:"BEFAC"}},
    Y:{calls:"FBCE", decision:{hold:"Y"}}
  });
  get("reset").click();
  assert.equal(get("result").hidden, true);
  assert.match(get("pair").textContent, /Visit 1 passed · Visit 2 unplayed/);
});

test("bad evidence, a lost guarantee and a wrong decision stay distinct", () => {
  const {get, call, button, release} = build();
  call("F");
  release("BEFAC");
  assert.equal(get("verdict").textContent, "Insufficient evidence");
  get("reset").click();
  call("BF");
  release("BEFAC");
  assert.match(get("risk").textContent, /Call 1 to B.*10 min.*F/);
  assert.match(get("verdict").textContent, /deadline risk/);
  get("reset").click();
  call("FDCA");
  assert.equal(button("A").disabled, true);
  assert.equal(get("time").textContent, "1 of 9 min left");
  release("BBBBB");
  assert.equal(get("verdict").textContent, "Wrong decision");
  get("reset").click();
  call("B");
  get("stop").click();
  assert.equal(get("verdict").textContent, "Unresolved");
});
