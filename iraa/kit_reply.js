"use strict";

// JSON.parse keeps only the last value of a repeated key. Check every object,
// including escaped keys and nested objects in invalid individual answers.
function parseReply(raw, tasks) {
  if (raw.length > 65536) throw new Error("This reply exceeds 65,536 characters.");
  let answers;
  try {
    answers = JSON.parse(raw);
  } catch {
    throw new Error("Expected a JSON object. Check the original reply for prose or code fences.");
  }
  if (!answers || Array.isArray(answers) || typeof answers !== "object") {
    throw new Error("The reply must be a single JSON object.");
  }
  const stack = [];
  for (const match of raw.matchAll(/"(?:\\.|[^"\\])*"|[{}\[\]]|-?\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?/gu)) {
    const token = match[0];
    if (token === "{" || token === "[") stack.push(new Set());
    else if (token === "}" || token === "]") stack.pop();
    else if (token.startsWith('"')) {
      const word = JSON.parse(token);
      if (/[\uD800-\uDFFF]/u.test(word)) throw new Error("Invalid Unicode in the reply.");
      if (!/^\s*:/.test(raw.slice(match.index + token.length))) continue;
      const keys = stack[stack.length - 1];
      if (keys.has(word)) throw new Error("The reply repeats a JSON key.");
      keys.add(word);
    } else if (!Number.isFinite(Number(token))) throw new Error("The reply contains an invalid number.");
  }
  if (Object.keys(answers).some(id => !Object.hasOwn(tasks, id))) {
    throw new Error("Unexpected case ID. Check that the reply belongs to this chat.");
  }
  return answers;
}
