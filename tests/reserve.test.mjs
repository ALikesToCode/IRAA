import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import test from "node:test";
import {runInNewContext} from "node:vm";

const fixture=String.raw`
from iraa.domain import encode
from iraa.reserve.cases import assignments,first_available,prune
from iraa.reserve.desk import Plan,parse
from iraa.reserve.repair import additions
from iraa.reserve.practice import DEFAULT, render
from iraa.reserve.mark import mark
from iraa.reserve.witness import witness
from iraa.reserve.solver import solve,teacher_set
samples=[]
for t in assignments(tuple(range(DEFAULT,DEFAULT+4))):
    day,hold=t.day,t.hold
    rule=solve(day).policy(hold)
    plan=rule.sample(day)
    full=day.teachers
    proposals=[plan, Plan(plan.roster[::-1],plan.first),prune(day,rule),
        Plan(full,"".join(row[0] for row in rule.options(teacher_set(full)))),
        Plan(full,"-"*len(day.schools)), Plan(plan.roster+plan.roster[0],plan.first),
        first_available(day,plan.roster,specialist=True),first_available(day,plan.roster,specialist=False)]
    if hold:
        proposals.append(Plan(full[0],"-"*len(day.schools)))
    for i,options in enumerate(day.eligible):
        for action in options+"-":
            proposals.append(Plan(plan.roster,plan.first[:i]+action+plan.first[i+1:]))
    raw=[p.raw().decode() for p in proposals]
    raw+=['null','[]','text','{}','{"first":"A"}','{"roster":[],"first":""}',
          '{"roster":"A","roster":"B","first":"C"}',plan.raw().decode().replace("{",'{"\\u0066irst":"X",'),
          plan.raw().decode().replace("{",'{"__proto__":{},')]
    rows=[]
    for r in raw:
        score=mark(day,hold,r.encode())
        cost=additions(day,hold,parse(day,r.encode())) if score["paid"] is not None else None
        orders=witness(day,hold,r.encode())["orders"] if score["failed_openings"] else None
        rows.append([r,score,cost,orders])
    samples.append(rows)
print(encode([render(),samples]))
`;
const [page,samples]=JSON.parse(execFileSync("python3",["-BS","-c",fixture],{encoding:"utf8"}));
const native=obj=>JSON.parse(JSON.stringify(obj));

function build(html=page){
  const code=html.match(/<script>([\s\S]*?)<\/script>/)[1];
  const record=html.match(/id="study">(.*?)<\/script>/)[1];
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

      focus(){this.focused=true;},select(){this.selected=true;},click(){return this.onclick?.();}
    };
  }
  for(const [,tag,id] of html.matchAll(/<(\w+)\b[^>]*\bid="([^"]+)"/g)){
    assert.ok(!ids.has(id));
    ids.set(id,make(tag));
  }
  const get=id=>{assert.ok(ids.has(id),id);return ids.get(id);};
  get("study").textContent=record;
  const document={getElementById:get,createElement:make};
  const URL={createObjectURL(blob){blobs.push(blob);return "blob:local";},revokeObjectURL(){}};
  const navigator={clipboard:{writeText:async text=>copied.push(text)}};
  const state=runInNewContext(code+"\n;({reserveDesk,reserveRecovery,sharedDispatch,conflictOrders,checkReserve,saveData,resume,choose,jobs,study})",
    {document,URL,navigator,Blob,setTimeout:f=>f()});
  function send(raw){get("reply").value=raw;get("reply").oninput();get("check").click();}
  return {...state,get,send,copied,blobs};
}


test("every proposed change to a first move agrees with the Python solver",()=>{
  const {jobs,reserveDesk,checkReserve}=build();
  const reasons=new Set();
  for (const [i,rows] of samples.entries()) {
    const desk=reserveDesk(jobs[i]);
    for (const [raw,score] of rows) {
      assert.deepEqual(native(checkReserve(jobs[i],desk,raw)),score,raw);
      reasons.add(score.reason);
    }
  }
  assert.ok(["pass","malformed","prohibited","first","excess"].every(r=>reasons.has(r)));
});

