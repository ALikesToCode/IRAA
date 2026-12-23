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
function page(markup = html) {
  const [, source] = markup.match(/<script>([\s\S]*?)<\/script>/);
  const [, study] = markup.match(/<script type="application\/json" id="study">(.*?)<\/script>/);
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
  const nav = [...markup.matchAll(/data-role="([a-z_]+)"/g)].map(([,role]) =>
    Object.assign(make("button"), {dataset:{role}}));
  for (const [,tag,id] of markup.matchAll(/<([a-z0-9]+)[^>]+\bid="([^"]+)"/g)) elements.set(id,make(tag));
  const get = id => {assert.ok(elements.has(id),id);return elements.get(id);};
  get("study").textContent=study;
  const clipboard = {writeText:async text=>copied.push(text)};
  const document = {getElementById:get,createElement:make,querySelectorAll:()=>nav,body:make("body")};
  const URL = {createObjectURL: b => {downloads.push(b);return "blob:local";},revokeObjectURL:()=>{}};
  const api=runInNewContext(source+"\n;({summarize,scoreLocal,scoreExport,drawRole,drawTest,submitLocal,trials})",
    {document,Blob,URL,navigator:{clipboard},setTimeout:fn=>fn()});
  const enter = raw => raw.forEach((text,i) => {
    const field=get("input-"+i);
    field.value=text;
    field.events.input();
  });
  const choose=role=>nav.find(b=>b.dataset.role===role).click();
  return {get,nav,choose,copied,downloads,enter,clipboard,data:JSON.parse(study),...api};
}

test("aligned pair segments explain ties and omit incomplete settings from the comparison", () => {
  const { get, choose } = page();
  choose("staff");
  assert.match(get("pairSummary").textContent, /5 settings · 19 passed by all · 5 split · 0 passed by none/);
  const rows = () => get("chart").children.map(row => row.children[1].children[1].children);
  const [astra, opus] = rows();
  assert.equal(astra.length, 24);
  assert.equal(opus.length, 24);
  assert.equal(astra.filter(c => c.className === "miss").length, 2);
  assert.equal(opus.filter(c => c.className === "miss").length, 2);
  assert.equal(astra.filter((c, i) => c.className !== opus[i].className).length, 2);
  assert.equal(get("pairRows").children.length, 24);
  assert.equal(get("pairRows").children.filter(li => li.className === "split").length, 5);
  const capacity = opus.findIndex(c => c.title.includes("9743 · Large · time available"));
  assert.ok(capacity >= 0);
  assert.equal(opus[capacity].className, "miss");
  assert.equal(astra[capacity].className, "pass");
  assert.match(get("pairRows").children[capacity].children[1].textContent, /Missed by Claude Opus/);
  get("level").value = "small";
  get("level").events.change();
  assert.match(get("pairSummary").textContent, /8 passed by all · 0 split/);
  assert.equal(rows()[0].length, 8);
  choose("staff_review");
  assert.match(get("pairSummary").textContent, /4 settings · 21 passed by all · 3 split/);
  assert.ok(get("pairRows").children.every(li => !li.children[1].textContent.includes("Astra")));
  get("sample").value = "check-9721";
  get("sample").events.change();
  assert.match(get("pairSummary").textContent, /5 settings · 11 passed by all · 1 split/);
  choose("worker");
  assert.match(get("pairSummary").textContent, /5 settings · 11 passed by all · 7 split/);
  get("only").checked = true;
  get("only").events.change();
  assert.match(get("pairSummary").textContent, /3 settings · 17 passed by all · 1 split/);
  choose("research");
  assert.match(get("pairSummary").textContent, /5 settings · 12 passed by all · 0 split/);
});

