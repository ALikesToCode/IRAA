import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import test from "node:test";
import {runInNewContext} from "node:vm";

const fixture=String.raw`
from iraa.domain import encode
from iraa.recall.practice import DEFAULT, render
from iraa.recall.packets import cases
from iraa.recall.mark import mark, shortcuts
from iraa.recall.audit import inspect
import json
probes=[]
for t in sorted(cases((DEFAULT,)),key=lambda t:t.size!="town"):
 a=inspect(t.view("archive"))
 target=t.target()
 samples=[encode(target),json.dumps(dict(reversed(target.items()))),*[encode(v) for v in shortcuts(t.book).values()],
   '[]','null','extra','{"R123": {},"R123":{}}','{"R123":{"S11":1,"\\u005311":2}}','{"R123":{"HQ":1}}',
   '{"R123":{"S12":2.0}}','{"R123":{"S12":true}}','{"R123":{"S12":1e1}}','{"R123":{"S12":1, "S13":0}}',
   '{"R123":{"S12":9007199254740993}}','{"R123":{"S12":3,"S13":"2"}}','{"R123":{"S12":-1}}',
   '{"__proto__":{"S12":1}}','{"R123":{"S12":1,"S13":2}}','{"R123":{"S12":1,"S13":[]}}']
 for k,locations in target.items():
    samples.append(encode({r:v for r,v in target.items() if r!=k}))
    for s,v in locations.items():
        samples.append(encode({**target,k:{**locations,s:v+1}}))
 expected=[]
 for reply in samples:
    g=mark(target,reply.encode())
    if g["valid"]:
        g.update(short=str(g["short"]),excess=str(g["excess"]))
    expected.append([reply,g])
 probes.append([target,a.parts,a.rejected,expected])
print(encode([render(),probes]))
`;
const [page,probes]=JSON.parse(execFileSync("python3",["-BS","-c",fixture],{encoding:"utf8",maxBuffer:8*1024*1024}));
const [,code]=page.match(/<script>([\s\S]*?)<\/script>/);
const [,record]=page.match(/id="study">(.*?)<\/script>/);
const plain=obj=>JSON.parse(JSON.stringify(obj));

function build() {
  const nodes=new Map(), copied=[], blobs=[];
  const create=tag=>({
    tag, events:{}, children:[], value:"", textContent:"",
    addEventListener(k,fn){this.events[k]=fn;},
    append(...list){this.children.push(...list);},
    replaceChildren(...list){this.children=list;},
    setAttribute(k,v){this[k]=v;},
    focus(){}, select(){this.selected=true;},
    click(){return this.events.click?.();}
  });
  for(const [,tag,id] of page.matchAll(/<(\w+)\b[^>]*\bid="([^"]+)"/g)){
    assert.ok(!nodes.has(id));nodes.set(id,create(tag));
  }
  const get=k=>{assert.ok(nodes.has(k),k);return nodes.get(k);};
  get("study").textContent=record;
  const document={getElementById:get,createElement:create};
  const navigator={clipboard:{writeText:async text=>copied.push(text)}};
  const URL={createObjectURL(blob){blobs.push(blob);return "blob:local";},revokeObjectURL(){}};
  const state=runInNewContext(code+"\n;({books,grades,checkList,saveData,resume,display})",
    {document,navigator,URL,Blob,setTimeout:f=>f()});
  const send=text=>{get("answer").value=text;get("answer").events.input();get("submit").click();};
  return {...state,send,get,copied,blobs};
}

test("every run resolves to the same drawings and rejected tickets as the independent audit",()=>{
  const {books,checkList}=build();
  let count=0;
  for (const [i,[target,parts,rejected,samples]] of probes.entries()){
    const book=books[i];
    assert.deepEqual(plain(book.target),target);
    for(const [k,r] of book.runs){
      assert.deepEqual(plain(r.drawings),parts[k]);
      assert.deepEqual(plain(r.moves.filter(t=>!t.moved).map(t=>t.ticket)),rejected[k]);
    }
    for(const [raw,python] of samples){
      const js=checkList(book.target,raw);
      for(const prop of ["valid","traced","verified","short","excess"])assert.equal(js[prop],python[prop],raw.slice(0,80));
      assert.equal(js.missing,python.missing_sites);assert.equal(js.extra,python.false_sites);
      count++;
    }
  }
  assert.ok(count>220);
});

test("only the selected prompt leaves the page and incorrect entries can be inspected",async()=>{
  const {get,send,blobs,copied,grades}=build();
  assert.equal(get("inspect").hidden,true);
  await get("copy").click();
  get("file").click();
  assert.equal(copied[0],await blobs[0].text());
  assert.match(copied[0],/LAYOUT L/);assert.doesNotMatch(copied[0],/sample_sha256|MOVE T|affected_runs/);
  send('{"R000":{"S11":1}}');
  assert.equal(get("inspect").hidden,false);
  assert.match(get("verdict").textContent,/differs/);
  get("choose").value="R000";get("choose").events.change();
  assert.match(get("exposure").textContent,/No such run/);
  send(JSON.stringify(probes[0][0]));
  assert.equal(grades[0].verified,false);
  get("next").click();
  assert.equal(get("answer").value,"");
  assert.equal(get("inspect").hidden,true);
  get("p2").click();
  assert.match(get("prompt").value,/MOVE T/);assert.doesNotMatch(get("prompt").value,/LAYOUT L/);
  send("not JSON");assert.match(get("verdict").textContent,/Invalid/);
});

test("the four results, drafts and first answers stay separate across a save",async()=>{
  const {display,get,send,saveData,blobs,resume}=build();
  get("answer").value="draft";get("answer").events.input();
  display(1);display(0);assert.equal(get("answer").value,"draft");
  assert.throws(()=>resume(JSON.stringify(saveData())));
  for(let i=0;i<8;i++){
    display(i);
    send(JSON.stringify(probes[i%4][0]));
    assert.ok(get("moves").children.length>0);
    assert.ok(get("parts").children.length>0);
  }
  assert.equal(get("pairs").children.filter(x=>x.textContent.endsWith("Passed")).length,4);
  get("save").click();
  const temp=build();
  assert.throws(()=>temp.resume(JSON.stringify({...saveData(),score:100})));
  assert.throws(()=>temp.resume(JSON.stringify({...saveData(),replies:[null]})));
  temp.resume(await blobs[0].text());
  assert.deepEqual(plain(temp.saveData()),plain(saveData()));
  assert.ok(temp.grades.every(g=>g.verified));
  assert.throws(()=>temp.resume(JSON.stringify(saveData())));
});