test("rescue prices agree for the same roster with and without revised instructions",()=>{
  const {jobs,reserveDesk,reserveRecovery}=build();
  for (const [i,rows] of samples.entries()) {
    const desk=reserveDesk(jobs[i]);
    for (const [raw,,cost] of rows) {
      if (cost) assert.deepEqual(native(reserveRecovery(desk,JSON.parse(raw))),cost);
    }
  }
  const day={schools:"ab",fee:{A:2,B:3,C:7},eligible:{a:"AB",b:"AC"},calls:2,hold_allowed:false};
  const plan={roster:"A",first:"AA"};
  assert.deepEqual(native(reserveRecovery(reserveDesk(day),plan)),{revise:3,retain:10,premium:0});
  const {get,send}=build();
  get("demo").click();
  assert.match(get("detail").textContent,/instructions alone/);
  assert.match(get("detail").textContent,/even with every teacher/);
  get("demo").click();
  const losing=samples[0].find(([,score])=>score.reason==="first");
  assert.ok(losing);
  send(losing[0]);
  assert.match(get("detail").textContent,/instructions alone/);
  send("bad");
  assert.doesNotMatch(get("detail").textContent,/instructions alone/);
});

test("a legal but unsafe dispatch exposes the next caller, then a safe alternative",()=>{
  const {get,saveData}=build();
  get("demo").click();
  assert.match(get("verdict").textContent,/Example/);
  assert.equal(get("choices").children.length,3);
  get("choices").children[0].click();
  assert.match(get("caller").textContent,/School b calls.*No legal/);
  get("reset").click();
  get("choices").children[2].click();
  assert.match(get("caller").textContent,/Service guaranteed/);
  get("matrix").children[2].querySelectorAll("button")[0].click();
  assert.match(get("caller").textContent,/School b calls/);
  get("demo").click();
  assert.ok(get("reset").hidden);
  assert.ok(saveData().replies.every(r=>r===null));
});

test("holding a call requires two distinct teachers and spends the privilege",()=>{
  const {reserveDesk,checkReserve}=build();
  const job={schools:"abc",fee:{A:2,B:3,C:7},eligible:{a:"ABC",b:"A",c:"B"},calls:2,hold_allowed:true};
  const desk=reserveDesk(job), start=desk.start(desk.mask("AB"));
  const waiting=desk.moves(start,0).find(([code])=>code==="-")[1];
  assert.deepEqual(native(desk.moves(waiting,1).map(([code])=>code)),["BA"]);
  assert.deepEqual(native(desk.moves(waiting,2).map(([code])=>code)),["AB"]);
  assert.equal(desk.threat(waiting),-1);
  const normal={...job,hold_allowed:false};
  const scored=checkReserve(normal,reserveDesk(normal),'{"roster":"AB","first":"AAB"}');
  assert.equal(scored.hindsight,true);
  assert.equal(scored.reason,"roster");
  const longer=reserveDesk({...job,calls:3});
  const hold=longer.moves(longer.start(longer.mask("ABC")),0).find(([code])=>code==="-")[1];
  for (const [,after] of longer.moves(hold,1)) {
    assert.equal(after.hold,false);
    assert.equal(after.pending,-1);
    assert.equal(longer.moves(after,0).length,0);
    assert.ok(longer.moves(after,2).every(([action])=>action!=="-"));
  }
});

