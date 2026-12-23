// The desk is a scratch copy. Moving a teacher never edits a recorded reply.
const exampleDays = [
  {teachers:"ABCD", calls:3, eligible:{a:"A",b:"B",c:"AC",d:"ACD",e:"BCD"}},
  {teachers:"ABCD", calls:3, eligible:{a:"A",b:"BC",c:"AC",d:"ACD",e:"BCD"}}
];

// Compare full mornings. Let one clerk finish even after the other has failed.
function compareMornings(job, priority) {
  const schools = Object.keys(job.eligible).sort();
  const {clz32} = Math;
  const masks = order => schools.map(s => [...job.eligible[s]].reduce(
    (bits, t) => bits | (1 << order.indexOf(t)), 0));
  const before = masks(job.teachers), after = masks(priority);
  const result = {rescued:0, introduced:0, lostBoth:0, servedBoth:0, example:""};
  const path = [];

  function send(free, eligible) {
    const options = free < 0 ? 0 : free & eligible;
    return options ? free ^ (options & -options) : -1;
  }

  function visit(unseen, oldFree, newFree, depth) {
    for (let bits = unseen; bits; bits &= bits - 1) {
      const caller = bits & -bits, i = 31 - clz32(caller);
      const a = send(oldFree, before[i]), b = send(newFree, after[i]);
      path[depth] = schools[i];
      if (depth + 1 < job.calls) visit(unseen ^ caller, a, b, depth + 1);
      else if (a < 0 && b < 0) result.lostBoth++;
      else if (a < 0) result.rescued++;
      else if (b < 0) {
        result.introduced++;
        if (!result.example) result.example = path.join("");
      } else result.servedBoth++;
    }
  }

  const free = (1 << priority.length) - 1;
  visit((1 << schools.length) - 1, free, free, 0);
  return result;
}

function showEffect(job, priority, result) {
  const message = byId("effect"), button = byId("newMiss");
  button.hidden = true;
  if (priority === job.teachers) {
    message.textContent = "This is the alphabetical list. Move a teacher to compare coverage.";
    return "";
  }
  const {rescued, introduced, servedBoth, lostBoth, example} = compareMornings(job, priority);
  if (lostBoth + introduced !== result.lost || servedBoth + rescued !== result.orders - result.lost) {
    throw new Error("The two replays disagree about coverage.");
  }
  message.textContent = "Covers " + number(rescued) + " of " + number(rescued + lostBoth) +
    " mornings missed by the alphabetical list. Misses " + number(introduced) + " of " +
    number(servedBoth + introduced) + " it served.";
  button.hidden = !example;
  return example;
}

function dispatchCell(teacher) {
  const cell = element("td", teacher === "-" ? "Missed" : teacher || "Stopped");
  if (teacher === "-") cell.className = "lost";
  return cell;
}

