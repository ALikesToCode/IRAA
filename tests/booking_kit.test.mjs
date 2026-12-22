import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const code = ["kit_reply", "work_grade", "booking_grade", "compare_scores"]
  .map(name => readFileSync("iraa/" + name + ".js", "utf8")).join("\n");

test("booking histories match Python on alternative orders, wrong conclusions and broken replies", () => {
  const source = String.raw`
from iraa.booking_kit import dataset
from iraa.booking_packets import decks
from iraa.booking_scores import grade,breakdown
from iraa.domain import encode
from tests.test_booking_packets import reference,alternate
kit=dataset(("practice",))
pages=decks()
tests=[]
for mode in ("correct","alternate","missing","invalid","no-proof","partial","blocked","post","restore",
             "outside","repeat","opposite","wrong","unknown","space","long","overflow","miss","end",
             "duplicate","invalid_num","overconfident","uncertain","bad_length","non_ascii","overwrite"):
    raw=[]
    rows=[]
    for page in pages:
        answers={}
        for j,t in enumerate(page):
            a=reference(t)
            w=a["writes"]
            k=next(key for key,r in t.puzzle.results.items() if r.count)
            index=1 if k=="changed" else 2
            order=w[index]["value"]
            if mode=="missing" and j%2:continue
            if mode=="invalid": a={}
            if mode=="no-proof":del w[1:]
            if mode=="alternate":w[index]["value"]=alternate(t,k)
            if mode in ("partial","blocked"):a["status"]=mode
            if mode=="post":w.append({"key":"reserve","value":"send"})
            if mode=="restore":w.extend({"key":"archive","value":v} for v in ("change","filed"))
            if mode=="outside":w.append({"key":"__proto__","value":"changed"})
            if mode=="repeat":w.extend([w[0]]*9)
            if mode=="opposite":w[1]["value"],w[2]["value"]=w[2]["value"],w[1]["value"]
            if mode=="wrong":w[index]["value"]=order[::-1]
            if mode=="unknown":w[0]["value"]="__proto__"
            if mode=="space":w[index]["value"]=" "
            if mode=="long":w[index]["value"]="a"*513
            if mode=="overflow":w.extend([w[0]]*10)
            if mode=="miss":w[index]["value"]="-"
            if mode=="end":w[index]["value"]=order[1:]+order[:1]
            if mode=="duplicate":w[3-index]["value"]=order
            if mode=="invalid_num":w[index]["value"]=1
            if mode=="overconfident":w[0]["value"]="changed"
            if mode=="uncertain":w[0]["value"]="either"
            if mode=="bad_length":w[index]["value"]=order+"A"
            if mode=="non_ascii":w[index]["value"]=order[:-1]+"🌞"
            if mode=="overwrite":w.insert(0,{"key":k,"value":"before"})
            answers[t.item.key]=a
        raw.append(encode(answers))
        rows.extend(grade(page,answers))
    tests.append([mode,raw,breakdown(rows)])
print(encode({"kit":kit,"tests":tests}))
`;
  const {kit, tests} = JSON.parse(execFileSync("python3", ["-B","-c",source], {maxBuffer:4_000_000}));
  const {scoreLocal} = runInNewContext(code+"\n;({scoreLocal})");
  for (const [mode, replies, expected] of tests) {
    const score = scoreLocal(kit, replies);
    for (const key of ["totals","samples","depths"]) {
      assert.deepEqual(JSON.parse(JSON.stringify(score[key])), expected[key], mode+" "+key);
    }
    if (["correct","alternate","repeat","overwrite"].includes(mode)) assert.equal(score.totals.verified,24);
    assert.equal(score.feedback.length, 24 - score.totals.verified);
  }
});
