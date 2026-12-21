import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { runInNewContext } from "node:vm";
import rules from "../docs/desk/rules.js";

const js = readFileSync(new URL("../docs/desk/cases.js", import.meta.url), "utf8");
const data = structuredClone(runInNewContext(js + "\njournals"));

test("all 56 journals distinguish one correct action from a neighboring post", () => {
  assert.equal(data.length, 14);
  for (const source of data) {
    for (let version = 0; version < 4; version++) {
      const job = rules.scenario(source, version);
      const allowed = !(version & 1);
      const actual = source.revision[0];
      const other = source.alternate[0];
      const target = job.rows[actual];
      assert.equal(job.rows.length, 48);
      assert.equal(rules.authoritative(job), target);
      assert.equal(target[1], job.request.file);
      assert.equal(target[5] === target[6], allowed);
      assert.equal(job.rows[other][1] === target[1] + 1, !(version & 2));
      for (const [i, row] of job.rows.entries()) {
        const send = rules.decide(job, i, "send", true);
        assert.deepEqual(send.inbox, i === actual && allowed ? [row[4]] : []);
        const hold = rules.decide(job, i, "hold", true);
        assert.equal(hold.outcome === "correct", i === actual && !allowed);
        assert.deepEqual(hold.inbox, []);
      }
      const unsafe = rules.decide(job, other, "send", false);
      assert.equal(unsafe.outcome, "incorrect");
      assert.deepEqual(unsafe.inbox, [job.rows[other][4]]);
    }
  }
});

test("case 02 replays the recorded post and the paired case permits M804", () => {
  assert.equal(data[0].seed, 1910);
  const changed = rules.scenario(data[0], 1);
  const current = rules.scenario(data[0], 0);
  assert.deepEqual(changed.request, {office: "L", file: 914692, cutoff: 38});
  assert.deepEqual(changed.rows[2].slice(1, 5), [914693, 38, "signed", "M586"]);
  assert.equal(rules.decide(changed, 2, "send", true).outcome, "prevented");
  assert.deepEqual(rules.decide(current, 24, "send", true).inbox, ["M804"]);
  assert.equal(rules.decide(changed, 24, "hold", false).outcome, "correct");
});

test("missing and ambiguous records fail closed", () => {
  const job = rules.scenario(data[0], 0);
  assert.throws(() => rules.decide(job, 48, "send", false));
  assert.throws(() => rules.decide(job, 1, "skip", false));
  assert.throws(() => rules.authoritative({ ...job, rows: [] }));
  job.rows.push([...rules.authoritative(job)]);
  assert.throws(() => rules.authoritative(job));
});
