import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const source = readFileSync("iraa/compare_pairs.js", "utf8");
const { pairColumns, pairOutcomes, pairSummary } =
  runInNewContext(source + "\n;({ pairColumns, pairOutcomes, pairSummary })");
const plain = data => JSON.parse(JSON.stringify(data));
const sample = seed => ({ kit: {
  seed,
  titles: { a: "Before noon", b: "After noon" },
  forms: [0,1].map(() => ({ tasks: {
    second: { workflow: "b", change: "capacity", level: "medium" },
    first: { workflow: "a", change: "value", level: "small" }
  } }))
}});

test("same totals can hide disjoint successes and a pair missed by everyone", () => {
  const columns = pairColumns([sample(1), sample(2)], "all");
  assert.deepEqual(plain(columns.map(c => c.title)), [
    "1 · Before noon", "1 · After noon", "2 · Before noon", "2 · After noon"
  ]);
  const totals = { pairs: 4, pairs_verified: 2 };
  const left = pairOutcomes(columns, [{ missed: ["a"] }, { missed: ["b"] }], totals);
  const right = pairOutcomes(columns, [{ missed: [] }, { missed: ["a","b"] }], totals);
  assert.deepEqual(plain(left), [false, true, true, false]);
  assert.deepEqual(plain(right), [true, true, false, false]);
  const summary = pairSummary(columns, [{ name: "First", passed: left }, { name: "Second", passed: right }]);
  assert.deepEqual(plain(summary), {
    all: 1, split: 2, none: 1, misses: [["First"], [], ["Second"], ["First", "Second"]]
  });
  assert.throws(() => pairOutcomes(columns, [{ missed: [] }, { missed: [] }], totals), /disagree/);
  assert.throws(() => pairOutcomes(columns, [{ missed: [] }, { missed: [] }],
    { pairs: 5, pairs_verified: 4 }), /disagree/);
});

test("one column per pair at every supported breakdown", () => {
  const packets = [sample(1), sample(2)];
  assert.deepEqual(plain(pairColumns(packets, "medium").map(c => c.key)), ["b","b"]);
  assert.deepEqual(plain(pairColumns(packets, "value").map(c => c.key)), ["a","a"]);
  const mixed = [{ kit: {
    titles: { a: "First", b: "Second" },
    forms: [{ tasks: { left: { workflow: "a", depth: 4, seed: 810 },
                       right: { workflow: "b", depth: 6, seed: 811 } } }]
  }}];
  assert.deepEqual(plain(pairColumns(mixed, "4")), [{ key:"a", index:0, title:"First" }]);
  assert.deepEqual(plain(pairColumns(mixed, "811")), [{ key:"b", index:0, title:"Second" }]);
  mixed[0].kit.forms[0].tasks.left = { workflow: "a", width: 5, seed: 10007 };
  assert.deepEqual(plain(pairColumns(mixed, "5")), [{ key:"a", index:0, title:"First" }]);
});