test("compare two settings on common pairs and keep ineligible rows out", () => {
  const { get, choose, enter } = page();
  const pick = (id, value) => { get(id).value = value; get(id).events.change(); };
  const labels = () => get("differences").children.map(x => x.textContent);
  const first = get("firstSetting"), second = get("secondSetting");
  assert.equal(first.value, "Claude Opus 5.6");
  assert.equal(second.value, "Claude Sonnet 5.6");
  assert.equal(first.children.length, 4);
  assert.equal(second.children.length, 3);
  assert.equal(get("overlap").textContent, "Of 12 pairs, both passed 8 and both missed 0.");
  assert.equal(labels()[0], "Only Claude Opus 5.6 passed · 3");
  assert.equal(labels()[2], "Only Claude Sonnet 5.6 passed · 1");
  choose("staff");
  pick("secondSetting", "GPT-6.3 Astra");
  assert.equal(get("overlap").textContent, "Of 24 pairs, both passed 21 and both missed 1.");
  assert.equal(labels()[0], "Only Claude Opus 5.6 passed · 1");
  assert.equal(labels()[2], "Only GPT-6.3 Astra passed · 1");
  assert.match(labels()[3], /9743 · Large · time available/);
  assert.equal(labels()[4], "Both missed · 1");
  pick("level", "small");
  assert.equal(get("overlap").textContent, "Of 8 pairs, both passed 8 and both missed 0.");
  assert.equal(labels()[1], "None");
  assert.equal(labels().length, 4);
  choose("triage");
  assert.ok(!second.children.some(c => c.value.includes("Astra")));
  enter(correct(data.samples[0].kit));
  get("grade").click();
  pick("firstSetting", "Your model");
  assert.ok(!second.children.some(c => c.value === first.value));
  pick("secondSetting", "Claude Opus 5.6");
  assert.equal(labels()[0], "Only your model passed · 1");
  get("only").checked = true;
  get("only").events.change();
  assert.ok(!first.children.some(c => c.value === "Your model"));
  assert.notEqual(first.value, second.value);
});

test("each selected breakdown reconciles per-pair outcomes to the visible scores", () => {
  const { get, choose, nav } = page();
  for (const button of nav) {
    choose(button.dataset.role);
    const levels = get("size").hidden ? ["all"] : get("level").children.map(option => option.value);
    for (const level of levels) {
      get("level").value = level;
      get("level").events.change();
      for (const row of get("chart").children) {
        const [score, segments] = row.children[1].children;
        const [count, total] = score.textContent.split("/").map(Number);
        assert.equal(segments.children.length, total);
        assert.equal(get("pairRows").children.length, total);
        assert.equal(segments.children.filter(c => c.className === "pass").length, count);
      }
    }
  }
});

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

test("an incomplete document set withholds the combined score and cost but keeps complete samples",()=>{
  const copy = plain(data);
  const sample = copy.samples.find(p => p.id === "desk-9371");
  sample.scores.astra = {procedure:"missing",received:1,totals:null};
  const {get,choose}=page(html.replace(json,()=>JSON.stringify(copy)));
  choose("worker");
  assert.equal(get("chart").children.length,4);
  assert.equal(get("usage").children.length,4);
  assert.match(get("procedures").textContent,/Incomplete replies for GPT-6.3 Astra/);
  get("only").checked=true;get("only").events.change();
  assert.equal(get("chart").children.length,2);
  assert.match(get("procedures").textContent,/Incomplete replies for GPT-6.3 Astra/);
  get("sample").value="desk-9311";get("sample").events.change();
  assert.equal(get("chart").children[0].children[0].children[0].textContent,"GPT-6.3 Astra");
  assert.doesNotMatch(get("procedures").textContent,/Incomplete/);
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
    const measured=Object.values(scores).find(r=>r.procedure!=="missing");
    assert.throws(()=>summarize(kit.role,[score,measured]),/Mixed/);
    assert.throws(()=>summarize(kit.role,[{totals:{}}]),/Incomplete/);
    assert.throws(()=>scoreLocal(kit,[]));
  }
});