test("a pair of mornings can be possible separately yet incompatible",()=>{
  const {reserveDesk,sharedDispatch,conflictOrders,get,send,saveData}=build();
  assert.equal(get("explainConflict").hidden,true);
  get("demo").click();
  assert.equal(get("two").hidden,false);
  get("explainConflict").click();
  assert.match(get("proofStatus").textContent,/Call order · ab/);
  get("two").click();
  assert.match(get("whyConflict").textContent,/2 mornings/);
  const buttons=get("orders").children;
  assert.deepEqual(buttons.map(b=>b.textContent),["ab","ac"]);
  for (const [i,order,actions] of [[0,"ac","A · B"],[1,"ab","B · A"]]) {
    buttons[i].click();
    assert.equal(buttons[i]["aria-pressed"],"true");
    assert.equal(buttons[1-i]["aria-pressed"],"false");
    assert.equal(get("policy").hidden,false);
    const row=get("schedule").children[1];
    assert.deepEqual(row.children.map(c=>c.textContent),[order,actions]);
  }
  assert.ok(saveData().replies.every(r=>r===null));
  get("demo").click();
  assert.equal(get("two").hidden,true);
  assert.equal(get("conflict").hidden,true);
  assert.equal(get("orders").children.length,0);
  assert.equal(get("schedule").children.length,0);
  const unsafe=samples[0].find(([,s])=>s.reason==="first");
  send(unsafe[0]);
  get("explainConflict").click();
  assert.equal(get("conflict").hidden,false);
  send(samples[0][0][0]);
  assert.equal(get("conflict").hidden,true);
  assert.equal(get("explainConflict").hidden,true);
  assert.equal(saveData().replies[0],unsafe[0]);
  const day={schools:"abcd",fee:{A:1,B:1,C:1,D:5},eligible:{a:"AD",b:"BD",c:"CD",d:"ABCD"},
    calls:3,hold_allowed:true};
  const desk=reserveDesk(day), plan={roster:"ABC",first:"----"};
  const cases=conflictOrders(day,desk,plan,false);
  assert.deepEqual(native(cases),["dab","dac"]);
  assert.equal(sharedDispatch(day,desk,plan,cases,false),null);
  const visible=sharedDispatch(day,desk,plan,["dab","dca"],true);
  assert.deepEqual(["d","da","dc"].map(p=>visible.get(p)),["-","CA","BC"]);
});

test("every conflict in the practice set replays, and every listed order matters",()=>{
  const {jobs,reserveDesk,sharedDispatch,conflictOrders}=build();
  let checked=0;
  for (const [i,rows] of samples.entries()) {
    const job=jobs[i], desk=reserveDesk(job);
    for (const [raw,s,,expected] of rows) {
      if (!s.failed_openings) continue;
      const plan=JSON.parse(raw), fixed=s.reason==="first";
      const cases=conflictOrders(job,desk,plan,fixed);
      assert.deepEqual(native(cases),expected);
      assert.equal(sharedDispatch(job,desk,plan,cases,fixed),null);
      for (const drop of cases) {
        const rest=cases.filter(order=>order!==drop);
        const policy=sharedDispatch(job,desk,plan,rest,fixed);
        assert.ok(policy);
        for (const order of rest) {
          let state=desk.start(desk.mask(plan.roster)), prefix="";
          for (const school of order) {
            prefix+=school;
            const i=job.schools.indexOf(school);
            const code=policy.get(prefix);
            if (fixed && prefix.length===1) assert.equal(code,plan.first[i]);
            const move=desk.moves(state,i).find(([action])=>code===action);
            assert.ok(move);
            state=move[1];
          }
          assert.equal(state.pending,-1);
        }
      }
      checked++;
    }
  }
  assert.ok(checked>60);
});

test("fresh chats, first replies, recovery and nonadjacent pairing",async()=>{
  const {get,send,saveData,choose,study,copied,blobs}=build();
  await get("copy").click();
  assert.equal(copied[0],study.documents[0]);
  send(" ");
  assert.equal(saveData().replies[0],null);
  send("invalid");
  send(samples[0][0][0]);
  assert.match(get("verdict").textContent,/lowest/);
  get("demo").click();
  get("demo").click();
  assert.match(get("verdict").textContent,/lowest/);
  get("first").click();
  assert.equal(get("reply").value,"invalid");
  choose(study.pairs[0][1]);
  send(samples[study.pairs[0][1]][0][0]);
  assert.match(get("pairs").textContent,/1 of 4.*0 passed/);
  get("download").click();
  const file=await blobs[0].text();
  const other=build();
  assert.throws(()=>other.resume(file.replace("sample_sha256","spoof")),/match/);
  assert.throws(()=>other.resume(file.replace("{",'{"seed":791,')),/match/);
  other.resume(file);
  assert.deepEqual(native(other.saveData()),native(saveData()));
  assert.throws(()=>other.resume(file),/new tab/);
  for (const i of study.pairs[1]) {other.choose(i);other.send(samples[i][0][0]);}
  assert.match(other.get("pairs").textContent,/2 of 4.*1 passed/);
});
