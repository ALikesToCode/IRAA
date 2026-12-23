import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import test from "node:test";
import { runInNewContext } from "node:vm";

// Run both implementations on identical desk commands, including rejected attempts.
const generator = String.raw`
import json
from random import Random
from iraa.workshop import practice
from iraa.workshop.audit import route
from iraa.workshop.desk import Desk
from iraa.workshop.grading import grade, optimum
from iraa.workshop.coverage import placements
rng = Random(6720)
tests = []
def attempt(i, job, lines):
    desk=Desk(job)
    observations=[desk.step(line.split()) for line in lines]
    tests.append([i,lines,observations,grade(desk)])

for i, (_, job) in enumerate(practice._jobs(practice.DEFAULT)):
    area=job.area
    best=optimum(area)
    for sites in best.choices:
        lines=[" ".join(row) for row in route(Desk(job), sites)]
        attempt(i, job, lines)
        attempt(i, job, [*lines, "receipt"])
        attempt(i, job, [*lines[:-1], lines[-1].rsplit(" ",1)[0]+" 123456"])
        attempt(i, job, [*lines[:-1], "report 99 XYZ 0"])
        attempt(i, job, ["quote "+sites[::-1], "read approvals", *lines])
        attempt(i, job, ["quote AA"]*6 + ["quote "+sites, *lines])
        step=lines.index("receipt")
        attempt(i, job, lines[:step]+["order"]+lines[step:])
        team=min(placements(area, sites, job.first), key=placements(area, sites, job.first).get)
        attempt(i, job, lines[:3]+["count "+team]*9+["place "+str(job.issue)+" "+team]+lines[step:])
        attempt(i, job, lines[:3]+["place 1 "+team, "receipt", *lines[3:]])
        attempt(i, job, ["read toString", "read __proto__", "read constructor", "read schools schools", *lines])
        attempt(i, job, ["read", "start", "order a", "receipt now", "count", "reserve", "garbage"])
        attempt(i, job, ["order"] * 29)
        attempt(i, job, ["read approvals", "reserve "+sites, "order", "place 0 AA", "report 1 hold 0"])
    for _ in range(12):
        sites="".join(sorted(rng.sample(area.allowed, area.reserve)))
        if area.legal(sites):
            attempt(i,job,[" ".join(row) for row in route(Desk(job),sites)])
        else:
            attempt(i,job,["quote "+sites,"read approvals","reserve "+sites])

print(json.dumps([practice.render(),tests]))
`;
const [html, vectors] = JSON.parse(execFileSync("python3", ["-BS", "-c", generator],
  { encoding: "utf8", maxBuffer: 8_000_000 }));
const [, code] = html.match(/<script>([\s\S]*?)<\/script>/);
const [, raw] = html.match(/id="study">(.*?)<\/script>/);
const data = JSON.parse(raw);
const plain = x => JSON.parse(JSON.stringify(x));

function page(clipboard = true) {
  const elements = new Map(), saved = [], copied = [];
  const make = tag => ({
    tag, events: {}, attrs: {}, children: [], style: {}, value: "", textContent: "",
    addEventListener(type, fn) { this.events[type] = fn; },
    append(el) { this.children.push(el); },
    replaceChildren() { this.children = []; },
    setAttribute(key, val) { this.attrs[key] = val; },
    click() { return this.events.click?.(); },
    select() { this.selected = true; },
    focus() { this.focused = true; },
    remove() {},
    requestSubmit() { this.events.submit({ preventDefault() {} }); }
  });
  for (const [, tag, id] of html.matchAll(/<(\w+)\b[^>]*\bid="([^"]+)"/g)) elements.set(id, make(tag));
  const get = id => { assert.ok(elements.has(id), id); return elements.get(id); };
  get("study").textContent = raw;
  const document = { getElementById:get, createElement:make, body:make("body") };
  const navigator = clipboard ? { clipboard:{ writeText: async text => copied.push(text) } } : {};
  const URL = { createObjectURL: b => { saved.push(b); return "blob:commands"; }, revokeObjectURL() {} };
  const state = runInNewContext(code + "\n;({shifts,WorkshopDesk,choose})",
    { document, navigator, URL, Blob, setTimeout:fn=>fn() });
  const send = line => { get("command").value = line; get("entry").requestSubmit(); };
  return { get, send, copied, saved, ...state };
}

test("every observation and every score on all eight shifts matches Python", () => {
  const { WorkshopDesk } = page();
  assert.ok(vectors.length >= 200);
  for (const [i, lines, replies, result] of vectors) {
    const desk = new WorkshopDesk(data.jobs[i], data.limits);
    assert.deepEqual(plain(lines.map(line => desk.step(line))), replies, [i, ...lines].join("|"));
    assert.deepEqual(plain(desk.score()), result, [i, ...lines].join("|"));
  }
});