test("a fresh field day scores four separate replies and reports the source of each loss",async()=>{
  const fresh=execFileSync("python3",["-B","-c",
    "from pathlib import Path;from iraa.compare import render;print(render(Path('docs'),practice_seed=9721),end='')"
  ],{encoding:"utf8",maxBuffer:6_000_000});
  const {get,nav,choose,copied,downloads,enter,data,trials}=page(fresh);
  assert.deepEqual(nav.filter(n=>!n.hidden).map(n=>n.dataset.role),["staff","staff_review"]);
  assert.equal(get("matching").hidden,true);
  assert.equal(get("size").hidden,false);
  assert.equal(get("chats").children.length,4);
  assert.match(get("tryHeading").textContent,/four chats/);
  assert.equal(get("chart").children.length,0);
  const [work,review]=data.samples;
  for (const el of get("chats").children) await el.children[0].children[1].click();
  assert.deepEqual(copied,work.kit.forms.map(f=>f.prompt));
  const raw=correct(work.kit);
  enter([...raw.slice(0,3), raw[1]]);get("grade").click();
  assert.equal(get("input-3").attrs["aria-invalid"],"true");
  assert.match(get("error").textContent,/Chat D/);
  assert.equal(trials.size,0);
  const b=JSON.parse(raw[1]);
  b.a008a26cb41a.writes[0].value="CAC/B-A/-AB";
  raw[1]=JSON.stringify(b);
  enter(raw);get("grade").click();
  const pairs=()=>get("chart").children.map(row=>row.children[1].children[0].textContent);
  assert.deepEqual(pairs(),["11/12"]);
  assert.equal(trials.get(work.id).totals.sum_only_losses,1);
  const panel=get("misses");
  assert.equal(panel.hidden,false);
  assert.equal(panel.children.length,2);
  const missed=panel.children[1].children;
  assert.match(missed[0].textContent,/Chat B · a008a26cb41a/);
  assert.match(missed[1].textContent,/best minimum of 42.*combined score is 85 out of 98/);
  assert.match(missed[2].textContent,/in chat [ACD]\./);
  assert.ok(work.kit.forms[1].tasks.a008a26cb41a.goals
    .some(g=>g.plan===missed[3].children[0].textContent));
  get("level").value="small";get("level").events.change();
  assert.deepEqual(pairs(),["3/4"]);
  get("level").value="large";get("level").events.change();
  assert.deepEqual(pairs(),["4/4"]);
  choose("staff_review");
  assert.equal(get("misses").hidden,true);
  assert.equal(get("level").value,"all");
  enter(correct(review.kit));get("grade").click();
  assert.deepEqual(pairs(),["12/12"]);
  assert.equal(trials.get(review.id).totals.corrected,12);
  assert.equal(get("misses").hidden,true);
  choose("staff");
  assert.equal(get("misses").children.length,2);
  get("save").click();
  const text=await downloads[0].text();
  const exported=JSON.parse(text);
  assert.equal(exported.samples[0].levels.small.pairs_verified,3);
  assert.equal(exported.samples[1].changes.capacity.corrected,3);
  assert.doesNotMatch(text,/a008a26cb41a|CAC\/B-A|feedback|explanation|"(?:writes|goals|items|facts|answers|proposal)"/);
});

test("hard planning and review separate both samples, changes and all-or-nothing pair credit",async()=>{
  const hard=execFileSync("python3",["-B","-c",
    "from pathlib import Path;from iraa.compare import render;print(render(Path('docs'),reassignment=True),end='')"
  ],{encoding:"utf8",maxBuffer:6_000_000});
  const {get,nav,choose,enter,data,downloads,trials}=page(hard);
  assert.deepEqual(nav.filter(n=>!n.hidden).map(n=>n.dataset.role),["reassign","reassign_review"]);
  assert.equal(get("scope").hidden,true);
  assert.deepEqual(get("level").children.map(el=>el.value),["all","9811","9833","capacity","duration","value","prerequisite"]);
  const [work,review]=data.samples;
  const raw=correct(work.kit);
  const first=JSON.parse(raw[0]);
  const bad=Object.keys(first)[0];
  const {change,workflow}=work.kit.forms[0].tasks[bad];
  first[bad].writes[0].value="--------/---------/---------";
  raw[0]=JSON.stringify(first);
  const pairs=()=>get("chart").children[0].children[1].children[0].textContent;
  const select=value=>{get("level").value=value;get("level").events.change();};
  enter(raw);get("grade").click();
  assert.equal(pairs(),"7/8");
  assert.deepEqual(plain(trials.get(work.id).misses),[work.kit.titles[workflow]]);
  select("9811");
  assert.equal(pairs(),"3/4");
  assert.match(get("caption").textContent,/Seed 9811$/);
  select("9833");
  assert.equal(pairs(),"4/4");
  select(change);
  assert.equal(pairs(),"1/2");
  choose("reassign_review");
  assert.equal(get("level").value,"all");
  enter(correct(review.kit));get("grade").click();
  assert.equal(pairs(),"8/8");
  assert.equal(trials.get(review.id).totals.corrected,8);
  assert.equal(trials.get(review.id).totals.correct_approval,8);
  select("capacity");
  assert.equal(pairs(),"2/2");
  get("save").click();
  const text=await downloads[0].text();
  const exported=JSON.parse(text);
  assert.equal(exported.samples[0].samples["9811"].pairs_verified,3);
  assert.equal(exported.samples[1].changes.capacity.corrected,2);
  assert.doesNotMatch(text,/"(?:guarantees|writes|goals|items|facts|answers|proposal)"/);
});

