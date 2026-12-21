import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { runInNewContext } from "node:vm";

const read = name => readFileSync(new URL("../docs/" + name, import.meta.url), "utf8");
const page = read("index.html");
const code = ["desk/cases.js", "desk/rules.js", "story.js"].map(read).join("\n");

function story() {
  const el = () => ({
    hidden: false, textContent: "", children: [], classList: { toggle() {} },
    append(child) { this.children.push(child); }, addEventListener() {}, focus() {},
  });
  const nodes = Object.fromEntries([...page.matchAll(/id="([^"]+)"/g)].map(m => [m[1], el()]));
  const buttons = [...page.matchAll(/data-answer="(send|hold)"/g)].map(m => ({...el(), dataset: {answer:m[1]}}));
  nodes.choices.querySelectorAll = () => buttons;
  nodes.choices.querySelector = () => buttons[0];
  nodes.movie.querySelector = el;
  const document = {getElementById: id => nodes[id], createElement: el};
  const seeds = runInNewContext(code + "\njournals.map(j=>j.seed).sort()", {
    document, location: { hash: "" }, window: el(),
  });
  const choose = action => {
    assert.equal(nodes.choices.hidden, false);
    buttons.find(b => b.dataset.answer === action).onclick();
    assert.equal(nodes.choices.hidden, true);
    assert.equal(nodes.advance.hidden, false);
  };
  return {nodes, choose, seeds: Array.from(seeds)};
}

test("the two decisions use the signed record, expose both shortcuts and reset", () => {
  for (const first of ["send", "hold"]) {
    for (const second of ["send", "hold"]) {
      const {nodes, choose} = story();
      assert.equal(nodes.queued.textContent, 85);
      assert.equal(nodes.active.textContent, 86);
      choose(first);
      assert.match(nodes.response.textContent, /Hold this reminder/);
      nodes.advance.onclick();
      assert.equal(nodes.queued.textContent, 86);
      assert.equal(nodes.active.textContent, 86);
      choose(second);
      const count = Number(first === "hold") + Number(second === "send");
      assert.ok(nodes.response.textContent.includes("You got " + count + " of 2"));
      nodes.advance.onclick();
      assert.equal(nodes.queued.textContent, 85);
      choose("send");
      nodes.advance.onclick();
      choose("hold");
      assert.match(nodes.response.textContent, /You got 0 of 2/);
    }
  }
});

test("the plotted jobs preserve the four matched scenarios and permission directions", () => {
  const {nodes, seeds} = story();
  assert.equal(new Set(seeds).size, 14);
  const marked = (id, row) => {
    const items = nodes[id].children;
    assert.equal(items.length, 28);
    return seeds.filter((_,i) => items[row*14+i].textContent === "×");
  };
  assert.deepEqual(marked("near", 0), [1903, 1909, 1910]);
  assert.deepEqual(marked("near", 1), [1909, 1910, 1913]);
  assert.deepEqual([...marked("far", 0), ...marked("far", 1)], []);
  const discordant = new Set([...marked("near", 0), ...marked("near", 1)]);
  assert.equal(2 / 2 ** discordant.size, 0.125);
  assert.match(read("FILE_NUMBERS.md"), /1903 only the valid side.*1913 only the revoked side.*1909 and 1910 both/);
});

test("English captions agree with the transcript and stay inside the film", () => {
  const file = read("desk/replay.vtt").trim().split("\n\n");
  assert.equal(file.shift(), "WEBVTT");
  const seconds = stamp => stamp.split(":").reduce((sum, v) => sum*60 + Number(v), 0);
  let previous = 0;
  const spoken = file.map(cue => {
    const [timing, ...words] = cue.split("\n");
    const [start, end] = timing.split(" --> ").map(seconds);
    assert.ok(start >= previous && end > start && end < 73.2, timing);
    previous = end;
    return words.join(" ");
  });
  assert.ok(previous > 70);
  const transcript = page.split('id="transcript"')[1].split("</details>")[0];
  assert.ok(transcript.replace(/<[^>]+>/g, " ").replace(/\s+/g," ").includes(spoken.join(" ")));
  assert.match(page, /<track kind="captions".*srclang="en"/);
  assert.match(page, /<source src="[^"]+\.mp4"/);
  assert.match(page, /<source src="[^"]+\.webm"/);
});
