import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

// Supply the same valid and damaged answers to the Python and offline JS graders.
const probes = JSON.parse(execFileSync("python3", ["-B", "-c", String.raw`
import json
from random import Random
from iraa import packets,review_kit
from iraa.domain import encode
rng=Random(822)
result=[]
for seed in [7,29,53,8501]:
    data=review_kit.dataset(seed)
    decks=packets.decks(seed,"reviewer")
    trials=[]
    for mode in ["correct","accept","reject","abstain","missing",*(["mixed"]*12)]:
        rows=[]
        raw=[]
        for deck in decks:
            reply={}
            for item in deck:
                value=mode
                if mode=="correct": value="accept" if item.correct else "reject"
                if mode=="mixed": value=rng.choice(["accept","reject","abstain","missing",1,None,False,[],{},'"}',"😀"])
                if value!="missing": reply[item.key]=value
            rows+=packets._evaluate(deck,reply,"reviewer")
            raw.append(encode(reply))
        trials.append([raw,packets._totals(rows,"reviewer")])
    result.append([data,trials])
print(json.dumps(result,ensure_ascii=False))
`], { encoding: "utf8", maxBuffer: 1_000_000 }));
const source = name => readFileSync(new URL("../iraa/" + name + ".js", import.meta.url), "utf8");
const code = ["kit_reply", "verdicts"].map(source).join("\n");
const { checkPackets, parseReply } = runInNewContext(code + "\n;({checkPackets,parseReply})");

test("all reviewer counters agree with the Python verifier", () => {
  for (const [data, trials] of probes) {
    for (const [answers, expected] of trials) {
      const result = checkPackets(data, answers);
      assert.deepEqual(JSON.parse(JSON.stringify(result.totals)), expected);
      assert.equal(result.results.length, 28);
    }
  }
});

test("a malformed envelope, repeated key or wrong deck is never silently repaired", () => {
  const [data,trials] = probes[0];
  const tasks = data.forms[0].tasks;
  const key = Object.keys(tasks)[0];
  const escaped = "\\u" + key.charCodeAt(0).toString(16).padStart(4,"0") + key.slice(1);
  for (const raw of [
    "", "[]", "null", "Here it is: {}", '{"__proto__":"accept"}',
    '{"' + key + '":"accept","' + escaped + '":"reject"}',
    '{"' + key + '":{"nested":1,"nested":2}}', '{"' + key + '":1e400}',
    '{"' + key + '":"\\ud800"}', trials[0][0][1], " ".repeat(65536)+"{}"
  ]) assert.throws(() => parseReply(raw,tasks));
});

test("the saved result includes verdicts but never echoes invalid strings or nested content", () => {
  const data = probes[0][0];
  const key = Object.keys(data.forms[0].tasks)[0];
  const raw = JSON.stringify({[key]: "<script>malformed</script>"});
  const report = checkPackets(data,[raw,"{}"]);
  assert.equal(report.totals.invalid,1);
  assert.equal(report.totals.missing,27);
  assert.doesNotMatch(JSON.stringify(report), /malformed/);
});

test("both chats are required and only the prompt is copied", async () => {
  const [data,trials] = probes[0];
  const clipboard = [];
  const create = () => ({
    children: [], events: {}, properties: {}, value: "", nodes: {},
    append(...items) { this.children.push(...items); },
    addEventListener(key, fn) { this.events[key] = fn; },
    querySelector(key) { return this.nodes[key] ??= create(); },
    setAttribute(key, value) { this.properties[key] = value; },
    removeAttribute(key) { delete this.properties[key]; },
    focus() { this.active = true; }
  });
  const root = create();
  const get = key => root.querySelector(key);
  get("data").textContent = JSON.stringify(data);
  get("form").content = { cloneNode: create };
  get("results").hidden = true;
  const app = ["kit_cards", "review_kit", "kit_submit"].map(source).join("\n");
  runInNewContext(code + "\n" + app, {
    document: { getElementById: get, createElement: create },
    navigator: { clipboard: { writeText: async text => clipboard.push(text) } }
  });
  const forms = get("forms").children;
  assert.equal(forms.length, 2);
  for (const form of forms) await form.querySelector(".copy").events.click();
  assert.deepEqual(clipboard, data.forms.map(f => f.prompt));
  for (const prompt of clipboard) assert.deepEqual(Object.keys(JSON.parse(prompt)),["instructions","items"]);
  const [replyA, replyB] = forms.map(form => form.querySelector(".response"));
  replyA.value = trials[0][0][0];
  replyA.events.input();
  get("score").events.click();
  assert.equal(get("results").hidden,true);
  assert.equal(get("jobs").children.length,0);
  assert.equal(replyB.properties["aria-invalid"],"true");
  replyB.value = trials[0][0][1];
  replyB.events.input();
  get("score").events.click();
  assert.equal(get("entry").hidden,true);
  assert.equal(get("results").hidden,false);
  assert.equal(get("jobs").children.length,14);
  assert.equal(get("stats").children[0].children[0].textContent,"14/14");
  assert.equal(get("heading").active,true);
});