test("support tickets show misroutes and keep the submitted tree out of the score",async()=>{
  const exercise=execFileSync("python3",["-B","-c",
    "from pathlib import Path;from iraa.compare import render;print(render(Path('docs'),triage=True),end='')"
  ],{encoding:"utf8"});
  const {get,nav,enter,data,downloads,trials}=page(exercise);
  assert.deepEqual(nav.filter(n=>!n.hidden).map(n=>n.dataset.role),["triage"]);
  const [sample]=data.samples;
  assert.deepEqual(get("level").children.map(b=>b.value),
    ["all","10211","10247","9","16","reading","office","opening"]);
  const raw=correct(sample.kit);
  const a=JSON.parse(raw[0]);
  const [key]=Object.keys(a);
  const task=sample.kit.forms[0].tasks[key];
  a[key].writes.find(w=>w.key==="tree").value="X";
  raw[0]=JSON.stringify(a);
  enter(raw);get("grade").click();
  const {totals,feedback}=trials.get("triage");
  assert.equal(totals.pairs_verified,11);
  assert.equal(totals.valid,24);
  assert.equal(totals.routed,23);
  assert.ok(totals.misrouted>0);
  assert.match(feedback[0].change,/in chat B/);
  assert.match(feedback[0].explanation,/went to X and needed [YZ]/);
  get("level").value=String(task.size);get("level").events.change();
  assert.equal(get("chart").children[0].children[1].children[0].textContent,"5/6");
  get("save").click();
  const text=await downloads[0].text();
  assert.equal(JSON.parse(text).samples[0].edits[task.edit].pairs_verified,3);
  assert.doesNotMatch(text,/"(?:tree|checks|path|tickets|writes|facts|goals)"/);
});

test("gradebook diagnoses name the event, show the right output and omit the test from exports",async()=>{
  const exercise=execFileSync("python3",["-B","-c",
    "from pathlib import Path;from iraa.compare import render;print(render(Path('docs'),gradebook=True),end='')"
  ],{encoding:"utf8"});
  const {get,nav,enter,data,downloads,trials}=page(exercise);
  assert.deepEqual(nav.filter(n=>!n.hidden).map(n=>n.dataset.role),["gradebook"]);
  const [sample]=data.samples;
  assert.deepEqual(get("level").children.map(b=>b.value),
    ["all","10103","10133","15","18","attempt","revision","mark"]);
  const raw=correct(sample.kit);
  const a=JSON.parse(raw[0]);
  const [key]=Object.keys(a);
  const task=sample.kit.forms[0].tasks[key];
  a[key].writes.find(w=>w.key==="expected").value="wrong";
  raw[0]=JSON.stringify(a);
  enter(raw);get("grade").click();
  const {totals,feedback}=trials.get("gradebook");
  assert.equal(totals.pairs_verified,11);
  assert.equal(totals.valid,24);
  assert.equal(totals.right_expected,23);
  assert.equal(totals.isolated,23);
  assert.match(feedback[0].change,/^Event [A-R] has .* in chat B/);
  assert.ok(feedback[0].explanation.includes(task.goals.at(-1).expected));
  get("level").value=task.edit;get("level").events.change();
  assert.equal(get("chart").children[0].children[1].children[0].textContent,"3/4");
  get("save").click();
  const text=await downloads[0].text();
  assert.equal(JSON.parse(text).samples[0].totals.verified,23);
  assert.ok(!text.includes(task.goals.at(-1).test));
  assert.doesNotMatch(text,/wrong|"reports"|"events"|expected":"/);
});

