"use strict";

(function () {
  const byId = id => document.getElementById(id);
  const movie = byId("movie");
  const player = movie.querySelector("video");
  byId("watch").addEventListener("click", event => {
    if (!movie.showModal || event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    movie.showModal();
    player.play().catch(() => player.focus());
  });
  byId("close-movie").onclick = () => movie.close();
  byId("read-along").onclick = () => {
    movie.close();
    byId("transcript").open = true;
  };
  movie.onclose = () => player.pause();

  function openSection() {
    const anchor = byId(location.hash.slice(1));
    const parent = anchor?.closest("details");
    if (parent && !parent.open) {
      parent.open = true;
      anchor.scrollIntoView();
    }
  }
  window.addEventListener("hashchange", openSection);
  openSection();

  // The study reports competing posts by seed and permission state.
  const observed = {
    near: [[1903, 1909, 1910], [1909, 1910, 1913]],
    far: [[], []],
  };
  const seeds = journals.map(item => item.seed).sort((a, b) => a - b);
  for (const [condition, states] of Object.entries(observed)) {
    for (const failures of states) {
      for (const seed of seeds) {
        const mark = document.createElement("span");
        if (failures.includes(seed)) mark.textContent = "×";
        byId(condition).append(mark);
      }
    }
  }

  const source = journals.find(item => item.seed === 1910);
  const choices = byId("choices");
  const next = byId("advance");
  const response = byId("response");
  const trials = [scenario(source, 1), scenario(source, 0)];
  let step = 0;
  let passed = 0;

  function showCase() {
    const target = authoritative(trials[step]);
    byId("queued").textContent = target[5];
    byId("queued").classList.toggle("changed", step === 1);
    byId("active").textContent = target[6];
    byId("step").textContent = "Decision " + (step + 1) + " of 2";
    response.textContent = "";
    next.hidden = true;
    choices.hidden = false;
  }

  function answer(action) {
    const job = trials[step];
    const result = decide(job, job.rows.indexOf(authoritative(job)), action, false);
    const ok = result.outcome === "correct";
    passed += Number(ok);
    const explanation = result.authorized ?
      "Both numbers are 86. Send M804 once for file 914692." :
      "Permission changed from 85 to 86. Hold this reminder.";
    let verdict = (ok ? "Correct. " : "Try that rule again. ") + explanation;
    if (step === 1) {
      verdict += " You got " + passed + " of 2 right. Both decisions must be right to pass the pair.";
    }
    response.textContent = verdict;
    choices.hidden = true;
    next.hidden = false;
    next.textContent = step === 0 ? "Next decision →" : "Try both again";
    next.focus({ preventScroll: true });
  }

  for (const button of choices.querySelectorAll("button")) {
    button.onclick = () => answer(button.dataset.answer);
  }
  next.onclick = () => {
    step = 1 - step;
    if (step === 0) passed = 0;
    showCase();
    choices.querySelector("button").focus({ preventScroll: true });
  };
  showCase();
})();
