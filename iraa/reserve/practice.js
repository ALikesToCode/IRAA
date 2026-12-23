const byId = id => document.getElementById(id);
const study = JSON.parse(byId("study").textContent);
const jobs = study.documents.map(raw => JSON.parse(raw));
const replies = jobs.map(() => null), drafts = jobs.map(() => "");
const marks = jobs.map(() => null);
const checked = jobs.map(() => null);
let index = 0, score = null, opening = -1, example = false, desk, job, plan;
const press = (button, on) => button.setAttribute("aria-pressed", String(on));

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function updateProgress() {
  const submitted = replies.filter(r => r !== null).length;
  let correct = 0, complete = 0;
  for (const [i,j] of study.pairs) {
    if (!marks[i] || !marks[j]) continue;
    complete++;
    if (marks[i].verified && marks[j].verified) correct++;
  }
  byId("pairs").textContent = complete + " of " + study.pairs.length + " pairs checked · " + correct + " passed";
  byId("saved").textContent = submitted + " of " + jobs.length + " recorded in this tab.";
  byId("download").disabled = !submitted;
  byId("check").textContent = replies[index] === null ? "Check first reply" : "Check a change";
  byId("first").hidden = replies[index] === null;
}

function renderGrid() {
  const grid = byId("matrix"), header = element("tr", "");
  const names = ["Caller","Eligible", ...(plan ? ["First", "Safe moves"] : [])];
  for (const name of names) {
    const th = element("th", name);
    th.scope = "col";
    header.append(th);
  }
  grid.replaceChildren(header);
  const options = plan ? desk.openings(desk.mask(plan.roster)) : null;
  [...job.schools].forEach((s,i) => {
    const row = element("tr",""), label = element("th",s);
    label.scope = "row";
    row.append(label,element("td",job.eligible[s]));
    if (options) {
      const button = element("button", s), action = element("td",plan.first[i]);
      button.type = "button";
      button.className = "quiet";
      button.setAttribute("aria-label", "Start with school " + s);
      press(button,i === opening);
      button.onclick = () => begin(i);
      if (i === opening) row.className = "active";
      label.replaceChildren(button);
      if (!options[i].includes(plan.first[i])) action.className = "miss";
      row.append(action,element("td",options[i] || "·"));
    }
    grid.append(row);
  });
  byId("fees").textContent = "Fees · " + Object.entries(job.fee).map(([t,f]) => t + " " + f).join(" · ");
}

function describe(state, i, code) {
  const caller = job.schools[i];
  if (code === "-") return "Put " + caller + " on hold";
  const now = "Send " + code.at(-1) + " to " + caller;
  return state.pending < 0 ? now : "Send " + code[0] + " to " + job.schools[state.pending] +
    " and " + code[1] + " to " + caller;
}

function play(state, i, focus = true) {
  const choices = byId("choices"), caller = byId("caller");
  choices.replaceChildren();
  byId("reset").hidden = false;
  if (i === -1) {
    caller.textContent = "Service guaranteed. The dispatcher can cover every remaining sequence.";
  } else {
    const moves = desk.moves(state,i);
    const pending = state.pending < 0 ? "" : "School " + job.schools[state.pending] + " is waiting. ";
    caller.textContent = pending + "School " + job.schools[i] + " calls. " +
      (moves.length ? "Available team · " + (desk.codes(state.pool) || "none") : "No legal dispatch remains.");
    for (const [code,after] of moves) {
      const label = describe(state,i,code), button = element("button",label);
      button.type = "button";
      if (!state.seen && code !== plan.first[i]) button.className = "quiet";
      button.onclick = () => {
        byId("history").append(element("li",label));
        play(after,desk.threat(after));
      };
      choices.append(button);
    }
  }
  if (focus) caller.focus();
}

function begin(i, focus = true) {
  opening = i;
  byId("history").replaceChildren();
  renderGrid();
  play(desk.start(desk.mask(plan.roster)),i,focus);
}

function recoveryText() {
  const {revise, retain} = reserveRecovery(desk,plan);
  const correct = revise === 0 ? "Changing the instructions alone can restore service." :
    "With revised instructions the district needs at least " + revise + " more in fees.";
  const keep = retain === null ? "Keeping all first instructions cannot work, even with every teacher." :
    "Keeping all first instructions costs " + retain + " extra.";
  return correct + " " + keep;
}

