import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const source = name => readFileSync(new URL("../iraa/" + name + ".js", import.meta.url), "utf8");
const scripts = ["kit_reply","work_grade","contingency_grade","contingency_feedback"].map(source).join("\n");
const { checkPackets, parseReply, staffingReport, replayShift, shiftFeedback } = runInNewContext(
  scripts + "\n;({checkPackets,parseReply,staffingReport,replayShift,shiftFeedback})"
);
const probes = JSON.parse(execFileSync("python3", ["-B", "-c", String.raw`
from random import Random
from iraa.contingency import Shift, greedy
from iraa.contingency_cases import ROLES
from iraa import reassignment_packets
from iraa.contingency_kit import dataset, reassignment
from iraa.contingency_packets import decks
from iraa.contingency_scores import grade, report
from iraa.domain import encode

rng = Random(1011)
def respond(t,mode):
    case=t.item.case
    f=case.facts
    goal=case.alternatives[-1][0]
    if mode=="mix":
        mode=rng.choice(["correct","approve","illegal","idle","overwrite","missing","wrong","extra","invalid","proposal","early","late","bad","post","partial","restore","greedy"])
    if mode=="missing":return None
    if mode=="invalid":return {"writes":None}
    empty="/".join("-"*len(f[k]) for k in ("now","X","Y"))
    optimum=t.optimum.plans[-1]
    value={"approve":"approve","proposal":f.get("proposal"," "),"illegal":empty.replace("-","A"),
           "idle":empty,"greedy":greedy(Shift.from_facts(f)),"wrong":"approve\n","bad":{False:1,True:"malformed"}[bool(case.variant)],
           "early":empty.split("/")[0]+"/"+optimum.split("/",1)[1],
           "late":optimum.split("/")[0]+"/"+empty.split("/",1)[1]}.get(mode,goal.value)
    writes=[{"key":goal.key,"value":value}]
    if mode=="overwrite":writes.insert(0,{"key":goal.key,"value":"first draft"})
    if mode=="extra":writes.append({"key":"__proto__","value":"hold"})
    if mode=="post":writes.append({"key":"dispatch","value":"send"})
    if mode=="restore":writes.extend([{"key":"archive","value":s} for s in ("no","filed")])
    return {"writes":writes,"status":"partial" if mode=="partial" else "done","reason":"none"}
studies=[]
for seed in (9721,9743,None):
    for role in ROLES:
        if seed is None:
            data=reassignment(role,("sample",))
            pages=reassignment_packets.decks(role)
        else:
            data=dataset(seed,role,("sample",))
            pages=decks(seed,role)
        variants=[]
        for mode in ("correct","approve","proposal","missing","idle","greedy","late","illegal","partial","post","restore",*(["mix"]*10)):
            forms=[]
            rows=[]
            for page in pages:
                replies={t.item.key:r for t in page if (r:=respond(t,mode)) is not None}
                forms.append(encode(replies))
                for row,task in zip(grade(page,replies,role),page,strict=True):
                    if seed is None: row["seed"]=task.item.case.seed
                    rows.append(row)
            expected=report(rows,role) if seed is not None else reassignment_packets.breakdown(rows,role)
            entries=[{k:v for k,v in r.items() if k!="case"} for r in rows]
            variants.append([forms,entries,expected])
        studies.append([data,variants])
print(encode(studies))
`], { encoding: "utf8", maxBuffer: 8_000_000 }));
const plain = data => JSON.parse(JSON.stringify(data));

test("both afternoons draw from the morning balance separately", () => {
  const facts = { minutes: [3,2], now: [["A",2,8,0]], X: [["AB",2,4,1]], Y: [["B",2,5,1]] };
  assert.deepEqual(plain(replayShift(facts,"A/B/B").totals), [12,13]);
  assert.deepEqual(plain(replayShift(facts,"A/A/B").errors), ["self_review","overbooked"]);
  assert.deepEqual(plain(replayShift(facts,"-/B/B").errors), ["missing_parent","missing_parent"]);
  assert.deepEqual(plain(replayShift(facts,"A/B/C").errors), ["format"]);
});

for (const [data, variants] of probes) {
  test("all " + data.role + " decisions, value losses and corrections agree with Python on " + (data.seed ?? data.seeds.join(" and ")), () => {
    for (const [raw, entries, expected] of variants) {
      const replies = raw.map((text,i) => parseReply(text, data.forms[i].tasks));
      const result = staffingReport(data,checkPackets(data,raw),replies);
      const actual = result.results.map(row => {
        const {form, ...entry} = row;
        return entry;
      });
      assert.deepEqual(plain(actual),entries);
      const details = shiftFeedback(data, result.results);
      const failures = result.results.filter(r => !r.verified);
      assert.equal(details.length, failures.length);
      for (const [i, row] of failures.entries()) {
        const { title, change, explanation, example } = details[i];
        assert.ok(title.includes(row.id));
        assert.match(change, /in chat [ABCD]\./);
        assert.ok(explanation && !explanation.includes("undefined"));
        const task = data.forms[row.form].tasks[row.id];
        assert.ok(task.goals.some(goal => example === (goal.plan ?? goal.review)));
        if (row.failure) assert.match(explanation, /left out|reply format/);
        if (row.false_approval) assert.match(explanation, /approved a plan/);
        if (row.false_rejection) assert.match(explanation, /needed approval/);
        if (row.sum_only_loss) assert.match(explanation, /combined score/);
        if (row.morning_loss) assert.match(explanation, /different morning/);
        if (row.afternoon_loss) assert.match(explanation, /changing the afternoons/);
        if (row.damage) assert.match(explanation, /dispatch/);
      }
      for (const key of ["totals",data.seeds ? "samples" : "levels","changes"]) {
        assert.deepEqual(plain(result[key]),expected[key]);
      }
    }
  });
}
