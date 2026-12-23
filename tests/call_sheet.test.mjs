import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import test from "node:test";
import { runInNewContext } from "node:vm";

const fixture = String.raw`
from iraa.call_sheet.checks import independent
from iraa.call_sheet.packets import sheets
from iraa.call_sheet.practice import DEFAULT, render
from iraa.call_sheet.results import mark
from iraa.domain import encode
times, answers, broken = {}, [], []
for s in sheets((DEFAULT,)):
    good = {}
    for t in s.trips:
        a = independent(t.roster.facts())
        times[t.key] = [a.first,a.handoffs]
        good[t.key] = min(k for k,cost in a.handoffs.items() if cost<=t.deadline)
    answers.append(encode(good))
    k=next(iter(good))
    cases=["[]","fence","{}","null",encode(dict(good,extra=0)),
           '{"x":null,"x":12}',encode(good)[:-1]+',"'+k+'":"ABC"}']
    cases += [encode({**good,k:v}) for v in [1,{},True,None,"ＡBB","DDD","aa","BBB ","AAZ"]]
    broken.append([[raw,mark(s,raw.encode())] for raw in cases])
print(encode([render(),times,answers,broken]))
`;
const [html, times, answers, broken] = JSON.parse(execFileSync("python3", ["-BS", "-c", fixture], {encoding: "utf8"}));
const [, code] = html.match(/<script>([\s\S]*?)<\/script>/);
const [, raw] = html.match(/id="study">(.*?)<\/script>/);
const data = JSON.parse(raw);
const plain = value => JSON.parse(JSON.stringify(value));

function openDesk() {
  const elements = new Map(), saved = [], copied = [];
  function make(tag) {
    return {
      tag, hidden: false, children: [], events: {}, value: "", textContent: "",
      append(...xs) { this.children.push(...xs); }, replaceChildren() { this.children.length = 0; },
      addEventListener(event, fn) { this.events[event] = fn; }, setAttribute(k,v) { this[k] = v; },
      focus() {}, select() { this.selected = true; }, click() { return this.events.click?.(); }
    };
  }
  for (const [, tag, id] of html.matchAll(/<(\w+)\b[^>]*\bid="([^"]+)"/g)) elements.set(id, make(tag));
  const get = id => { assert.ok(elements.has(id), id); return elements.get(id); };
  get("study").textContent = raw;
  const document = {getElementById: get, createElement: make};
  const navigator = {clipboard: {writeText: async text => copied.push(text)}};
  const URL = {createObjectURL(blob) { saved.push(blob); return "blob:local"; }, revokeObjectURL() {}};
  const state = runInNewContext(code + "\n;({grades,saveData,resume,planner,scoreSheet,sheets})",
    {document, URL, navigator, Blob, setTimeout: f => f()});
  const send = raw => { get("answer").value = raw; get("submit").click(); };
  return {...state, get, copied, saved, send};
}

test("each opening and one longest history agree with the independent timing check", () => {
  const {planner,sheets} = openDesk();
  let trials = 0;
  sheets.forEach((sheet,i) => {
    for (const [key,t] of Object.entries(sheet)) {
      const p = planner(i,key);
      const [first,moves] = times[key];
      for (const [calls,minutes] of Object.entries(moves)) {
        const result = p.grade(calls);
        assert.deepEqual(plain(result), {invalid:false, first_safe:first[calls[0]]<=t.deadline,
          verified:minutes<=t.deadline, minutes, overrun:Math.max(0,minutes-t.deadline)});
        const path = p.trace(calls);
        assert.equal(path.at(-1).elapsed,minutes);
        assert.equal(path[1].key,calls[0]);
        assert.equal(path[2].key,calls[1+path[1].bit]);
        assert.ok(path.at(-2).routes.length>1);
        assert.equal(path.at(-1).routes.length,1);
        trials++;
      }
    }
  });
  assert.equal(trials,1956);
});

test("changing one register can strand a bus and changing the handoff saves it", () => {
  const {get,saveData} = openDesk();
  assert.match(get("verdict").textContent,/ABB .*25 min.*On time/);
  get("new").click();
  assert.match(get("verdict").textContent,/ABB .*26 min.*1 min late/);
  assert.match(get("clock").textContent,/Possible stops/);
  get("steps").children.at(-1).click();
  assert.match(get("clock").textContent,/1 min late.*Dispatch/);
  get("dbc").click();
  assert.match(get("verdict").textContent,/DBC .*25 min.*On time/);
  get("first").value="C";
  get("first").events.change();
  assert.notEqual(get("one").value,"C");
  assert.deepEqual(plain(saveData().replies),[null,null]);
});

test("the two prompts are isolated and scored replies cannot be overwritten", async () => {
  const {get,send,copied,saved,saveData,grades} = openDesk();
  get("chat2").click();
  await get("copy").click();
  assert.ok(copied[0].endsWith(data.sheets[1].file));
  assert.ok(!copied[0].includes(data.sample_sha256));
  send(answers[1]);
  assert.equal(get("answer").readOnly,true);
  send("invalid");
  assert.equal(saveData().replies[1],answers[1]);
  get("rows").children[0].children[1].click();
  assert.equal(get("drill").hidden,false);
  get("back").click();
  assert.equal(get("exchange").hidden,false);
  get("save").click();
  const text = await saved[0].text();
  const next = openDesk();
  next.resume(text);
  next.send(answers[0]);
  assert.deepEqual(plain(next.saveData().replies),answers);
  assert.match(next.get("score").textContent,/3 of 3/);
  assert.equal(grades[0],null);
  assert.throws(() => next.resume(text));
});

test("malformed and incomplete answers have Python scores", () => {
  const {planner,sheets,scoreSheet} = openDesk();
  broken.forEach((lines,i) => {
    for (const [raw,expected] of lines) {
      const marked = scoreSheet(raw,sheets[i],k => planner(i,k));
      assert.deepEqual(plain(marked.rows.map(r => r.score)),expected);
    }
  });
});

test("large saves round-trip, and bad input leaves drafts and scores alone", () => {
  const {get, send, saveData, resume} = openDesk();
  get("chat1").click();
  send("");
  assert.equal(saveData().replies[0],null);
  const original = saveData();
  assert.throws(() => resume(JSON.stringify({...original, seed:0})));
  assert.throws(() => resume(JSON.stringify({...original,replies:[answers[0],42]})));
  assert.deepEqual(plain(saveData().replies),[null,null]);
  const large = JSON.stringify({...original,replies:[" ".repeat(65536),answers[1]]});
  get("answer").value = "part";
  get("answer").events.input();
  assert.throws(() => resume(large));
  const other = openDesk();
  other.resume(large);
  assert.deepEqual(plain(other.saveData()),JSON.parse(large));
  assert.match(other.get("score").textContent,/0 of 3/);
});
