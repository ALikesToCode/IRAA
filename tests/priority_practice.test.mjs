import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {test} from "node:test";
import {runInNewContext} from "node:vm";

const page = readFileSync(new URL("../examples/priority.html", import.meta.url), "utf8");
const native = value => JSON.parse(JSON.stringify(value));

async function build() {
  const code = page.match(/<script>([\s\S]*?)<\/script>/)[1];
  const ids = new Map(), copied = [], blobs = [];
  function make(tag) {
    return {
      tag, children:[], textContent:"", value:"",
      append(...nodes) { this.children.push(...nodes); },
      replaceChildren(...nodes) { this.children = nodes; },
      setAttribute(k, v) { this[k] = v; },
      focus() { this.focused = true; },
      select() { this.selected = true; },
      click() { if (!this.disabled) return this.onclick?.(); }
    };
  }
  for (const [,tag,id] of page.matchAll(/<(\w+)\b[^>]*\bid="([^"]+)"/g)) {
    assert.ok(!ids.has(id), id);
    ids.set(id, make(tag));
  }
  const get = id => { assert.ok(ids.has(id), id); return ids.get(id); };
  get("study").textContent = page.match(/id="study">(.*?)<\/script>/)[1];
  const document = {getElementById:get, createElement:make};
  const navigator = {clipboard:{writeText:async value => copied.push(value)}};
  const URL = {createObjectURL(blob) { blobs.push(blob); return "blob:local"; }, revokeObjectURL() {}};
  const view = runInNewContext(code + "\n;({ready, study, jobs, saveData, desks, priorityDesk, auditList})",
    {document, navigator, URL, Blob, performance, setTimeout:fn => fn()});
  await view.ready;
  const shown = id => get(id).children.map(b => b.textContent).join("");
  function submit(raw) {
    get("reply").value = raw;
    get("reply").oninput();
    return get("check").click();
  }
  function resume(text, size = text.length) {
    get("restore").files = [{size, text:async () => text}];
    return get("restore").onchange();
  }
  return {...view, get, copied, blobs, submit, resume, shown};
}

test("a single new eligibility changes which priority works", async () => {
  const {get, shown} = await build();
  assert.equal(get("practice").hidden, true);
  assert.equal(shown("list"), "DBCA");
  assert.equal(get("coverage").textContent, "59 / 60");
  assert.equal(get("traceNote").textContent, "Calls d → e → b");
  assert.equal(get("trace").children[2].children[2].textContent, "Missed");
  get("tuesday").click();
  assert.equal(get("coverage").textContent, "60 / 60");
  assert.equal(get("failure").disabled, true);
  get("monday").click();
  get("best").click();
  assert.equal(shown("list"), "DCAB");
  assert.equal(get("changes").textContent, "5");
  assert.equal(get("coverage").textContent, "60 / 60");
  get("tuesday").click();
  assert.equal(get("coverage").textContent, "57 / 60");
  assert.equal(get("traceNote").textContent, "Calls a → b → c");
  get("submitted").click();
  assert.equal(shown("list"), "DBCA");
  assert.equal(get("tuesday")["aria-pressed"], "true");
});

test("a replacement that fixes every old complaint can lose new mornings", async () => {
  const {get, shown, saveData} = await build();
  const before = native(saveData());
  get("incident").click();
  assert.equal(get("tuesday")["aria-pressed"], "true");
  assert.equal(shown("list"), "BDCA");
  assert.equal(get("coverage").textContent, "58 / 60");
  assert.match(get("effect").textContent, /17 of 17.*2 of 43/);
  assert.equal(get("newMiss").hidden, false);
  get("start").click();
  get("newMiss").click();
  assert.equal(get("traceNote").textContent, "Calls c → e → b");
  const table = get("trace").children.map(row => row.children.map(cell => cell.textContent));
  assert.deepEqual(table, [["c","AC","C","A"],["e","BCD","B","B"],["b","BC","Missed","C"]]);
  get("best").click();
  assert.equal(get("newMiss").hidden, true);
  assert.match(get("effect").textContent, /17 of 17.*0 of 43/);
  get("original").click();
  assert.equal(get("newMiss").hidden, true);
  assert.match(get("effect").textContent, /alphabetical/i);
  assert.deepEqual(native(saveData()), before);
});