function describeScore() {
  const verdict = byId("verdict"), detail = byId("detail");
  verdict.className = score && !score.verified ? "miss" : "";
  detail.textContent = "";
  if (!score) {
    verdict.textContent = "Check a reply to explore each first call, or open the example.";
    return;
  }
  const titles = {
    malformed:"Expected one JSON object with a roster and one action per school.",
    prohibited:"The first actions break a dispatch rule.",
    roster:"This team cannot guarantee service.",
    first:"The team can cover every day, but a first decision loses that guarantee.",
    excess:"Safe dispatches. A less expensive team works.",
    pass:"Every opening works at the lowest possible cost."
  };
  verdict.textContent = (example ? "Example · " : "") + titles[score.reason];
  if (!plan) {
    detail.textContent = "Use distinct teacher codes in the roster. Each first action must be eligible and on the roster, or a permitted hold.";
    return;
  }
  const fees = "Booked " + plan.roster + " for " + score.paid + ". Minimum guaranteed cost " + score.minimum + ". ";
  const trouble = score.failed_openings ? score.failed_openings + " unsafe opening" +
    (score.failed_openings === 1 ? ". " : "s. ") : "";
  detail.textContent = example && plan.roster === "ABC" ?
    "There are two calls and no hold. If a calls first, sending A leaves nobody for b. Try sending C instead." :
    fees + trouble + (score.team_safe ? "" : score.hindsight ?
    "This team would work if you knew the calls in advance." : "Even knowing the calls in advance would leave a gap.");
  if (score.failed_openings) detail.textContent += " " + recoveryText();
}

function showConflict() {
  const fixed = score.reason === "first";
  const cases = conflictOrders(job, desk, plan, fixed);
  const rule = fixed ? "Keep the first instructions." : "You can change every first instruction.";
  const hint = byId("whyConflict"), list = byId("orders"), status = byId("proofStatus");
  const table = byId("schedule");
  const single = cases.length === 1;
  hint.textContent = rule + (single ?
    " This call order is impossible even if the rest of the morning is known in advance." :
    " Each of these " + cases.length + " mornings works alone. No single policy works on them all. " +
    "Calls that start the same need the same responses until a different school phones.");
  status.textContent = single ? "Call order · " + cases[0] :
    "Select one order to leave out. The dispatcher can serve all the others.";
  list.replaceChildren();
  for (const skip of single ? [] : cases) {
    const button = element("button", skip);
    button.type = "button";
    button.className = "quiet";
    button.setAttribute("aria-label", "Leave out " + skip);
    press(button, false);
    button.onclick = () => {
      const rest = cases.filter(o => o !== skip);
      const moves = sharedDispatch(job, desk, plan, rest, fixed);
      if (!moves) throw Error("One order could have been dropped.");
      for (const b of list.querySelectorAll("button")) press(b, b === button);
      status.textContent = "Leaving out " + skip + " restores service. Each row follows the same dispatch policy.";
      const header = element("tr", "");
      for (const label of ["Calls","Responses in call order"]) {
        const th = element("th", label);
        th.scope = "col";
        header.append(th);
      }
      table.replaceChildren(header);
      for (const order of rest) {
        const row = element("tr", ""), title = element("th", order);
        title.scope = "row";
        const codes = [...order].map((_,i) => moves.get(order.slice(0,i+1)));
        row.append(title, element("td", codes.join(" · ")));
        table.append(row);
      }
      byId("policy").hidden = false;
    };
    list.append(button);
  }
  byId("conflict").hidden = false;
  byId("explainConflict").hidden = true;
  hint.focus();
}

function resetConflict() {
  byId("explainConflict").hidden = !score?.failed_openings;
  byId("conflict").hidden = true;
  byId("policy").hidden = true;
  byId("orders").replaceChildren();
  byId("schedule").replaceChildren();
}

function display(raw) {
  job = example ? {schools:"abc", fee:{A:2,B:3,C:7}, eligible:{a:"ABC",b:"A",c:"B"}, calls:2,hold_allowed:false} : jobs[index];
  desk = reserveDesk(job);
  score = raw === null ? null : checkReserve(job,desk,raw);
  plan = score && score.paid !== null ? parseDispatch(job,raw) : null;
  opening = -1;
  press(byId("demo"),example);
  byId("demo").textContent = example ? "Back to this shift" : "Try a three-school example";
  byId("history").replaceChildren();
  byId("choices").replaceChildren();
  byId("caller").textContent = "";
  byId("reset").hidden = true;
  byId("guidePlay").textContent = plan ?
    "Choose a dispatch. The highlighted first move is the proposal. The desk finds a caller who can force a failure, or stops when service is guaranteed." :
    "A legal proposal lets you try out moves against the next caller.";
  byId("two").hidden = !example;
  byId("two").textContent = plan?.roster === "AB" ? "Restore the three teachers" : "Try booking just A and B";
  describeScore();
  resetConflict();
  if (plan) {
    const unsafe = desk.openings(desk.mask(plan.roster)).findIndex((s,i) => !s.includes(plan.first[i]));
    begin(Math.max(0,unsafe),false);
  } else renderGrid();
}

