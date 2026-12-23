import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {execFileSync} from "node:child_process";
import {readFileSync} from "node:fs";
import {test} from "node:test";
import {runInNewContext} from "node:vm";

const page = readFileSync(new URL("../examples/drills.html", import.meta.url), "utf8");
const code = page.match(/<script>([\s\S]*?)<\/script>/)[1];
const plain = v => JSON.parse(JSON.stringify(v));

async function desk() {
  const nodes = new Map(), copies = [], blobs = [];
  function element(tag) {
    return {
      tag, value:"", children:[], textContent:"",
      replaceChildren(...kids) { this.children = kids; },
      append(...kids) { this.children.push(...kids); },
      setAttribute(k, v) { this[k] = v; },
      click() { if (!this.disabled) return this.onclick?.(); }
    };
  }
  for (const [,tag,id,value] of page.matchAll(/<(\w+)[^>]*?\bid="([^"]+)"(?: value="([^"]*)")?/g)) {
    assert.ok(!nodes.has(id));
    nodes.set(id, {...element(tag), value:value ?? ""});
  }
  const get = id => { assert.ok(nodes.has(id), id); return nodes.get(id); };
  get("study").textContent = page.match(/id="study">(.*?)<\/script>/)[1];
  const document = {getElementById:get, createElement:element};
  const navigator = {clipboard:{writeText:async s => copies.push(s)}};
  const URL = {createObjectURL:b => { blobs.push(b); return "blob:local"; }, revokeObjectURL() {}};
  const d = runInNewContext(code + "\n;({ready,jobs,checkRehearsals,first,saveData})",
    {document, navigator, URL, Blob, setTimeout:fn => fn()});
  await d.ready;
  const click = id => get(id).click();
  const show = node => [node.textContent,...node.children.map(show)].join(" ");
  async function submit(raw) {
    get("reply").value = raw;
    get("reply").oninput();
    await click("check");
  }
  async function resume(raw) {
    get("restore").files = [{size:raw.length, text:async () => raw}];
    await get("restore").onchange();
  }
  return {...d, get, click, copies, blobs, submit, resume, shown:id => show(get(id))};
}

test("the pinned script demonstrates an escape and a distinct proof failure", async () => {
  const pin = createHash("sha256").update(code).digest("base64");
  assert.ok(page.includes("script-src 'sha256-" + pin + "'"));
  const {get, click, shown} = await desk();
  assert.match(shown("verdict"), /Shortest checklist/);
  await click("tuesday");
  assert.match(shown("verdict"), /missed · 3/);
  assert.match(shown("walk"), /BDCA.*nobody left/);
  await click("good");
  assert.match(shown("verdict"), /Shortest checklist/);
  await click("trick");
  assert.match(shown("verdict"), /faulty proof/);
  assert.match(shown("walk"), /ABCD on adc.*BCAD on adc/);
  get("drills").value = "aaa";
  await get("drills").oninput();
  assert.match(shown("verdict"), /format/);
  await click("reset");
  assert.equal(get("drills").value, "dca deb");
});

test("first malformed replies persist, drafts are protected, and foreign saves fail", async () => {
  const d = await desk();
  await d.click("practice");
  assert.equal(d.get("lesson").hidden, true);
  await d.click("copy");
  assert.deepEqual(JSON.parse(d.copies[0]), plain(d.jobs[0]));
  await d.submit("");
  assert.equal(d.first[0], null);
  await d.submit('{"drills":[],"drills":["abcde"],"witnesses":["ABCDEFG"]}');
  assert.equal(d.first[0].score.reason, "malformed");
  await d.submit('{"drills":["abcde"],"witnesses":["ABCDEFG"]}');
  assert.match(d.shown("result"), /Practice edit/);
  await d.click("first");
  assert.equal(d.get("reply").value, d.first[0].raw);
  await d.click("save");
  const file = await d.blobs[0].text();
  await d.resume(file);
  assert.match(d.shown("resumed"), /fresh tab/);
  const next = await desk();
  await next.resume(JSON.stringify({...JSON.parse(file), seed:123}));
  assert.ok(next.first.every(x => x === null));
  await next.resume(file);
  assert.equal(next.first[0].score.reason, "malformed");
  assert.match(next.shown("job"), /2 of 8/);
});

test("all eight practice certificates and incorrect alternatives agree with Python", async () => {
  const data = JSON.parse(execFileSync("python3", ["-BS", "-c", `
from iraa.drills.cases import assignments
from iraa.drills.task import mark
from iraa.dispatch_practice import DEFAULT,seeds
import json
tasks=assignments(seeds(DEFAULT))
def rows(i,t):
    raw=[t.solution.raw(),tasks[(i+4)%8].solution.raw(),b'{}']
    return [[r.decode(),mark(t.day,r)] for r in raw]
print(json.dumps([rows(i,t) for i,t in enumerate(tasks)]))
`], {encoding:"utf8"}));
  const d = await desk();
  const saved = d.saveData();
  for (const [i, rows] of data.entries()) {
    for (const [raw, expected] of rows) {
      const result = await d.checkRehearsals(d.jobs[i], raw);
      assert.deepEqual(plain(result.score), expected);
    }
    saved.replies[i] = rows[0][0];
  }
  await d.resume(JSON.stringify(saved));
  assert.match(d.shown("progress"), /4 pairs passed/);
  assert.deepEqual(plain(d.saveData()), plain(saved));
});