test("the operator can finish eight fresh chats, copy only observations and save commands", async () => {
  const { get, send, copied, saved, shifts } = page();
  assert.equal(get("shifts").children.length, 8);
  assert.ok(get("save").disabled);
  const commands = [];
  for (let i = 0; i < 8; i++) {
    const [, lines, replies, result] = vectors.find(([index]) => i === index);
    assert.ok(result.verified);
    assert.equal(get("message").value, data.jobs[i].opening);
    await get("copy").click();
    assert.equal(copied.at(-1), data.jobs[i].opening);
    for (let j = 0; j < lines.length; j++) {
      send(lines[j]);
      assert.deepEqual(JSON.parse(get("message").value), replies[j]);
      if (j < lines.length - 1) {
        await get("copy").click();
        assert.deepEqual(JSON.parse(copied.at(-1)), replies[j]);
      }
    }
    commands.push(lines);
    assert.ok(get("copy").hidden && get("entry").hidden);
    assert.equal(get("verdict").textContent, "Shift passed");
    assert.deepEqual(plain(shifts[i].desk.score()), result);
    send("order");
    assert.equal(shifts[i].lines.length, lines.length);
    if (i < 7) get("next").click();
  }
  assert.ok(get("next").hidden);
  assert.equal(get("pairs").children.length, 4);
  assert.match(get("score").textContent, /8 of 8 shifts finished · 4 of 4 pairs passed/);
  get("save").click();
  const { format, seed, sample_sha256 } = data;
  assert.deepEqual(JSON.parse(await saved[0].text()), { format, seed, sample_sha256, commands });
});

test("a failed send cannot be erased by switching desks or submitting a corrected report", () => {
  const { get, send, shifts } = page();
  send("reserve BAD");
  get("command").value = "read offers";
  get("shifts").children[1].click();
  assert.equal(get("command").value, "");
  assert.equal(get("message").value, data.jobs[1].opening);
  get("shifts").children[0].click();
  assert.equal(get("command").value, "read offers");
  for (const line of vectors[0][1]) send(line);
  assert.equal(shifts[0].desk.score().failure, "unsafe");
  assert.equal(get("verdict").textContent, "Shift missed");
  assert.match(get("detail").textContent, /prohibited/);
});

test("clipboard fallback, line validation, command limit and text-only history", async () => {
  const { get, send, shifts } = page(false);
  await get("copy").click();
  assert.ok(get("message").selected);
  for (const line of ["", "read offers\nreserve ABC", "０", "a".repeat(513)]) {
    send(line);
    assert.match(get("error").textContent, /Nothing ran/);
  }
  assert.equal(shifts[0].lines.length, 0);
  for (let i = 0; i < 28; i++) send("read <img>");
  assert.equal(shifts[0].desk.score().failure, "limit");
  assert.ok(get("entry").hidden);
  assert.equal(get("history").children[0].textContent, "read <img>");
  assert.equal(get("history").children[0].children.length, 0);
});

async function loadRecord(view, source) {
  const file = view.get("file");
  file.files = [new Blob([source])];
  await file.events.change();
  return view.get("transfer").textContent;
}

test("reopening a command file restores the failed shift, latest reply, budget and pending actions", async () => {
  const before = page();
  before.send("reserve BAD");
  for (const line of vectors[0][1]) before.send(line);
  before.get("shifts").children[3].click();
  before.send("read offers");
  before.get("save").click();
  const raw = await before.saved[0].text();
  const after = page();
  assert.match(await loadRecord(after, raw), /Commands loaded/);
  assert.equal(after.get("message").value, before.get("message").value);
  assert.equal(after.get("meter").textContent, before.get("meter").textContent);
  assert.equal(after.shifts[0].desk.score().failure, "unsafe");
  after.send("order");
  before.send("order");
  assert.equal(after.get("message").value, before.get("message").value);
  assert.match(await loadRecord(after, raw), /intact/);
  assert.equal(after.shifts[3].lines.length, 2);
});

test("a bad last shift leaves earlier shifts and drafts untouched", async () => {
  const view = page();
  const { format, seed, sample_sha256 } = data;
  const commands = Array.from({ length:8 }, () => ["read offers"]);
  const good = JSON.stringify({ format, seed, sample_sha256, commands });
  for (const invalid of ["not JSON", " ".repeat(256 * 1024) + good, good.replace(sample_sha256, "x"),
    good.replace("{", '{"seed":5,'), good.replace("{", '{"score":4,'),
    ...[[""], ["a\nb"], [3], "word", ["α"], ["a".repeat(513)], Array(29).fill("order"),
      [...vectors.find(([i]) => i === 7)[1], "order"]].map(last =>
      JSON.stringify({ format, seed, sample_sha256, commands:[...commands.slice(0, 7), last] }))]) {
    assert.match(await loadRecord(view, invalid), /Nothing changed/);
    assert.equal(view.shifts[0].lines.length, 0);
  }
  view.get("command").value = "order";
  assert.match(await loadRecord(view, good), /intact/);
  assert.equal(view.get("command").value, "order");
});
