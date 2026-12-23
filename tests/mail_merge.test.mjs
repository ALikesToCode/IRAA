import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import test from "node:test";
import {runInNewContext} from "node:vm";

const fixture=String.raw`
from iraa.domain import encode
from iraa.mail_merge.practice import DEFAULT,render
from iraa.mail_merge.cases import pair,SIZES,greedy,response
from iraa.mail_merge.desk import explain
from iraa.mail_merge.audit import independent
samples=[]
for i in range(len(SIZES)):
    twins=pair(DEFAULT+i,i)
    for j,t in enumerate(twins.jobs):
        truth=twins.plans[j]
        proposals=[truth,twins.plans[j^1],independent(t.document()).filters,greedy(t),(),
                   tuple((y[::-1],z[::-1]) for y,z in reversed(truth)),truth+truth]
        for pos in range(len(truth)):
            for replacement in [(),(truth[(pos+1)%len(truth)],),(("A","b"),)]:
                proposals.append(truth[:pos]+replacement+truth[pos+1:])
        raw=[response(plan).decode() for plan in proposals]
        raw+=['null','text','{}','{"filters":[],"filters":[]}','{"filters":[],"\\u0066ilters":[]}',
              '{"filters":["ab"]}','{"filters":null}','{"filters":[["A",1]]}','{"filters":[["Ａ","b"]]}',
              '{"filters":[],"__proto__":{}}','{"filters":[["A"," a"]]}','{"filters":[["AB","aa"]]}',
              '{"filters":[["A","z"]]}','{"filters":[["","a"]]}','{"filters":[["A","b"],[]]}']
        samples.append([[r,explain(t,r.encode())] for r in raw])
print(encode([render(),samples]))
`;
const [page,samples]=JSON.parse(execFileSync("python3",["-BS","-c",fixture],{encoding:"utf8",maxBuffer:8*1024*1024}));
const code=page.match(/<script>([\s\S]*?)<\/script>/)[1];
const record=page.match(/id="study">(.*?)<\/script>/)[1];
const native=obj=>JSON.parse(JSON.stringify(obj));

function build(){
  const ids=new Map(), copied=[], blobs=[];
  function make(tag) {
    return {
      tag, children:[], dataset:{}, value:"", textContent:"",
      append(...children){this.children.push(...children);},
      replaceChildren(...children){this.children=children;},
      setAttribute(key,v){this[key]=v;},
      querySelectorAll(type){
        return this.children.flatMap(child=>child.tag===type ? [child] : child.querySelectorAll(type));
      },
      querySelector(selector){return this.querySelectorAll("button").find(b=>b.dataset.code===selector.split('"')[1]);},
      focus(){this.focused=true;},select(){this.selected=true;},click(){return this.onclick?.();}
    };
  }
  for(const [,tag,id] of page.matchAll(/<(\w+)\b[^>]*\bid="([^"]+)"/g)){
    assert.ok(!ids.has(id));
    ids.set(id,make(tag));
  }
  const get=id=>{assert.ok(ids.has(id),id);return ids.get(id);};
  get("study").textContent=record;
  const document={getElementById:get,createElement:make};
  const URL={createObjectURL(blob){blobs.push(blob);return "blob:local";},revokeObjectURL(){}};
  const navigator={clipboard:{writeText:async text=>copied.push(text)}};
  const state=runInNewContext(code+"\n;({checkMail,saveData,resume,choose,jobs})",
    {document,URL,navigator,Blob,setTimeout:f=>f()});
  function send(raw){get("reply").value=raw;get("reply").oninput();get("check").click();}
  return {...state,get,send,copied,blobs};
}

test("every cell, copy count and matching filter agrees with the Python replay",()=>{
  const {jobs,checkMail}=build();
  let count=0;
  for (const [i,rows] of samples.entries()) {
    for (const [raw,target] of rows){
      assert.deepEqual(native(checkMail(jobs[i],raw)),target);
      count++;
    }
  }
  assert.equal(count,276);
});

test("preview filters hide actual problems and selecting a cell explains the full check",async()=>{
  const {get,send,copied,saveData}=build();
  await get("copy").click();
  assert.equal(copied[0],get("prompt").value);
  assert.ok(!copied[0].includes("signature")&&!copied[0].includes("sample_sha256"));
  send(samples[0][1][0]);
  assert.match(get("verdict").textContent,/Preview passed, full check failed/);
  assert.equal(get("matrix").querySelectorAll("button").length,81);
  get("next").click();
  assert.match(get("cell").textContent,/Outside the preview. Matching filters/);
  get("sampleOnly").click();
  assert.equal(get("matrix").querySelectorAll("button").length,18);
  assert.ok(get("next").hidden);
  get("full").click();
  const wrong=get("matrix").querySelectorAll("button").find(b=>b.className==="wrong");
  wrong.click();
  assert.ok(get("cell").textContent.includes(wrong.dataset.code));
  send(samples[0][0][0]);
  assert.match(get("verdict").textContent,/Edited copy · Every enrollment passed/);
  assert.equal(saveData().replies[0],samples[0][1][0]);
  get("first").click();
  assert.equal(get("reply").value,samples[0][1][0]);
});

test("download and resume preserve first attempts and never replace a draft",async()=>{
  const {get,choose,send,saveData,blobs}=build();
  send(" ");
  assert.equal(saveData().replies[0],null);
  for(const [i,rows] of samples.entries()) {
    choose(i);send(rows[0][0]);send("{}");
    assert.match(get("verdict").textContent,/rejected/);
  }
  assert.match(get("pairs").textContent,/3 passed/);
  get("download").click();
  const saved=await blobs[0].text();
  const temp=build();
  assert.throws(()=>temp.resume(JSON.stringify({...saveData(),score:6})));
  assert.throws(()=>temp.resume(JSON.stringify({...saveData(),replies:["bad"]})));
  temp.resume(saved);
  assert.deepEqual(native(temp.saveData()),native(saveData()));
  assert.match(temp.get("pairs").textContent,/3 passed/);
  assert.throws(()=>temp.resume(saved));
  const draft=build();
  draft.get("reply").value="work in progress";
  draft.get("reply").oninput();
  assert.throws(()=>draft.resume(saved));
  draft.choose(3);draft.choose(0);
  assert.equal(draft.get("reply").value,"work in progress");
});
