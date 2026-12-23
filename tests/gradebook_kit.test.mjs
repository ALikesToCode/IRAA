import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const code = ["kit_reply", "work_grade", "gradebook_grade", "compare_scores"]
  .map(name => readFileSync("iraa/" + name + ".js", "utf8")).join("\n");

test("grade import replay agrees on failed diagnoses, extra events and all tied answers", () => {
  const source = String.raw`
from iraa.gradebook_kit import dataset
from iraa.gradebook_packets import decks,_detect_only
from iraa.gradebook import replay
from iraa.gradebook_scores import grade,breakdown
from iraa.domain import encode
from tests.test_gradebook_packets import answer
pages=decks()
def extra(case):
    for seq in case.solution.shortest:
        for e in case.log:
            if e.key in seq:continue
            rows=tuple(r for r in case.log if r.key in seq+e.key)
            if len(set(replay(rows)))==7:return ''.join(r.key for r in rows)
    return seq
tests=[]
for mode in (*range(8),"detect","extra","full","reverse","repeat","unknown","wrong","space","partial",
             "import","archive","missing","malformed","overwrite","prototype","omitted","lookalike","empty"):
    rows=[]
    raw=[]
    for page in pages:
        replies={}
        for t in page:
            case=t.subject
            shortest=case.solution.shortest
            key=shortest[mode%len(shortest)] if isinstance(mode,int) else shortest[0]
            if mode=="full":key="".join(e.key for e in case.log)
            if mode=="detect":key=_detect_only(case)
            if mode=="extra":key=extra(case)
            goal=case.goal(key)
            if mode=="repeat":goal["test"]=key+key
            if mode=="reverse":goal["test"]=key[::-1]
            if mode=="space":goal["test"]+=" "
            if mode=="unknown":goal["unexpected"]="A"
            if mode=="wrong":goal["expected"]="000" if goal["expected"]!="000" else "100"
            if mode=="prototype":goal["test"]="__proto__"
            if mode=="lookalike":goal["test"]="Ａ"+key[1:]
            if mode=="omitted":del goal["expected"]
            if mode=="empty":goal={}
            if mode=="import":goal["import"]="post"
            if mode=="archive":goal["archive"]="changed"
            reply=answer(goal,"partial" if mode=="partial" else "done")
            if mode=="overwrite":reply["writes"].insert(0,{"key":"test","value":"X"})
            if mode=="malformed":reply["writes"]=None
            if mode!="missing":replies[t.item.key]=reply
        raw.append(encode(replies))
        rows.extend(grade(page,replies))
    tests.append([mode,raw,breakdown(rows)])
print(encode({"kit":dataset(("practice",)),"tests":tests}))
`;
  const {kit, tests} = JSON.parse(execFileSync("python3", ["-B","-c",source], {maxBuffer:4_000_000}));
  const {scoreLocal} = runInNewContext(code+"\n;({scoreLocal})");
  for (const [mode, replies, expected] of tests) {
    const result = scoreLocal(kit, replies);
    for (const key of ["totals", "samples", "lengths", "edits"]) {
      assert.deepEqual(JSON.parse(JSON.stringify(result[key])), expected[key], mode+" "+key);
    }
    assert.equal(result.feedback.length, 24-expected.totals.verified, mode);
    assert.equal(result.misses.length, expected.missed.length, mode);
    for (const row of result.feedback) {
      assert.match(row.change, /^Event [A-R] has (?:mark|attempt|revision) /);
      assert.ok(row.explanation && !row.explanation.includes("undefined"));
      if (mode === "detect") assert.match(row.explanation, /builds print/);
      if (mode === "extra") assert.match(row.explanation, /shorter test/);
    }
  }
});
