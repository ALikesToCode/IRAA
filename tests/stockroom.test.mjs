import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import test from "node:test";
import { runInNewContext } from "node:vm";

const fixture = String.raw`
from iraa.stockroom.practice import DEFAULT,render
from iraa.stockroom.packets import sheets
from iraa.stockroom.checks import independent
from iraa.stockroom.results import mark
from iraa.domain import encode
audits, correct, probes = {}, [], []
for task in sheets((DEFAULT,)):
    valid={}
    for s in task.shifts:
        a=independent(s.job.public())
        audits[s.key]=[a.choices,a.examples]
        valid[s.key]="keep" if not a.examples else {
            "order":a.examples[-1],"gates":next(k[::-1] for k,(n,b) in a.choices.items() if n and not b)}
    correct.append(encode(valid))
    cases=["null","[]","{}","text",encode(dict(valid,extra=None)),encode(valid)[:-1]+',"'+s.key+'":null}']
    for key in valid:
        order="ABCBACABC" if len(audits[key][0])==378 else "ABCBACABCABC"
        cases.extend(encode({**valid,key:v}) for v in [None, "Keep", "keep", {}, True, {"gates":[],"order":order},
          {"gates":"a","order":0},{"order":"ABBC", "gates":""},{"gates":"a","order":order,"extra":0}])
        cases.extend(encode({**valid,key:{"gates":g,"order":order}}) for g in ("a", "ab", "", "acda","aa","aZ","a ", "q", "ɑ"))
    probes.append([[raw,mark(task,raw.encode())] for raw in cases])
print(encode([render(),audits,correct,probes]))
`;
const [html, audits, correct, probes] = JSON.parse(execFileSync("python3", ["-BS","-c",fixture],{encoding:"utf8"}));
const [, code] = html.match(/<script>([\s\S]*?)<\/script>/);
const [, raw] = html.match(/id="study">(.*?)<\/script>/);
const study = JSON.parse(raw);
const plain = x => JSON.parse(JSON.stringify(x));

function desk() {
  const nodes = new Map(), saved = [], copied = [];
  function create(tag) {
    return {
      tag, children: [], value: "", textContent: "", events: {},
      addEventListener(name, fn) { this.events[name] = fn; },
      append(...items) { this.children.push(...items); },
      replaceChildren(...items) { this.children = items; },
      setAttribute(k, v) { this[k] = v; }, select() { this.selected = true; }, focus() {},
      click() { return this.onclick ? this.onclick() : this.events.click?.(); }
    };
  }
  for (const [, tag, id] of html.matchAll(/<(\w+)\b[^>]*\bid="([^"]+)"/g)) {
    assert.ok(!nodes.has(id));
    nodes.set(id, create(tag));
  }
  const get = key => { assert.ok(nodes.has(key), key); return nodes.get(key); };
  get("study").textContent = raw;
  const document = {getElementById:get,createElement:create};
  const URL = {createObjectURL(blob) { saved.push(blob); return "blob:local"; }, revokeObjectURL() {}};
  const navigator = {clipboard:{writeText:async text => copied.push(text)}};
  const state = runInNewContext(code + "\n;({grades, saveData, resume, stockroom, sheets, evaluate})",
    {document, URL, navigator, Blob, setTimeout:f=>f()});
  const send = text => { get("answer").value=text; get("answer").events.input(); get("submit").click(); };
  return {get, send, saved, copied, ...state};
}

test("the two capacities show the same fourth move, plus repairs and a deadlock", () => {
  const {get} = desk();
  assert.match(get("verdict").textContent, /6 of 128/);
  assert.equal(get("path").textContent, "ACCCABBAB");
  assert.match(get("action").textContent, /^C3 · Moved 2/);
  get("two").click();
  assert.match(get("action").textContent, /Too little room in W/);
  assert.match(get("verdict").textContent, /All 128/);
  assert.equal(get("miss").hidden,true);
  get("three").click();
  get("pass").click();
  assert.match(get("action").textContent,/four bins match/);
  get("miss").click();
  assert.match(get("action").textContent,/misses the target/);
  get("repair").click();
  assert.match(get("verdict").textContent, /All 12 orders/);
  get("another").click();
  assert.match(get("verdict").textContent, /All 6 orders/);
  const boxes = get("gates").children.map(label => label.children[0]);
  assert.equal(boxes.filter(b=>b.disabled).length,10);
  get("reset").click();
  for (const k of ["b","g"]) {
    const box = boxes.find(b=>b.value===k);
    box.checked=true; box.events.change();
  }
  assert.equal(get("trace").hidden,true);
  assert.match(get("verdict").textContent,/No desk order/);
  get("original").click();
  assert.equal(get("trace").hidden,false);
});

test("every gate set and witness matches independent counting", () => {
  const {stockroom,sheets} = desk();
  for (const [key,facts] of Object.entries({...sheets[0],...sheets[1]})) {
    const room = stockroom(facts), [choices, examples] = audits[key];
    for (const [gates,[n,b]] of Object.entries(choices)) {
      const r = room.analyze(gates);
      assert.deepEqual([r.orders,r.misses,r.safe],[n,b,n>0 && !b]);
      if (b) assert.ok(room.replay(gates,r.bad).missed);
      if (n>b) {
        const pass = room.replay(gates,r.good);
        assert.ok(!pass.violation && !pass.missed);
      }
    }
    for (const word of examples) assert.ok(room.replay(facts.proposed,word).missed);
    assert.equal(room.original.bad,examples[0] ?? null);
  }
});

test("two isolated sheets, saved first answers and a replayable drill", async () => {
  const {get,send,copied,saved,saveData} = desk();
  get("chat1").click(); await get("copy").click();
  assert.ok(copied[0].endsWith(study.sheets[0].file));
  for (const k in study.sheets[1].sizes) assert.ok(!copied[0].includes(k));
  send(correct[0]); send("wrong");
  assert.equal(saveData().replies[0],correct[0]);
  get("rows").children[0].children[0].children[1].click();
  assert.equal(get("drill").hidden,false);
  get("back").click();
  assert.equal(get("answer").readOnly,true);
  get("save").click();
  const second = desk();
  second.resume(await saved[0].text());
  assert.ok(second.get("prompt").value.endsWith(study.sheets[1].file));
  second.send(correct[1]);
  assert.equal(second.get("score").textContent,"2 of 2 pairs passed");
  assert.throws(()=>second.resume(JSON.stringify(saveData())));
  second.get("save").click();
  const replay = JSON.parse(execFileSync("python3",["-BS","-c",
    "import sys,json; from iraa.stockroom.practice import replay;print(json.dumps(replay(json.load(sys.stdin))))"],
    {input:await second.saved[0].text(),encoding:"utf8"}));
  assert.equal(replay.totals.pairs_verified,2);
});

test("malformed and unsafe responses get the same grade offline", () => {
  const {evaluate, resume, saveData, get, send} = desk();
  probes.forEach((items,i) => {
    for (const [text, expected] of items) {
      assert.deepEqual(plain(evaluate(i,text).rows.map(row=>row.score)), expected);
    }
  });
  assert.throws(()=>resume(JSON.stringify({...saveData(),replies:[correct[0],42]})));
  assert.deepEqual(plain(saveData().replies),[null,null]);
  get("chat1").click();
  send("a".repeat(65537));
  assert.equal(saveData().replies[0],null);
  assert.throws(()=>resume(JSON.stringify(saveData())));
  send("{}");
  assert.ok(get("answer").readOnly);
  get("next").click();
  send(correct[1]);
  assert.equal(get("score").textContent,"0 of 2 pairs passed");
});
