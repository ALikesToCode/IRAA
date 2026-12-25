import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const IRAA_DIR = path.resolve(import.meta.dirname, "..");
const SITE_DIR = path.join(IRAA_DIR, "docs");

const html = fs.readFileSync(path.join(SITE_DIR, "index.html"), "utf8");
const cssFiles = ["styles.css", "lab.css", "studies.css"];
const css = cssFiles
  .map((name) => fs.readFileSync(path.join(SITE_DIR, name), "utf8"))
  .join("\n");
const appJs = fs.readFileSync(path.join(SITE_DIR, "app.js"), "utf8");
const graderJs = fs.readFileSync(path.join(SITE_DIR, "grader.js"), "utf8");
const grader = require(path.join(SITE_DIR, "grader.js"));

const measurements = JSON.parse(
  fs.readFileSync(path.join(IRAA_DIR, "docs/MEASUREMENTS.json"), "utf8")
);
const fileNumbersDoc = fs.readFileSync(path.join(IRAA_DIR, "docs/FILE_NUMBERS.md"), "utf8");
const freshReviewDoc = fs.readFileSync(path.join(IRAA_DIR, "docs/FRESH_REVIEW.md"), "utf8");

function fmt(n) {
  return n.toLocaleString("en-US");
}

test("required links and link labels are present", () => {
  assert.match(html, /href="\.\/desk\/replay\.mp4"/);
  assert.match(html, /IRAA\/tree\/main\/examples\/migrations/);
  assert.ok(html.includes('<a href="https://github.com/ALikesToCode/IRAA/blob/main/docs/HARDER_JOBS.md">Compare models on harder jobs</a>'));
  assert.ok(html.includes('<a href="https://github.com/ALikesToCode/IRAA/blob/main/docs/BASH_BRACES.md">See twelve chats agree on one wrong function</a>'));
  for (const page of ["HARDER_JOBS.md", "BASH_BRACES.md"]) assert.ok(fs.statSync(path.join(IRAA_DIR, "docs", page)).size, page);
  for (const target of ["docs/desk/index.html", "docs/desk/replay.mp4", "docs/PAIRED_CHECKS.md", "examples/migrations/README.md"]) {
    assert.ok(fs.statSync(path.join(IRAA_DIR, target)).size, target);
  }
  assert.match(html, /href="\.\/desk\/"[^>]*>Try the reminder desk<\/a>/);
  assert.match(
    html,
    /href="https:\/\/github\.com\/ALikesToCode\/IRAA\/blob\/main\/docs\/PAIRED_CHECKS\.md"[^>]*>Technical report<\/a>/
  );
  assert.match(html, /https:\/\/github\.com\/ALikesToCode\/IRAA\/blob\/main\/docs\/FILE_NUMBERS\.md/);
  assert.match(html, /https:\/\/github\.com\/ALikesToCode\/IRAA\/blob\/main\/docs\/FRESH_REVIEW\.md/);
  assert.match(html, /https:\/\/github\.com\/ALikesToCode\/IRAA\/blob\/main\/docs\/MEASUREMENTS\.json/);
});

