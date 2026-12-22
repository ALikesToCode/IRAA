import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import test from "node:test";
import { runInNewContext } from "node:vm";

const html = execFileSync("python3",["-B","-c",
  "from pathlib import Path;from iraa.compare import render;print(render(Path('docs')),end='')"
], {encoding:"utf8",maxBuffer:6_000_000});
const [, code] = html.match(/<script>([\s\S]*?)<\/script>/);
const [, json] = html.match(/<script type="application\/json" id="study">(.*?)<\/script>/);
const data = JSON.parse(json);
const plain = x => JSON.parse(JSON.stringify(x));

function correct(kit) {
  return kit.forms.map(form => JSON.stringify(Object.fromEntries(Object.entries(form.tasks)
    .map(([id,t]) => [id, {writes: Object.entries(t.goals.at(-1)).map(([key,value]) =>
      ({key,value})),status:"done",reason:"none"}]))));
}

// Execute the exact export, using only the DOM features the page needs.
function page() {
  const elements = new Map();
  const copied = [];
  const downloads = [];
  const make = tag => ({
    tag, textContent:"", dataset:{}, attrs:{}, children:[], events:{}, value:"",
    append(...items) {
      this.children.push(...items);
      for (const x of items) if (x.id) elements.set(x.id,x);
    },
    replaceChildren(...items) { this.children=[];this.append(...items); },
    get childElementCount() {return this.children.length;},
    setAttribute(k,v) {this.attrs[k]=v;},
    removeAttribute(k) {delete this.attrs[k];},
    addEventListener(event,fn) {this.events[event]=fn;},
    querySelector(s) {
      assert.equal(s,'[aria-pressed="true"]');
      return this.children.find(n=>n.attrs["aria-pressed"]==="true");
    },
    click() {if (this.events.click) return this.events.click();},
    remove(){},select(){this.selected=true;},focus(){this.focused=true;}
  });
  const nav = [...html.matchAll(/data-role="([a-z_]+)"/g)].map(([,role]) =>
    Object.assign(make("button"), {dataset:{role}}));
  for (const [,tag,id] of html.matchAll(/<([a-z0-9]+)[^>]+\bid="([^"]+)"/g)) elements.set(id,make(tag));
  const get = id => {assert.ok(elements.has(id),id);return elements.get(id);};
  get("study").textContent=json;
  const clipboard = {writeText:async text=>copied.push(text)};
  const document = {getElementById:get,createElement:make,querySelectorAll:()=>nav,body:make("body")};
  const URL = {createObjectURL: b => {downloads.push(b);return "blob:local";},revokeObjectURL:()=>{}};
  const api=runInNewContext(code+"\n;({summarize,scoreLocal,scoreExport,drawRole,drawTest,submitLocal,trials})",
    {document,Blob,URL,navigator:{clipboard},setTimeout:fn=>fn()});
  const enter = raw => raw.forEach((text,i) => {
    const field=get("input-"+i);
    field.value=text;
    field.events.input();
  });
  const choose=role=>nav.find(b=>b.dataset.role===role).click();
  return {get,nav,choose,copied,downloads,enter,clipboard,...api};
}

test("published score filters use full sample coverage and include costs only for displayed settings",()=>{
  assert.ok(html.includes("script-src 'sha256-"+createHash("sha256").update(code).digest("base64")+"'"));
  const {get,choose}=page();
  choose("worker");
  const pairs=()=>get("chart").children.map(row=>row.children[1].children[0].textContent);
  assert.deepEqual(pairs(),["17/18","18/18","18/18","17/18","12/18"]);
  assert.equal(get("usage").children.length,5);
  get("only").checked=true;get("only").events.change();
  assert.deepEqual(pairs(),["17/18","18/18","18/18"]);
  assert.equal(get("usage").children.length,3);
  get("sample").value="desk-9371";get("sample").events.change();
  assert.deepEqual(pairs(),["6/6","6/6","6/6","6/6","4/6"]);
  choose("reviewer");
  assert.deepEqual(pairs(),["23/24","24/24","24/24"]);
  choose("research");
  assert.deepEqual(pairs(),Array(5).fill("12/12"));
  assert.equal(get("scope").hidden,true);
});

test("independent prompts preserve drafts across role changes, reject swapped IDs and keep first scores",async()=>{
  const {get,choose,enter,copied,trials,downloads,clipboard}=page();
  choose("worker");
  const sample = data.samples.find(s=>s.id==="desk-9311");
  const expected=correct(sample.kit);
  for (const el of get("chats").children) await el.children[0].children[1].click();
  assert.deepEqual(copied,sample.kit.forms.map(f=>f.prompt));
  clipboard.writeText=async()=>{throw new Error("disabled");};
  const block=get("chats").children[0];
  await block.children[0].children[1].click();
  assert.ok(block.children[2].open && block.children[2].children[1].selected);
  enter([expected[0],""]);
  choose("reviewer");choose("worker");
  assert.equal(get("input-0").value,expected[0]);
  get("grade").click();
  assert.equal(get("input-1").attrs["aria-invalid"],"true");
  assert.equal(trials.size,0);
  enter([...expected].reverse());get("grade").click();
  assert.equal(get("input-0").attrs["aria-invalid"],"true");
  assert.equal(trials.size,0);
  enter(expected);get("grade").click();
  assert.equal(get("sample").value,sample.id);
  assert.equal(trials.size,1);
  assert.equal(get("chart").children.length,6);
  assert.equal(get("local").focused,true);
  assert.equal(get("grade").hidden,true);
  get("grade").click();
  assert.equal(trials.get(sample.id).totals.pairs_verified,6);
  get("sample").value="all";get("sample").events.change();
  assert.equal(get("chart").children.length,5);
  assert.match(get("procedures").textContent,/1\/3 complete/);
  get("save").click();
  const text=await downloads[0].text();
  assert.doesNotMatch(text,/"(?:tasks|writes|answers|goals|items|prompt|fields|response|request)"/);
  const [record]=JSON.parse(text).samples;
  assert.equal(record.manifest_sha256,sample.kit.manifest_sha256);
  assert.equal(record.totals.pairs_verified,6);
  assert.deepEqual(record.missed_pairs,[]);
});

test("scores and miss lists are tied to each matched sample, with no cross-source pooling",()=>{
  const {scoreLocal,summarize}=page();
  assert.equal(summarize("worker",[]),null);
  for (const {kit,scores} of data.samples) {
    const original=correct(kit);
    const full=scoreLocal(kit,original);
    assert.equal(full.totals.pairs_verified, Object.keys(kit.titles).length);
    assert.deepEqual(plain(full.misses),[]);
    const raw=JSON.parse(original[0]);
    const id=Object.keys(raw)[0];
    raw[id].writes.push({key:"archive",value:"PRIVATE MARKER"});
    const score=scoreLocal(kit,[JSON.stringify(raw),...original.slice(1)]);
    assert.equal(score.totals.damaged,1);
    assert.equal(score.totals.pairs_verified,full.totals.pairs_verified-1);
    assert.deepEqual(plain(score.misses),[kit.titles[kit.forms[0].tasks[id].workflow]]);
    assert.doesNotMatch(JSON.stringify(score),/PRIVATE MARKER/);
    assert.equal(summarize(kit.role,[score,null]),null);
    assert.equal(summarize(kit.role,[score]).elapsed_ms,null);
    assert.throws(()=>summarize(kit.role,[score,scores.astra]),/Mixed/);
    assert.throws(()=>summarize(kit.role,[{totals:{}}]),/Incomplete/);
    assert.throws(()=>scoreLocal(kit,[]));
  }
});