function inspectList(view, original, complaint, examples) {
  let priority = original, selected = original[0], order = complaint;
  let current = view, result, newMiss;
  const lab = byId("lab");
  lab.hidden = false;
  byId("days").hidden = byId("explain").hidden = byId("incident").hidden = !examples;
  byId("submitted").textContent = examples ? "Reset list" : "Submitted list";

  function showCalls() {
    const {job} = current;
    const sent = traceCalls(job, priority, order);
    const stopped = sent.endsWith("-");
    order = order.slice(0, sent.length);
    const done = stopped || order.length === job.calls;
    const alphabetical = traceCalls(job, job.teachers, order);
    const table = byId("trace");
    table.replaceChildren();
    for (let i = 0; i < order.length; i++) {
      const row = element("tr");
      const school = element("th", order[i]);
      school.scope = "row";
      row.append(school, element("td", job.eligible[order[i]]),
        dispatchCell(sent[i]), dispatchCell(alphabetical[i]));
      table.append(row);
    }
    byId("traceNote").textContent = order ? "Calls " + [...order].join(" → ") :
      "Select any school to take the first call.";
    const message = stopped ? "School " + order.at(-1) + " has no eligible teacher left." :
      done ? "Every school that called received a teacher." : "Choose the next school.";
    byId("actionNote").textContent = message;
    const callers = byId("callers");
    callers.replaceChildren();
    for (const school of Object.keys(job.eligible)) {
      const button = control(school, () => {
        order += school;
        showCalls();
        const next = Array.from(callers.children).find(b => !b.disabled);
        (next || byId("undo")).focus();
      });
      button.disabled = done || order.includes(school);
      button.title = "Can use " + [...job.eligible[school]].join(", ");
      callers.append(button);
    }
    byId("start").disabled = byId("undo").disabled = !order;
    byId("failure").disabled = !result.lost;
  }

  function showList() {
    const list = byId("list");
    list.replaceChildren();
    for (const teacher of priority) {
      const button = control(teacher, () => {
        selected = teacher;
        showList();
        list.children[priority.indexOf(teacher)].focus();
      });
      press(button, selected === teacher);
      list.append(button);
    }
    byId("earlier").disabled = selected === priority[0];
    byId("later").disabled = selected === priority.at(-1);
    byId("earlier").textContent = "Move " + selected + " earlier";
    byId("later").textContent = "Move " + selected + " later";
  }

  function refresh(next, calls) {
    priority = next;
    const {job, desk} = current;
    result = auditList(job, priority);
    newMiss = showEffect(job, priority, result);
    const {orders, lost} = result;
    const pairs = changedPairs(priority);
    byId("coverage").textContent = number(orders-lost) + " / " + number(orders);
    byId("changes").textContent = String(pairs.length);
    byId("reversals").textContent = pairs.length ? pairs.map(p => p[0] + " before " + p[1]).join(", ") :
      "Teachers are still in alphabetical order.";
    const outcome = byId("outcome");
    outcome.className = lost ? "miss" : "";
    outcome.textContent = lost ? number(lost) + (lost === 1 ? " morning fails." : " mornings fail.") :
      pairs.length === desk.minimum ? "Safe with the fewest changes." :
        "Safe. You can reverse " + (pairs.length - desk.minimum) + " fewer " +
        (pairs.length - desk.minimum === 1 ? "pair." : "pairs.");
    order = result.miss || calls;
    showList();
    showCalls();
  }

  function move(step) {
    const letters = [...priority], i = letters.indexOf(selected);
    if (!letters[i+step]) return;
    [letters[i], letters[i+step]] = [letters[i+step], letters[i]];
    refresh(letters.join(""), order);
    if (byId(step < 0 ? "earlier" : "later").disabled) {
      byId("list").children[i+step].focus();
    }
  }

  function loadDay(day) {
    current = day;
    const {job} = current;
    byId("labTitle").textContent = examples ? "Three calls, four teachers" : "Try changes · " + job.calls + " calls";
    const info = byId("directory");
    info.replaceChildren();
    for (const [school, staff] of Object.entries(job.eligible)) {
      info.append(element("dt", school), element("dd", staff));
    }
    if (examples) {
      press(byId("monday"), current === examples[0]);
      press(byId("tuesday"), current === examples[1]);
    }
    refresh(priority, order);
  }

  byId("earlier").onclick = () => move(-1);
  byId("later").onclick = () => move(1);
  byId("best").onclick = () => refresh(current.desk.best[0], order);
  byId("original").onclick = () => refresh(current.job.teachers, order);
  byId("submitted").onclick = () => refresh(original, complaint);
  byId("failure").onclick = () => { order = result.miss; showCalls(); };
  byId("newMiss").onclick = () => { order = newMiss; showCalls(); };
  byId("undo").onclick = () => { order = order.slice(0, -1); showCalls(); };
  byId("start").onclick = () => { order = ""; showCalls(); };
  if (examples) {
    byId("incident").onclick = () => {
      priority = "BDCA";
      loadDay(examples[1]);
    };
    byId("monday").onclick = () => loadDay(examples[0]);
    byId("tuesday").onclick = () => loadDay(examples[1]);
  }
  loadDay(view);
}