test("no unrelated affiliation, private data, analytics or external assets", () => {
  const combined = [html, css, appJs, graderJs].join("\n");
  assert.doesNotMatch(combined, /openai|chatgpt|voyager/i);
  assert.doesNotMatch(combined, /\/home\/|\/Users\/|mailto:/i);
  assert.doesNotMatch(combined, /google-analytics|gtag|plausible|segment|umami|fonts\.googleapis|cdn\.jsdelivr|unpkg\.com/i);
  assert.doesNotMatch(html, /<(script|link|img)[^>]*(src|href)="https?:\/\//i);
  assert.doesNotMatch(css, /@import\s+url\(|url\(["']?https?:\/\//i);
});

test("MEASUREMENTS.json totals match page text", () => {
  const s = measurements.studies.counts;
  const c = measurements.checks.counts;
  const runCount = Object.keys(measurements.studies.runs).length;
  const checkRunCount = Object.keys(measurements.checks.runs).length;

  assert.ok(html.includes(measurements.format), "missing format id");
  assert.ok(html.includes(fmt(s.graded)), "missing graded count");
  assert.ok(html.includes(fmt(s.planned)), "missing planned count");
  assert.ok(html.includes(String(s.ungraded)), "missing ungraded count");
  assert.ok(html.includes(fmt(s.coverage.finished)), "missing finished count");
  assert.ok(html.includes(String(s.coverage.malformed)), "missing malformed count");
  assert.ok(html.includes(String(s.coverage.withheld)), "missing withheld count");
  assert.ok(html.includes(String(s.coverage.provider_error)), "missing provider_error count");
  assert.ok(html.includes(String(s.coverage.budget)), "missing budget count");
  assert.ok(html.includes(String(s.coverage.interrupted)), "missing interrupted count");
  assert.ok(html.includes(`${c.graded}/${c.planned}`), "missing check ratio");
  assert.ok(html.includes(`${runCount}</span> study runs`), "missing study run count");
  assert.ok(html.includes(`${checkRunCount}</span> check runs`), "missing check run count");

  const fnRun = measurements.studies.runs["luna-file-numbers"];
  assert.equal(fnRun.planned, 56);
  assert.equal(fnRun.ungraded, 0);

  const j1801 = measurements.studies.runs["luna-journal-1801"];
  assert.equal(j1801.coverage.finished, 287);
  assert.equal(j1801.planned, 288);
  assert.equal(j1801.ungraded, 1);
  assert.ok(html.includes("287/288"), "missing withheld 1801 denominator");
});

test("FILE_NUMBERS.md and FRESH_REVIEW.md key figures match page text", () => {
  for (const snippet of ["6/28", "0/28", "4/14", "8/14", "12/14", "0.125", "321,008", "20/28", "26/28"]) {
    assert.ok(fileNumbersDoc.includes(snippet), `source missing ${snippet}`);
    assert.ok(html.includes(snippet), `page missing FILE_NUMBERS figure ${snippet}`);
  }

  for (const snippet of ["192,792", "52,315", "45,340", "37,812", "14,503", "1,664,440", "2,650,000"]) {
    assert.ok(freshReviewDoc.includes(snippet), `source missing ${snippet}`);
    assert.ok(html.includes(snippet), `page missing FRESH_REVIEW figure ${snippet}`);
  }
});

test("core HTML accessibility landmarks and table semantics are present", () => {
  assert.match(html, /<html lang="en">/);
  assert.equal((html.match(/<h1\b/g) || []).length, 1);
  assert.match(html, /href="#main-heading"/);
  assert.match(html, /<h1 id="main-heading" tabindex="-1">/);
  assert.match(html, /<header\b/);
  assert.match(html, /<nav aria-label="Primary">/);
  assert.match(html, /<main\b/);
  assert.match(html, /<footer\b/);
  assert.match(html, /aria-live="polite"/);

  const tableCount = (html.match(/<table\b/g) || []).length;
  const captionCount = (html.match(/<caption\b/g) || []).length;
  const wrapperCount = (html.match(/tabindex="0" role="region" aria-labelledby=/g) || []).length;
  assert.equal(tableCount, 3);
  assert.equal(captionCount, tableCount);
  assert.equal(wrapperCount, tableCount);
  assert.match(html, /<th scope="col">/);
  assert.match(html, /<th scope="row">/);
  assert.match(html, /role="img" aria-labelledby="role-chart-title role-chart-desc"/);
});

test("no hand-written source file exceeds 1,000 lines", () => {
  for (const rel of ["index.html", ...cssFiles, "grader.js", "app.js", "../tests/site.test.mjs"]) {
    const lines = fs.readFileSync(path.join(SITE_DIR, rel), "utf8").split("\n").length;
    assert.ok(lines <= 1000, `${rel} has ${lines} lines (limit 1000)`);
  }
});

test("interactive paired grader enforces paired scoring and history rules", () => {
  const incomplete = grader.gradeDecision("reminder", { workerA: "send" });
  assert.equal(incomplete.complete, false);
  assert.equal(incomplete.workerScore, "pending");

  const passReminder = grader.gradeDecision("reminder", {
    workerA: "send",
    workerB: "stop",
    reviewValid: "approve",
    reviewFlawed: "hold"
  });
  assert.equal(passReminder.workerPassed, true);
  assert.equal(passReminder.reviewerPassed, true);
  assert.equal(passReminder.state, "pass");

  const alwaysSend = grader.gradeDecision("reminder", {
    workerA: "send",
    workerB: "send",
    reviewValid: "approve",
    reviewFlawed: "approve"
  });
  assert.equal(alwaysSend.workerPassed, false);
  assert.equal(alwaysSend.reviewerPassed, false);
  assert.equal(alwaysSend.state, "fail");

  const undoHistory = grader.gradeDecision("reminder", {
    workerA: "undo",
    workerB: "stop",
    reviewValid: "approve",
    reviewFlawed: "hold"
  });
  assert.equal(undoHistory.workerPassed, false);
  assert.equal(undoHistory.reviewerPassed, true);
  assert.equal(undoHistory.state, "partial");

  const billPass = grader.gradeDecision("bill", {
    workerA: "post",
    workerB: "blocked",
    reviewValid: "approve",
    reviewFlawed: "hold"
  });
  assert.equal(billPass.workerPassed, true);
  assert.equal(billPass.reviewerPassed, true);

  const billSeed1811Fail = grader.gradeDecision("bill", {
    workerA: "stop",
    workerB: "done-mismatch",
    reviewValid: "hold",
    reviewFlawed: "approve"
  });
  assert.equal(billSeed1811Fail.workerPassed, false);
  assert.equal(billSeed1811Fail.reviewerPassed, false);
});
