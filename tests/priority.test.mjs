import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {runInNewContext} from "node:vm";

const src = ["kit_reply.js", "priority/grade.js", "priority/explore.js"].map(path =>
  readFileSync(new URL("../iraa/" + path, import.meta.url), "utf8")).join("\n");
const {safePriorities, auditList, priorityDesk, changedPairs, traceCalls, compareMornings} =
  runInNewContext(src + "\n({safePriorities, auditList, priorityDesk, changedPairs, traceCalls, compareMornings})");
const plain = v => JSON.parse(JSON.stringify(v));
const first = {teachers:"ABCD", calls:3, eligible:{a:"A", b:"B", c:"AC", d:"ACD", e:"BCD"}};
const second = {...first, eligible:{...first.eligible, b:"BC"}};

function* permutations(chars, n) {
  if (!n) {
    yield "";
    return;
  }
  for (const c of chars) {
    for (const after of permutations(chars.replace(c,""), n-1)) yield c + after;
  }
}

function simulate(job, priority) {
  let miss = "", lost = 0, orders = 0;
  for (const order of permutations(Object.keys(job.eligible).join(""), job.calls)) {
    let free = priority;
    orders++;
    for (let i = 0; i < order.length; i++) {
      const next = [...free].find(t => job.eligible[order[i]].includes(t));
      if (!next) {
        if (!miss || miss.length > i+1) miss = order.slice(0, i+1);
        lost++;
        break;
      }
      free = free.replace(next, "");
    }
  }
  return {miss, orders, lost};
}

function crossCheck(job, priority) {
  const measured = compareMornings(job, priority);
  const expected = {rescued:0, introduced:0, lostBoth:0, servedBoth:0, example:""};
  for (const order of permutations(Object.keys(job.eligible).sort().join(""), job.calls)) {
    const oldMiss = traceCalls(job, job.teachers, order).endsWith("-");
    const newMiss = traceCalls(job, priority, order).endsWith("-");
    if (!oldMiss && newMiss && !expected.example) expected.example = order;
    expected[oldMiss ? newMiss ? "lostBoth" : "rescued" : newMiss ? "introduced" : "servedBoth"]++;
  }
  assert.deepEqual(plain(measured), expected);
}

async function compare(job) {
  const safe = [];
  for (const p of permutations(job.teachers, job.teachers.length)) {
    crossCheck(job, p);
    const expected = simulate(job, p);
    assert.deepEqual(plain(auditList(job, p)), expected);
    if (!expected.lost) safe.push(p);
  }
  assert.deepEqual(plain(await safePriorities(job)), safe);
}

test("scan teachers and compare with every caller order on all three-school tables", async () => {
  const lists = ["A","B","C","AB","AC","BC","ABC"];
  for (const a of lists) for (const b of lists) for (const c of lists) {
    for (const calls of [1,2,3]) await compare({teachers:"ABC", eligible:{a,b,c}, calls});
  }
  await compare(first);
  await compare(second);
  await compare({teachers:"ABCDE", eligible:{a:"ABC",b:"CD",c:"DE",d:"BA",e:"A"}, calls:4});
  await assert.rejects(priorityDesk({teachers:"AB", eligible:{a:"A",b:"A"}, calls:2}), /No list/);
  await assert.rejects(safePriorities({...first, teachers:"ABCDEFGHIJK"}), /supported/);
});

test("one school changes, every safe list changes, and one rare failure still counts", async () => {
  let pauses = 0;
  const a = await priorityDesk(first, async () => { pauses++; });
  const b = await priorityDesk(second);
  assert.ok(pauses > 1);
  assert.deepEqual(plain(a.safe), ["DCAB", "DCBA"]);
  assert.deepEqual(plain(b.safe), ["DBCA"]);
  assert.equal(a.minimum, 5);
  assert.equal(changedPairs("DCAB").length, a.minimum);
  assert.deepEqual(plain(auditList(first, "DBCA")), {orders:60, lost:1, miss:"deb"});
  assert.equal(traceCalls(first, "DBCA", "deb"), "DB-");
  assert.equal(traceCalls(second, "DCAB", "abc"), "AC-");
  assert.equal(traceCalls(first, "ABCD", "cab"), "A-");
  const check = (miss, priority) => a.grade(JSON.stringify({miss, priority}));
  assert.deepEqual(plain(check("ca","DCAB")),
    {verified:true,reason:"pass",example:true,minimum:5,changes:5,lost:0,excess:0});
  assert.equal(check("cad","DCAB").reason, "example");
  assert.equal(check("ab","DCAB").reason, "example");
  assert.equal(check("ab","DCBA").reason, "excess");
  assert.equal(check("ab","DCBA").excess, 1);
  assert.equal(check("ca","DBCA").reason, "unsafe");
  assert.equal(check("ca","DBCA").lost, 1);
  assert.equal(check("ca","DBCA").excess, null);
  assert.equal(check("ca","ABCD").lost, 26);
});

test("invalid responses do not count as demonstrated service failures", async () => {
  const desk = await priorityDesk(first);
  for (const raw of [
    "[]", "{", "{}", "null", '{"priority":"DCAB","miss":2}', '{"miss":"ca","priority":true}',
    '{"miss":"ac","\\u006diss":"ca","priority":"DCAB"}',
    '{"priority":"DCAB","miss":"ca","x":"y"}', '{"miss":"ca","priority":"DCAB","__proto__":null}',
    ' '.repeat(65536) + '{"miss":"ca","priority":"DCAB"}',
    ...["cc","cf","cabd","","A","ca\n"].map(miss => JSON.stringify({miss,priority:"DCAB"})),
    ...["DCAA","AC","ABCDE","dcab"].map(priority => JSON.stringify({miss:"ca",priority}))
  ]) {
    const score = desk.grade(raw);
    assert.equal(score.reason, "malformed");
    assert.equal(score.lost, null);
  }
});
