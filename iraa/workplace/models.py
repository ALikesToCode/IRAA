"""Two ways to seat a model at a desk: a local model through Ollama, or Claude through Claude Code."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from .desk import Desk, schema
from .world import Office

WEIGHTS = {"output": 5.0, "input": 1.0, "cache_write": 1.25, "cache_read": 0.1}
WAITS = (20, 60, 180, 600)
LOCAL = os.environ.get("IRAA_OLLAMA", "http://127.0.0.1:11434")
REPLY = 16_000  # The most tokens one reply of a local model may take, with its thinking.
CLEARED = '{"note":"This old result was cleared to make room. Use the tools to see it again."}'
GONE = "Older messages were removed to make room. The records, the task book and your notes are still there."


class Lost(Exception):
    """The connection or the service failed. The run is unfinished, which is not a failure of the model."""


class Budget:
    """Weighted tokens, shared by everyone in a run."""

    def __init__(self, ceiling: float):
        self.ceiling, self.used = ceiling, dict.fromkeys(WEIGHTS, 0)
        self.cut = 0  # Replies of a local model that ended at a limit and not by themselves.

    def add(self, **tokens: int) -> None:
        for kind, n in tokens.items():
            self.used[kind] += n

    @property
    def weighted(self) -> float:
        return sum(WEIGHTS[k] * n for k, n in self.used.items())

    @property
    def spent(self) -> bool:
        return self.weighted >= self.ceiling


class LocalSession:
    """Keeps the whole conversation and calls the desk in this process."""

    def __init__(
        self,
        model: str,
        system: str,
        budget: Budget,
        folder: Path,
        context: int = 49152,
        think: object = True,
    ):
        self.model, self.budget, self.context, self.think = model, budget, context, think
        self.messages = []
        self.path = folder / f"chat-{uuid.uuid4().hex[:8]}.jsonl"
        self._add({"role": "system", "content": system})
        self.before, self.last = 0, ""
        self.rate = 0.4  # Tokens per character, measured again at every reply.

    def _add(self, message: dict, **about) -> None:
        """The file keeps every message whole, also when the model's own copy is shortened later."""
        self.messages.append(message)
        with self.path.open("a") as file:
            file.write(json.dumps(message | about, ensure_ascii=False) + "\n")

    def _ask(self, tools: list[dict]) -> dict:
        body = {
            "model": self.model,
            "messages": self.messages,
            "tools": tools,
            "stream": False,
            "think": self.think,
        }
        body |= {"keep_alive": "10m", "options": {"num_ctx": self.context, "num_predict": REPLY}}
        request = urllib.request.Request(LOCAL + "/api/chat", json.dumps(body).encode())
        for wait in (*WAITS, None):
            try:
                with urllib.request.urlopen(request, timeout=900) as reply:
                    return json.load(reply)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as problem:
                if wait is None:
                    raise Lost(str(problem)) from problem
                time.sleep(wait)
        raise AssertionError

    def say(self, text: str, office: Office, **seat) -> Office:
        """One turn: the model works until it stops calling tools or the budget is gone."""
        desk = Desk(office, **seat)
        tools = [{"type": "function", "function": {"name": n, **_function(n)}} for n in desk.tools]
        self._add({"role": "user", "content": text})
        while not self.budget.spent:
            self._make_room(tools)
            reply = self._ask(tools)
            read, wrote = reply.get("prompt_eval_count", 0), reply.get("eval_count", 0)
            known = min(self.before, read)
            self.budget.add(input=read - known, cache_read=known, output=wrote)
            self.before = read + wrote
            message, ended = reply["message"], reply.get("done_reason")
            self.budget.cut += ended == "length"
            self._add(message, read=read, wrote=wrote, ended=ended)
            self.rate = (read + wrote) / self._characters(tools)
            calls = message.get("tool_calls") or []
            for c in calls:
                name, args = c["function"]["name"], c["function"].get("arguments")
                out = desk.call(name, args if isinstance(args, dict) else {})
                content = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
                self._add({"role": "tool", "tool_name": name, "content": content})
            if not calls or office.finished or (desk.one_day and office.today != desk.day):
                self.last = "" if calls else str(message.get("content") or "").strip()
                break
        return office

    def _characters(self, tools: list[dict]) -> int:
        return len(json.dumps([self.messages, tools], ensure_ascii=False))

    def _make_room(self, tools: list[dict]) -> None:
        """Before each reply, see that the window can hold a whole one.

        Old thinking goes first, then two thirds of the old tool results, which the model can open again. If that
        is not enough, the older half of the messages goes. Ollama would drop the oldest messages by itself, but
        only until the question fits, and then the reply is cut short.
        """

        def full() -> bool:
            return self._characters(tools) * self.rate + REPLY > self.context

        if not full():
            return
        self.before = 0
        newest = max((n for n, m in enumerate(self.messages) if m["role"] == "assistant"), default=0)
        older = [{k: v for k, v in m.items() if k != "thinking"} for m in self.messages[:newest]]
        # A reply that was cut off in its thinking has nothing left now.
        older = [m for m in older if m.get("content") or m.get("tool_calls")]
        self.messages = older + self.messages[newest:]
        if full():
            old = [
                n for n, m in enumerate(self.messages[:-8]) if m["role"] == "tool" and len(m["content"]) > 200
            ]
            for n in old[: len(old) * 2 // 3 + 1]:
                self.messages[n] = self.messages[n] | {"content": CLEARED}
        while full() and len(self.messages) > 10:
            half = range(len(self.messages) // 2, len(self.messages))
            start = next((n for n in half if self.messages[n]["role"] != "tool"), None)
            if start is None:  # The newest results stay with the calls they answer.
                return
            self.messages = [self.messages[0], {"role": "user", "content": GONE}, *self.messages[start:]]


def _function(name: str) -> dict:
    s = schema(name)
    return {"description": s["description"], "parameters": s["schema"]}


def _clean_env() -> dict[str, str]:
    """The login stays. Settings of the session that started the run do not reach the model.

    With the watchdog Claude Code waits when a usage limit is reached and then goes on. The model sees nothing of it.
    """
    keep = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") or k == "CLAUDE_CONFIG_DIR"}
    ours = {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "ENABLE_TOOL_SEARCH": "false"}
    return keep | ours | {"CLAUDE_CODE_RETRY_WATCHDOG": "1"}


def once(model: str, text: str, folder: Path, effort: str = "medium") -> tuple[str, int]:
    """One question to Claude with no tools and no memory. Returns the reply and its weighted tokens."""
    command = ["claude", "-p", "--model", model, "--effort", effort, "--output-format", "json"]
    command += ["--system-prompt", "You check records with care.", "--tools", "", "--strict-mcp-config"]
    command += ["--setting-sources", ""]
    why = ""
    for wait in (*WAITS, None):
        run = subprocess.run(
            command, check=False, input=text, cwd=folder, env=_clean_env(), text=True, capture_output=True
        )
        final = json.loads(run.stdout) if run.stdout.startswith("{") else {}
        if final and not final.get("is_error"):
            return final["result"], round(_weigh({"": _usage(final["usage"])}))
        why = str(final.get("result") or run.stderr or run.returncode)[-300:]
        if wait is not None:
            time.sleep(wait)
    raise Lost(why)


class ClaudeSession:
    """One Claude Code conversation with no tools but the desk. Each turn starts a new server on the log."""

    def __init__(self, model: str, system: str, budget: Budget, folder: Path, effort: str = "medium"):
        self.model, self.system, self.budget, self.folder, self.effort = model, system, budget, folder, effort
        self.id, self.started, self.last = str(uuid.uuid4()), False, ""

    def _command(self, seat: dict) -> list[str]:
        flags = [str((self.folder / "log.jsonl").resolve()), "--who", seat.get("who", "clerk")]
        flags += ["--one-day"] * bool(seat.get("one_day"))
        server = {"command": sys.executable, "args": ["-m", "iraa.workplace.server", *flags]}
        server["env"] = {"PYTHONPATH": str(Path(__file__).parents[2])}
        config = json.dumps({"mcpServers": {"office": server}})
        base = [
            "claude",
            "-p",
            "--model",
            self.model,
            "--effort",
            self.effort,
            "--system-prompt",
            self.system,
        ]
        base += ["--tools", "", "--strict-mcp-config", "--mcp-config", config, "--setting-sources", ""]
        base += ["--allowedTools", "mcp__office", "--output-format", "stream-json", "--verbose"]
        return base + (["--resume", self.id] if self.started else ["--session-id", self.id])

    def say(self, text: str, office: Office, **seat) -> Office:
        today = office.today
        for wait in (*WAITS, None):
            why = self._turn(text, seat)
            office = Office.load(self.folder / "log.jsonl")
            if why is None or self.budget.spent:
                return office
            # The day was closed before the connection dropped. Then nothing is left to go on with.
            if office.finished or (seat.get("one_day") and office.today != today):
                return office
            if wait is None:
                raise Lost(why)
            time.sleep(wait)
            if self.started:
                text = "The connection dropped. Go on with your work where you stopped."
        raise AssertionError

    def _turn(self, text: str, seat: dict) -> str | None:
        """Run one turn and return what went wrong with the service, if anything."""
        seen: dict[str, dict] = {}
        final = None
        pipe = subprocess.PIPE
        errors = (self.folder / "errors.txt").open("a")
        with (self.folder / "turns.jsonl").open("a") as raw, errors:
            run = subprocess.Popen(
                self._command(seat),
                cwd=self.folder,
                env=_clean_env(),
                text=True,
                stdin=pipe,
                stdout=pipe,
                stderr=errors,
            )
            run.stdin.write(text)
            run.stdin.close()
            for line in run.stdout:
                raw.write(line)
                event = json.loads(line) if line.startswith("{") else {}
                if event.get("type") == "assistant":
                    self.started = True
                    seen[event["message"]["id"]] = _usage(event["message"].get("usage", {}))
                    if self.budget.weighted + _weigh(seen) >= self.budget.ceiling:
                        run.kill()
                        break
                if event.get("type") == "result":
                    final = event
            run.wait()
        for usage in [_usage(final["usage"])] if final and final.get("usage") else seen.values():
            self.budget.add(**usage)
        self.last = str((final or {}).get("result") or "").strip()
        if self.budget.spent or (final and not final.get("is_error")):
            return None
        return str(final.get("result"))[-300:] if final else f"claude stopped with code {run.returncode}"


def _usage(u: dict) -> dict[str, int]:
    names = {"input": "input_tokens", "output": "output_tokens"}
    names |= {"cache_write": "cache_creation_input_tokens", "cache_read": "cache_read_input_tokens"}
    return {k: u.get(v) or 0 for k, v in names.items()}


def _weigh(seen: dict[str, dict]) -> float:
    return sum(WEIGHTS[k] * n for usage in seen.values() for k, n in usage.items())
