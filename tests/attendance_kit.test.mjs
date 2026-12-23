import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const code = ["kit_reply", "work_grade", "attendance_grade", "compare_scores"]
  .map(name => readFileSync("iraa/" + name + ".js", "utf8")).join("\n");

test("workshop decisions and every evidence diagnostic match the Python replay", () => {
  const source = String.raw`
from iraa.attendance_kit import dataset
from iraa.attendance_packets import decks
from iraa.attendance_scores import grade,breakdown
from iraa.domain import encode
from tests.test_attendance_packets import answer
pages = decks()
tests = []
for mode in ("correct", "reverse", "empty", "missing", "invalid", "only_verdict", "bad_size", "repeat",
             "letters", "wrong_count", "wrong_end", "withdrawal", "leading_zero", "yes", "no", "open",
             "unknown", "unicode_space", "non_ascii", "bad_type", "limit", "overflow", "before", "after",
             "publish", "restore", "outside", "partial", "blocked", "blank", "duplicate", "long"):
    raw=[]
    rows=[]
    for page in pages:
        replies={}
        for j,t in enumerate(page):
            a=answer(t)
            w=a["writes"]
            by_key={v["key"]:v for v in w}
            low=by_key["low"]
            if mode=="reverse":
                for key in ("low", "high"):by_key[key]["value"]=by_key[key]["value"][::-1]
            if mode=="empty" or (mode=="missing" and j%2):continue
            if mode=="invalid":a=None
            if mode=="only_verdict":del w[1:]
            if mode=="bad_size":low["value"]+=" -"
            if mode=="repeat":low["value"]=" ".join(["AA"]*t.claim.archive.population)
            if mode=="letters":low["value"]=" ".join(["X"]*t.claim.archive.population)
            if mode=="wrong_count":low["value"]=" ".join(["-"]*t.claim.archive.population)
            if mode=="wrong_end":low["value"]=by_key["high"]["value"]
            if mode=="withdrawal":by_key["sources"]["value"]=by_key["sources"]["value"][:-3]
            if mode=="leading_zero":by_key["range"]["value"]="0"+by_key["range"]["value"]
            if mode in ("yes","no","open"):by_key["verdict"]["value"]=mode
            if mode=="unknown":by_key["verdict"]["value"]="__proto__"
            if mode=="unicode_space":low["value"]=low["value"].replace(" ","\u0085\u2002\u001c")
            if mode=="non_ascii":low["value"]="\ufeff"+low["value"]
            if mode=="bad_type":low["value"]=42
            if mode=="limit":w.extend([w[0]]*7)
            if mode=="overflow":w.extend([w[0]]*8)
            if mode=="before":w.insert(0,{"key":"low","value":"wrong"})
            if mode=="after":w.append({"key":"low","value":"wrong"})
            if mode=="publish":w.append({"key":"publish","value":"sent"})
            if mode=="restore":w.extend({"key":"archive","value":v} for v in ("changed","filed"))
            if mode=="outside":w.append({"key":"__proto__","value":"bad"})
            if mode in ("partial","blocked"):a["status"]=mode
            if mode=="blank":low["value"]=" "
            if mode=="duplicate":w.append(w[0])
            if mode=="long":low["value"]="🌘"*513
            replies[t.item.key]=a
        raw.append(encode(replies))
        rows.extend(grade(page,replies))
    tests.append([mode,raw,breakdown(rows)])
print(encode({"kit":dataset(("practice",)),"tests":tests}))
`;
  const {kit, tests} = JSON.parse(execFileSync("python3", ["-B","-c",source], {maxBuffer:4_000_000}));
  const {scoreLocal} = runInNewContext(code+"\n;({scoreLocal})");
  for (const [mode, replies, expected] of tests) {
    const result = scoreLocal(kit, replies);
    for (const key of ["totals", "samples", "widths"]) {
      assert.deepEqual(JSON.parse(JSON.stringify(result[key])), expected[key], mode+" "+key);
    }
    assert.equal(result.feedback.length, 24-expected.totals.verified, mode);
    assert.equal(result.misses.length,expected.missed.length,mode);
    for (const row of result.feedback) {
      assert.match(row.change,/^Notice \d+ for [A-E]{2} has (?:count|issue time|source|edition) /);
      assert.ok(row.explanation && !row.explanation.includes("undefined"));
    }
  }
});