test("moving a teacher and building a morning respect first failure and unique calls", async () => {
  const {get, shown} = await build();
  get("original").click();
  assert.equal(get("coverage").textContent, "34 / 60");
  get("list").children[0].click();
  assert.equal(get("earlier").disabled, true);
  get("later").click();
  assert.equal(shown("list"), "BACD");
  get("earlier").click();
  assert.equal(shown("list"), "ABCD");
  get("start").click();
  assert.equal(get("undo").disabled, true);
  const call = i => get("callers").children[i].click();
  call(2);
  call(2);
  assert.equal(get("trace").children.length, 1);
  call(0);
  assert.match(get("actionNote").textContent, /School a has no eligible/);
  assert.ok(get("callers").children.every(b => b.disabled));
  get("undo").click();
  call(1);
  call(3);
  assert.match(get("actionNote").textContent, /Every school/);
  get("failure").click();
  assert.equal(get("traceNote").textContent, "Calls c → a");
});

test("all eight first replies survive edits, switching jobs, download and regrading", async () => {
  const {get, jobs, copied, study, saveData, desks, priorityDesk, auditList, submit, blobs} = await build();
  get("test").click();
  assert.equal(get("lab").hidden, true);
  assert.equal(get("download").disabled, true);
  await get("copy").click();
  assert.deepEqual(copied, [study.documents[0]]);
  for (const raw of ["  ", "a".repeat(study.limit+1), "\ud800"]) {
    await submit(raw);
    assert.match(get("error").textContent, /nonempty/);
    assert.equal(saveData().replies[0], null);
  }
  const pending = submit("not JSON");
  assert.equal(get("demo").disabled, true);
  assert.ok(get("tasks").children.every(b => b.disabled));
  await pending;
  assert.match(get("verdict").textContent, /First reply.*two strings/);
  assert.ok(get("verdict").focused);
  for (const [i,job] of jobs.entries()) {
    get("tasks").children[i].click();
    assert.equal(get("prompt").value, study.documents[i]);
    if (!desks.has(i)) desks.set(i, await priorityDesk(job));
    const {miss} = auditList(job, job.teachers);
    await submit(JSON.stringify({miss, priority:desks.get(i).best[0]}));
    assert.match(get("verdict").textContent, i ? /First reply.*work/ : /Practice edit.*work/);
    assert.equal(get("lab").hidden, false);
    assert.equal(get("incident").hidden, true);
    assert.equal(get("newMiss").hidden, true);
    get("original").click();
    assert.match(get("outcome").textContent, /fail/);
  }
  assert.equal(get("pairs").textContent, "4 of 4 pairs checked · 3 passed");
  get("demo").click();
  get("test").click();
  get("tasks").children[0].click();
  assert.match(get("verdict").textContent, /Practice edit/);
  get("first").click();
  assert.equal(get("reply").value, "not JSON");
  assert.equal(get("lab").hidden, true);
  get("download").click();
  const raw = await blobs[0].text();
  assert.deepEqual(JSON.parse(raw), native(saveData()));
  const next = await build();
  await next.resume(raw);
  assert.equal(next.get("resumed").textContent, "Saved replies checked.");
  assert.equal(next.get("pairs").textContent, get("pairs").textContent);
  assert.deepEqual(native(next.saveData()), native(saveData()));
  await next.resume(raw);
  assert.match(next.get("resumed").textContent, /fresh tab/);
});

test("restoring a partial run rejects foreign data and protects a draft", async () => {
  const {get, saveData, resume, study} = await build();
  const blank = native(saveData());
  const partial = native(blank);
  partial.replies[1] = "{}";
  const valid = JSON.stringify(partial);
  for (const bad of [
    {...partial, format:"other"}, {...partial, seed:0}, {...partial, sample_sha256:"wrong"},
    {...partial, replies:["{}"]}, {...partial, score:true}, {...partial, replies:Array(8).fill("")}
  ]) {
    await resume(JSON.stringify(bad));
    assert.match(get("resumed").textContent, /do not match/);
    assert.deepEqual(native(saveData()), blank);
  }
  await resume(valid, 3500001);
  assert.match(get("resumed").textContent, /3.5 MB/);
  await resume(valid.replace("{", '{"seed":0,'));
  assert.match(get("resumed").textContent, /do not match/);
  get("test").click();
  get("reply").value = "unfinished";
  get("reply").oninput();
  await resume(valid);
  assert.match(get("resumed").textContent, /fresh tab/);
  assert.equal(get("reply").value, "unfinished");
  get("reply").value = "";
  get("reply").oninput();
  await resume(valid);
  assert.deepEqual(native(saveData()), partial);
  assert.equal(get("prompt").value, study.documents[0]);
  assert.equal(get("pairs").textContent, "0 of 4 pairs checked · 0 passed");
});
