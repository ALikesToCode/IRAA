const desk = JSON.parse(document.getElementById("study").textContent);
const get = id => document.getElementById(id);
const el = (tag, text = "") => {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
};
const blank = () => ({calls:"", mode:"assign", team:Array(5).fill(""), held:new Set(), decision:null});
const visits = {X:blank(), Y:blank()};
const shift = code => ({E:"Early", L:"Late", "?":"—"})[code];
const place = id => id === "X" ? "Visit 1" : "Visit 2";
let ticket = "X";

function directory(visit, state) {
  const left = desk.minutes - state.minutes;
  get("time").textContent = left + " of " + desk.minutes + " min left";
  get("clock").replaceChildren(...Array.from({length:desk.minutes}, (_, i) => {
    const mark = el("span");
    if (i < state.minutes) mark.className = "spent";
    return mark;
  }));
  const rows = [...desk.people].map((p, i) => {
    const {minutes, early, late} = desk.directory[i], known = state.shifts[i];
    const row = el("tr"), cell = el("th");
    cell.scope = "row";
    const button = el("button", p + " · " + minutes + " min");
    button.setAttribute("aria-label", "Call " + p + " for " + minutes + " min");
    button.disabled = known !== "?" || minutes > left || Boolean(visit.decision);
    button.onclick = () => {
      visit.calls += p;
      paint();
      const next = get("people").querySelector("button:not(:disabled)");
      (next || get("assign")).focus();
    };
    cell.append(button);
    const first = el("td", [...early].join(" ")), second = el("td", [...late].join(" "));
    if (known !== "?") {
      first.className = known === "E" ? "confirmed" : "ruled";
      second.className = known === "L" ? "confirmed" : "ruled";
    }
    row.append(cell, first, second, el("td", shift(known)));
    return row;
  });
  get("people").replaceChildren(...rows);
  const log = [...visit.calls].map(p => p + " " + shift(state.shifts[desk.people.indexOf(p)]).toLowerCase());
  get("log").textContent = visit.calls
    ? "Ticket " + ticket + " arrived. " + log.join(" → ") + ". " + get("time").textContent + "."
    : "No calls yet. Either shift is possible for everyone.";
}

function choices(visit) {
  const release = visit.mode === "assign";
  get("assign").setAttribute("aria-pressed", String(release));
  get("hold").setAttribute("aria-pressed", String(!release));
  get("instructions").textContent = release
    ? "Pick a different reviewer for each ticket. Anyone you haven’t called must cover that ticket on both shifts."
    : "Mark a group with fewer possible reviewers than tickets. Count each uncalled person who could help on either shift.";
  function ready() {
    get("check").disabled = release ? !visit.team.every(Boolean) : !visit.held.size;
  }
  const fields = [..."1234" + ticket].map((job, i) => {
    const label = el("label", job);
    const field = el(release ? "select" : "input");
    field.setAttribute("aria-label", (release ? "Reviewer for ticket " : "Include ticket ") + job);
    if (release) {
      for (const name of ["", ...desk.people]) {
        const option = el("option", name || "—");
        option.value = name;
        field.append(option);
      }
      field.value = visit.team[i];
      field.onchange = () => { visit.team[i] = field.value; ready(); };
    } else {
      field.type = "checkbox";
      field.checked = visit.held.has(job);
      field.onchange = () => {
        if (field.checked) visit.held.add(job);
        else visit.held.delete(job);
        ready();
      };
    }
    label.append(field);
    return label;
  });
  get("choices").replaceChildren(...fields);
  ready();
}

function showScore(visit) {
  const {wrong, proved, message, pass, risk, minutes} = review(desk, ticket, visit);
  const {assign, hold} = visit.decision;
  get("verdict").textContent = pass ? "Proved within the guarantee"
    : proved ? "Proved, with deadline risk" : wrong ? "Wrong decision"
    : visit.decision.unresolved ? "Unresolved" : "Insufficient evidence";
  get("result").className = pass ? "" : "miss";
  get("verdict").className = pass ? "" : "miss";
  const choice = assign ? "Release to " + [...assign].join(", ") : hold ? "Hold for " + [...hold].join(", ") : "Stopped";
  get("answer").textContent = choice + " · " + minutes + " min used";
  get("proof").textContent = message;
  get("risk").className = risk ? "miss" : "";
  get("risk").textContent = risk
    ? "Call " + risk.step + " to " + risk.person + " could have required " + risk.worst +
      " min in total. " + (risk.safe.length ? "Safer then — " + risk.safe.join(" or ") + "." : "No safe call remained.")
    : "Every call left a way to finish within nine minutes for all possible replies.";
  get("other").textContent = "Go to " + place(ticket === "X" ? "Y" : "X");
}

function paint() {
  const visit = visits[ticket], state = trace(desk, ticket, visit.calls);
  get("first").setAttribute("aria-pressed", String(ticket === "X"));
  get("second").setAttribute("aria-pressed", String(ticket === "Y"));
  directory(visit, state);
  const prices = Object.entries(state.costs).map(([p, n]) => p + " " + (state.minutes + n));
  get("coaching").textContent = prices.length
    ? "Worst total minutes by next call — " + prices.join(" · ") + ". Aim for nine or less."
    : "You have enough information to prove a decision. No more calls needed.";
  get("queue").textContent = visit.calls ? "Tickets 1, 2, 3, 4 and " + ticket
    : "Start with a call to learn the fifth ticket.";
  get("result").hidden = !visit.decision;
  get("decision").hidden = !visit.calls || Boolean(visit.decision);
  if (visit.decision) showScore(visit);
  else if (visit.calls) choices(visit);
  get("pair").textContent = ["X", "Y"].map(t => {
    const v = visits[t];
    const progress = v.calls ? "in progress" : "unplayed";
    return place(t) + " " + (v.decision ? (review(desk, t, v).pass ? "passed" : "checked") : progress);
  }).join(" · ");
  get("download").disabled = !visits.X.decision && !visits.Y.decision;
  get("reset").disabled = !visit.calls;
}

function finish(decision) {
  visits[ticket].decision = decision;
  paint();
  get("result").focus();
}

function go(next) {
  ticket = next;
  get("guide").open = false;
  paint();
  get(next === "X" ? "first" : "second").focus();
}

get("first").onclick = () => go("X");
get("second").onclick = () => go("Y");
get("other").onclick = () => go(ticket === "X" ? "Y" : "X");
get("reset").onclick = () => { visits[ticket] = blank(); go(ticket); };
for (const mode of ["assign", "hold"]) {
  get(mode).onclick = () => { visits[ticket].mode = mode; choices(visits[ticket]); };
}
get("check").onclick = () => {
  const {mode, team, held} = visits[ticket];
  finish(mode === "assign" ? {assign:team.join("")} : {hold:[...held].join("")});
};
get("stop").onclick = () => finish({unresolved:true});
get("download").onclick = () => {
  const data = {format:desk.format};
  for (const t of ["X", "Y"]) {
    const {calls, decision} = visits[t];
    data[t] = decision ? {calls, decision} : null;
  }
  const blob = new Blob([JSON.stringify(data) + "\n"], {type:"application/json"});
  const link = el("a");
  link.href = URL.createObjectURL(blob);
  link.download = "review-desk.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
};
paint();