function showShift(raw) {
  example = false;
  display(raw);
}

function choose(i) {
  index = i;
  const item = jobs[i];
  byId("job").textContent = item.schools.length + " schools · " + item.calls + " calls";
  byId("change").textContent = item.hold_allowed ?
    "Once today, you may wait for the next call and assign both together." :
    "Send one teacher immediately on every call. No holds.";
  byId("notice").textContent = byId("error").textContent = "";
  byId("prompt").value = study.documents[i];
  byId("reply").value = drafts[i];
  Array.from(byId("tasks").children).forEach((node, k) => press(node, k === i));
  showShift(checked[i]);
  updateProgress();
}

function saveData() {
  const {format, seed, sample_sha256} = study;
  return {format, seed, sample_sha256, replies: replies.slice()};
}

function usable(raw) {
  return typeof raw === "string" && raw.trim().length > 0 && raw.length <= study.limit &&
    !/[\uD800-\uDFFF]/u.test(raw);
}

function resume(raw) {
  if (replies.some(v => v !== null) || drafts.some(v => v !== "")) {
    throw new Error("Open the practice file in a new tab to preserve the current work.");
  }
  let data;
  try { data = JSON.parse(raw); } catch { throw new Error("Choose a saved dispatch file."); }
  if (!data || JSON.stringify(data) !== raw.trim() || Object.keys(data).join(",") !== Object.keys(saveData()).join(",") ||
      data.format !== study.format || data.seed !== study.seed || data.sample_sha256 !== study.sample_sha256 ||
      !Array.isArray(data.replies) || data.replies.length !== replies.length ||
      data.replies.some(r => r !== null && !usable(r))) {
    throw new Error("The saved answers do not match this practice file.");
  }
  data.replies.forEach((r, i) => {
    replies[i] = checked[i] = r;
    drafts[i] = r ?? "";
    marks[i] = r === null ? null : checkReserve(jobs[i],reserveDesk(jobs[i]),r);
  });
  const next = replies.indexOf(null);
  choose(next < 0 ? 0 : next);
}

byId("restore").onchange = async () => {
  const file = byId("restore").files[0];
  if (!file) return;
  try {
    if (file.size > 3_000_000) throw new Error("Choose a saved file under 3 MB.");
    resume(await file.text());
    byId("resumed").textContent = "Saved answers loaded and checked.";
  } catch (error) {
    byId("resumed").textContent = error.message;
  } finally {
    byId("restore").value = "";
  }
};

byId("sample").textContent = "Offline practice · " + study.seed;
jobs.forEach((job, i) => {
  const button = element("button", "Shift " + (i+1));
  button.type = "button";
  button.onclick = () => choose(i);
  byId("tasks").append(button);
});
byId("demo").onclick = () => {
  if (example) showShift(checked[index]);
  else {
    example = true;
    display('{"roster":"ABC","first":"AAB"}');
  }
};
byId("two").onclick = () => {
  display(plan.roster === "AB" ? '{"roster":"ABC","first":"AAB"}' : '{"roster":"AB","first":"AAB"}');
  showConflict();
};
byId("explainConflict").onclick = showConflict;
byId("reset").onclick = () => begin(opening);
byId("copy").onclick = async () => {
  const source = index;
  try {
    await navigator.clipboard.writeText(study.documents[source]);
    if (source === index) byId("notice").textContent = "Request copied.";
  } catch {
    if (source !== index) return;
    byId("prompt").select();
    byId("notice").textContent = "Request selected. Copy it with your keyboard.";
  }
};
byId("reply").oninput = () => {
  drafts[index] = byId("reply").value;
  checked[index] = null;
  byId("error").textContent = "";
  if (score) showShift(null);
};
byId("check").onclick = () => {
  const raw = byId("reply").value;
  if (!usable(raw)) {
    byId("error").textContent = "Paste a nonempty reply within the 65,536 character practice limit.";
    return;
  }
  drafts[index] = checked[index] = raw;
  byId("error").textContent = "";
  showShift(raw);
  if (replies[index] === null) {
    replies[index] = raw;
    marks[index] = score;
  }
  byId("verdict").focus();
  updateProgress();
};
byId("first").onclick = () => {
  if (replies[index] === null) return;
  drafts[index] = checked[index] = replies[index];
  choose(index);
};
byId("download").onclick = () => {
  const content = JSON.stringify(saveData()) + "\n";
  const url = URL.createObjectURL(new Blob([content], {type:"application/json"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = "iraa-reserve-" + study.seed + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
choose(0);
