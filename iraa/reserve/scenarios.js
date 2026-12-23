"use strict";

// One action at each observed prefix. A schedule chosen for a complete
// order may require the dispatcher to know something that is still hidden.
function sharedDispatch(job, desk, plan, orders, fixed) {
  const responses = new Map(), rejected = new Set();
  function serve(prefix, state, cases) {
    if (prefix.length === job.calls) return true;
    const key = [prefix, state.pool, state.pending, state.hold].join("/");
    if (rejected.has(key)) return false;
    const groups = new Map();
    for (const order of cases) {
      const next = order[prefix.length];
      if (!groups.has(next)) groups.set(next, []);
      groups.get(next).push(order);
    }
    for (const [school, group] of groups) {
      const i = job.schools.indexOf(school);
      const branch = prefix + school;
      const valid = desk.moves(state, i).some(([action, after]) => {
        if (fixed && !prefix && action !== plan.first[i]) return false;
        if (!serve(branch, after, group)) return false;
        responses.set(branch, action);
        return true;
      });
      if (!valid) {
        rejected.add(key);
        return false;
      }
    }
    return true;
  }
  return serve("", desk.start(desk.mask(plan.roster)), orders) ? responses : null;
}

function shortageOrder(job, desk, state) {
  const schools = [...job.schools].filter((_, i) => !(state.seen & (1 << i)));
  const left = job.calls - (job.schools.length - schools.length);
  const pending = state.pending < 0 ? "" : job.schools[state.pending];
  const pool = desk.codes(state.pool);
  const available = new Map([...pending, ...schools].map(s =>
    [s, [...job.eligible[s]].filter(t => pool.includes(t))]));
  function collect(group, rest, n) {
    if (!n) {
      const selected = group.filter(s => s !== pending).sort();
      if (selected.length > left || new Set(group.flatMap(s => available.get(s))).size >= group.length) {
        return null;
      }
      return selected.concat(schools.filter(s => !group.includes(s))).slice(0, left).join("");
    }
    for (let i = 0; i <= rest.length - n; i++) {
      const order = collect([...group,rest[i]], rest.slice(i+1), n-1);
      if (order !== null) return order;
    }
    return null;
  }
  for (let n = 1; n <= left + pending.length; n++) {
    const order = collect([], [...pending, ...schools], n);
    if (order !== null) return order;
  }
  return null;
}

function conflictOrders(job, desk, plan, fixed) {
  const start = desk.start(desk.mask(plan.roster)), cache = new Map();
  function find(state) {
    const key = [state.seen, state.pool, state.pending, state.hold].join("/");
    if (cache.has(key)) return cache.get(key);
    const shortage = shortageOrder(job, desk, state);
    if (shortage !== null) return [shortage];
    let i = desk.threat(state);
    if (fixed && !state.seen) {
      const unsafe = desk.openings(state.pool)
        .map((valid, j) => ({j, alternatives:desk.moves(state, j).length, valid}))
        .filter(({valid,j}) => !valid.includes(plan.first[j]));
      unsafe.sort((a,b) => a.alternatives - b.alternatives);
      i = unsafe[0].j;
    }
    if (i === -1) throw Error("A common dispatch exists.");
    const orders = new Set();
    for (const [code, after] of desk.moves(state, i)) {
      if (fixed && !state.seen && code !== plan.first[i]) continue;
      for (const rest of find(after)) orders.add(job.schools[i] + rest);
    }
    const sorted = [...orders].sort();
    cache.set(key, sorted);
    return sorted;
  }
  let cases = find(start);
  if (sharedDispatch(job, desk, plan, cases, fixed)) throw Error("Recheck the conflict.");
  // Deleting more orders cannot invalidate a dispatch that already works.
  for (const order of [...cases].reverse()) {
    const rest = cases.filter(o => o !== order);
    if (!sharedDispatch(job, desk, plan, rest, fixed)) cases = rest;
  }
  return cases;
}