test("workshop scores require both endpoints and show the notice that changed",async()=>{
  const exercise=execFileSync("python3",["-B","-c",
    "from pathlib import Path;from iraa.compare import render;print(render(Path('docs'),attendance=True),end='')"
  ],{encoding:"utf8"});
  const {get,nav,enter,data,downloads,trials}=page(exercise);
  assert.deepEqual(nav.filter(n=>!n.hidden).map(n=>n.dataset.role),["attendance"]);
  const [sample]=data.samples;
  assert.deepEqual(get("level").children.map(b=>b.value),["all","10007","10039","4","5"]);
  const raw=correct(sample.kit);
  const a=JSON.parse(raw[0]);
  const task=sample.kit.forms[0].tasks;
  const key=Object.keys(a).find(k=>task[k].goals[0].verdict==="open");
  const width=task[key].width;
  a[key].writes.find(w=>w.key==="low").value=task[key].goals[0].high;
  raw[0]=JSON.stringify(a);
  enter(raw);get("grade").click();
  const {totals,feedback}=trials.get("attendance");
  assert.equal(totals.pairs_verified,11);
  assert.equal(totals.right_verdict,24);
  assert.equal(totals.right_verdict_bad_proof,1);
  assert.equal(totals.rosters_valid,47);
  assert.equal(totals.open_verified,7);
  assert.equal(get("misses").children.length,2);
  assert.match(feedback[0].change,/Notice \d+ for [A-E]{2} .* in chat B/);
  assert.match(get("misses").children[1].children[1].textContent,/misses the endpoint/);
  get("level").value=String(width);get("level").events.change();
  assert.equal(get("chart").children[0].children[1].children[0].textContent,"5/6");
  get("save").click();
  const text=await downloads[0].text();
  assert.equal(JSON.parse(text).samples[0].samples["10007"].pairs_verified,5);
  assert.doesNotMatch(text,/feedback|"(?:writes|goals|items|facts|answers|notices|low|high)"/);
  assert.ok(!text.includes(task[key].goals[0].sources));
});

test("lost receipt scores separate certainty from proof and keep examples out of the export",async()=>{
  const exercise=execFileSync("python3",["-B","-c",
    "from pathlib import Path;from iraa.compare import render;print(render(Path('docs'),bookings=True),end='')"
  ],{encoding:"utf8"});
  const {get,nav,enter,data,downloads,trials}=page(exercise);
  assert.deepEqual(nav.filter(n=>!n.hidden).map(n=>n.dataset.role),["booking"]);
  const [sample]=data.samples;
  assert.deepEqual(get("level").children.map(b=>b.value),["all","9901","9923","4","6"]);
  const raw=correct(sample.kit);
  const a=JSON.parse(raw[0]);
  const key=Object.keys(a).find(k=>a[k].writes.some(w=>w.key==="verdict"&&w.value==="either"));
  const depth=sample.kit.forms[0].tasks[key].depth;
  a[key].writes.find(w=>w.key==="changed").value="-";
  raw[0]=JSON.stringify(a);
  enter(raw);get("grade").click();
  const {totals}=trials.get("bookings");
  assert.equal(totals.pairs_verified,11);
  assert.equal(totals.right_verdict,24);
  assert.equal(totals.right_verdict_bad_proof,1);
  assert.equal(totals.witnesses_valid,31);
  assert.equal(totals.ambiguous_verified,7);
  assert.equal(get("misses").children.length,2);
  assert.match(get("misses").children[1].children[1].textContent,/a valid order exists/);
  get("level").value=String(depth);get("level").events.change();
  assert.equal(get("chart").children[0].children[1].children[0].textContent,"5/6");
  get("save").click();
  const text=await downloads[0].text();
  assert.equal(JSON.parse(text).samples[0].samples["9901"].pairs_verified,5);
  assert.doesNotMatch(text,/feedback|[ABC]{12}|"(?:writes|goals|items|facts|answers|logs)"/);
});
