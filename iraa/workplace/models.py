"""Ways to seat a model at a desk: Ollama, Claude Code, or Antigravity CLI."""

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

from .desk import Desk, allowed, schema
from .world import Office

WEIGHTS = {"output": 5.0, "input": 1.0, "cache_write": 1.25, "cache_read": 0.1}
WAITS = (20, 60, 180, 600)
LOCAL = os.environ.get("IRAA_OLLAMA", "http://127.0.0.1:11434")
AGY = os.environ.get("IRAA_AGY", "agy")
DEFAULT_TURN_CAP = 200  # Model invocations allowed when a harness reports no token use.
DEFAULT_TIME_CAP = 3600  # Wall-clock seconds allowed when a harness reports no token use.
HARD_ERRORS = (
    "quota",
    "usage limit",
    "limit reached",
    "limit exceeded",
    "allowance",
    "exhausted",
    "authentication required",
    "unauthenticated",
    "invalid model",
    "not recognized as a known model",
)
AGY_ENV_KEEP = (
    "PATH",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "TMPDIR",
)
REPLY = 16_000  # The most tokens one reply of a local model may take, with its thinking.
CLEARED = '{"note":"This old result was cleared to make room. Use the tools to see it again."}'
GONE = "Older messages were removed to make room. The records, the task book and your notes are still there."


class Lost(Exception):
    """The connection or the service failed. The run is unfinished, which is not a failure of the model."""


class Invalid(Exception):
    """The model used a tool outside the office, so the run cannot be counted."""


class Budget:
    """Weighted tokens, shared by everyone in a run."""

    def __init__(
        self,
        ceiling: float,
        *,
        max_turns: int | None = None,
        max_seconds: float | None = None,
    ):
        self.ceiling, self.used = ceiling, dict.fromkeys(WEIGHTS, 0)
        self.cut = 0  # Replies of a local model that ended at a limit and not by themselves.
        self.known = True
        self.retries = 0  # Turns that Antigravity CLI had to start again after a failure of the service.
        self.turns = 0  # Model invocations, used to bound a run when token use is unknown.
        self.max_turns, self.max_seconds = max_turns, max_seconds
        self.started = time.monotonic()

    def add(self, **tokens: int) -> None:
        for kind, n in tokens.items():
            self.used[kind] += n

    def mark_unknown(self) -> None:
        self.known = False

    @property
    def turn_cap(self) -> int | None:
        if self.max_turns is not None:
            return self.max_turns
        return None if self.known else DEFAULT_TURN_CAP

    @property
    def time_cap(self) -> float | None:
        if self.max_seconds is not None:
            return self.max_seconds
        return None if self.known else DEFAULT_TIME_CAP

    def remaining_seconds(self) -> float | None:
        cap = self.time_cap
        return None if cap is None else max(0.0, cap - (time.monotonic() - self.started))

    @property
    def weighted(self) -> float:
        return sum(WEIGHTS[k] * n for k, n in self.used.items())

    @property
    def spent(self) -> bool:
        if self.weighted >= self.ceiling:  # Also when some use is unknown, since then it was even more.
            return True
        if self.turn_cap is not None and self.turns >= self.turn_cap:
            return True
        return self.time_cap is not None and time.monotonic() - self.started >= self.time_cap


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
    """The login stays. Settings of the session that started the run do not reach the model."""
    keep = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") or k == "CLAUDE_CONFIG_DIR"}
    return keep | {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "ENABLE_TOOL_SEARCH": "false"}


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
        for wait in (*WAITS, None):
            why = self._turn(text, seat)
            office = Office.load(self.folder / "log.jsonl")
            if why is None or self.budget.spent:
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


def _weigh(seen: dict[object, dict]) -> float:
    return sum(WEIGHTS[k] * n for usage in seen.values() for k, n in usage.items())


def _agy_env() -> dict[str, str]:
    """Use a home with nothing in it but the login. Rules and skills of the real home must not reach the model."""
    home = os.environ.get("IRAA_AGY_HOME")
    if not home:
        raise RuntimeError("Set IRAA_AGY_HOME to a home folder that holds only the Antigravity login.")
    home = str(Path(home).expanduser().resolve())
    env = {k: os.environ[k] for k in AGY_ENV_KEEP if k in os.environ}
    return env | {
        "HOME": home,
        "USERPROFILE": home,
        "AGY_ACP_FORCE_FILE_STORAGE": "1",
        "SSH_CONNECTION": "127.0.0.1 0 127.0.0.1 0",
        "AGY_CLI_DISABLE_AUTO_UPDATE": "true",
    }


def _agy_settings() -> str:
    return json.dumps(
        {
            "toolPermission": "request-review",
            "permissions": {
                "allow": ["mcp(office/*)"],
                "deny": ["command(*)", "read_file(*)", "write_file(*)", "read_url(*)", "execute_url(*)"],
            },
            "disableSlashCommands": True,
        },
        separators=(",", ":"),
    )


def _agy_usage(u: object) -> dict[str, int] | None:
    if not isinstance(u, dict):
        return None
    keys = ("input_tokens", "output_tokens", "cache_read_tokens")
    if not any(isinstance(u.get(k), int) and u[k] > 0 for k in keys):
        return None
    return {
        "input": int(u.get("input_tokens") or 0),
        "output": int(u.get("output_tokens") or 0),
        "cache_write": 0,
        "cache_read": int(u.get("cache_read_tokens") or 0),
    }


def _hard_failure(why: str) -> bool:
    low = why.lower()
    return any(word in low for word in HARD_ERRORS)


def _forbidden_tool(step: dict, permitted: set[str]) -> str | None:
    """Return the tool name if a stream step invoked anything outside the office desk."""
    if step.get("subagent_info"):
        return str(step.get("tool_name") or "subagent")
    info = step.get("tool_info") if isinstance(step.get("tool_info"), dict) else {}
    if step.get("step_type") != "tool" and not step.get("tool_name") and not info:
        return None
    name = str(step.get("tool_name") or info.get("name") or "")
    if not name:
        return "a tool without a name"
    if name in {f"mcp_office_{t}" for t in permitted}:
        return None
    if name == "call_mcp_tool":
        params = info.get("parameters") if isinstance(info.get("parameters"), dict) else {}
        if params.get("ServerName") == "office" and params.get("ToolName") in permitted:
            return None
        return f"call_mcp_tool({params.get('ServerName', '?')}:{params.get('ToolName', '?')})"
    return name


class AntigravitySession:
    """One Antigravity CLI conversation with no tools but the desk. Each turn starts a new server."""

    def __init__(
        self,
        model: str,
        system: str,
        budget: Budget,
        folder: Path,
        effort: str | None = None,
    ):
        _agy_env()  # Stops here when no clean home is set.
        self.model, self.system, self.budget = model, system, budget
        self.folder, self.effort = folder, effort
        self.conversation_id, self.last = "", ""
        self._workspace = folder / f"agy-{uuid.uuid4().hex[:8]}"
        self._cumulative = dict.fromkeys(WEIGHTS, 0)
        self._begun = ""  # The conversation agy named at its start, which it may not have kept.

    def _prepare(self, seat: dict) -> Path:
        who = seat.get("who", "clerk")
        agents = self._workspace / ".agents" / "agents"
        agents.mkdir(parents=True, exist_ok=True)
        if not (self._workspace / ".git").exists():  # So agy does not look for rules in the folders above.
            subprocess.run(["git", "init", "-q", str(self._workspace)], check=True)
        agent = (
            "---\n"
            "name: office\n"
            "description: School office worker using only the office MCP tools.\n"
            "tools: []\n"
            "excludeDefaultComponents: true\n"
            "mainAgent: true\n"
            "subagent: false\n"
            "---\n"
            f"{self.system}\n"
        )
        (agents / "office.md").write_text(agent)
        flags = [str((self.folder / "log.jsonl").resolve()), "--who", who]
        flags += ["--one-day"] * bool(seat.get("one_day"))
        server = {
            "command": sys.executable,
            "args": ["-m", "iraa.workplace.server", *flags],
            "env": {"PYTHONPATH": str(Path(__file__).parents[2])},
            "tools": {name: {"eager": True, "background": "off"} for name in allowed(who)},
        }
        (self._workspace / ".agents" / "mcp_config.json").write_text(
            json.dumps({"mcpServers": {"office": server}}, indent=2) + "\n"
        )
        return self._workspace

    def _command(self, text: str) -> list[str]:
        base = [
            AGY,
            "--model",
            self.model,
            "--agent",
            "office",
            "--output-format",
            "stream-json",
            "--disable-slash-commands",
            "--settings",
            _agy_settings(),
            "--log-file",
            str((self.folder / "agy.log").resolve()),
        ]
        if self.effort:
            base += ["--effort", self.effort]
        if self.conversation_id:
            base += ["--conversation", self.conversation_id]
        timeout = self.budget.remaining_seconds()
        if timeout is not None:
            base += ["--print-timeout", f"{max(1, int(timeout))}s"]
        return base + [f"-p={text}"]

    def _hit_limit(self, seen: dict[int, dict[str, int]], turn_steps: int, began: float) -> bool:
        if self.budget.weighted + _weigh(seen) >= self.budget.ceiling:
            return True
        if self.budget.turn_cap is not None and self.budget.turns + turn_steps >= self.budget.turn_cap:
            return True
        now, time_cap = time.monotonic(), self.budget.time_cap
        if time_cap is not None and now - self.budget.started >= time_cap:
            return True
        # Nothing in this turn has told its use so far, so the ceiling cannot stop it.
        blind = turn_steps and not seen
        return bool(blind and (turn_steps >= DEFAULT_TURN_CAP or now - began >= DEFAULT_TIME_CAP))

    def _record_usage(
        self, seen: dict[int, dict[str, int]], final: dict | None, ok: bool, steps: int
    ) -> None:
        """Add what this turn used. The steps tell their own use and the result that of the conversation.

        The two agree unless a step told nothing or a dropped turn is missing from the result. So the
        larger one is right.
        """
        stepwise = {k: sum(u[k] for u in seen.values()) for k in WEIGHTS}
        if total := _agy_usage((final or {}).get("usage")):
            grown = {k: max(stepwise[k], total[k] - self._cumulative[k]) for k in WEIGHTS}
            self._cumulative = total
            self.budget.add(**grown)
            if ok and not sum(grown.values()):
                self.budget.mark_unknown()
            return
        self.budget.add(**stepwise)
        self._cumulative = {k: self._cumulative[k] + stepwise[k] for k in WEIGHTS}
        if steps > len(seen) or (ok and not seen):
            self.budget.mark_unknown()

    def say(self, text: str, office: Office, **seat) -> Office:
        today = office.today
        for wait in (*WAITS, None):
            before = len(office.events)
            why = self._turn(text, seat)
            office = Office.load(self.folder / "log.jsonl")
            if why is None:
                return office
            if len(office.events) > before:  # It has worked, so it must go on and not start again.
                self.conversation_id = self.conversation_id or self._begun
            if office.finished:
                return office  # All the work was done before the service failed.
            if _hard_failure(why) or self.budget.spent:
                raise Lost(why)
            if seat.get("one_day") and office.today != today:
                return office  # The day was closed before the service failed. The next one can begin.
            if wait is None:
                raise Lost(why)
            self.budget.retries += 1
            time.sleep(wait)
            self.budget.started += wait
            if self.conversation_id:
                text = "The connection dropped. Go on with your work where you stopped."
        raise AssertionError

    def _turn(self, text: str, seat: dict) -> str | None:
        """Run one turn and return what went wrong with the service, if anything."""
        workspace = self._prepare(seat)
        permitted = set(allowed(seat.get("who", "clerk")))
        seen: dict[int, dict[str, int]] = {}
        steps: set[int] = set()
        final: dict | None = None
        forbidden: str | None = None
        cid = self.conversation_id
        began, stopped, garbled = time.monotonic(), False, False
        self._begun = ""
        with (
            (self.folder / "turns.jsonl").open("a") as raw,
            (self.folder / "errors.txt").open("a+") as errors,
        ):
            errors.seek(0, os.SEEK_END)
            err_at = errors.tell()
            with subprocess.Popen(
                self._command(text),
                cwd=workspace,
                env=_agy_env(),
                text=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=errors,
            ) as run:
                for line in run.stdout:
                    raw.write(line)
                    try:
                        event = json.loads(line) if line.startswith("{") else {}
                    except json.JSONDecodeError:
                        garbled = True
                        continue
                    kind = event.get("event")
                    if kind == "init":
                        cid = self._begun = str(event.get("conversation_id") or cid)
                    elif kind == "step_update":
                        step = event.get("step_update") or {}
                        cid = str(step.get("conversation_id") or cid)
                        if bad := _forbidden_tool(step, permitted):
                            forbidden = bad
                            run.kill()
                            break
                        if step.get("step_type") in ("agent_response", "tool") and cid:
                            self.conversation_id = cid
                        idx = step.get("step_index")
                        if step.get("state") == "DONE":
                            if usage := _agy_usage(step.get("usage")):
                                seen[idx if isinstance(idx, int) else len(seen)] = usage
                            if step.get("step_type") == "agent_response":
                                steps.add(idx if isinstance(idx, int) else len(steps))
                            if self._hit_limit(seen, len(steps), began):
                                stopped = True
                                run.kill()
                                break
                    elif kind == "result":
                        final = event.get("result") or {}
                        cid = str(final.get("conversation_id") or cid)
                        if final.get("status") == "SUCCESS" and cid:
                            self.conversation_id = cid
                returncode = run.wait()
            errors.flush()
            errors.seek(err_at)
            err_text = errors.read().strip()
        self.last = str((final or {}).get("response") or "").strip()
        ok = bool(final and final.get("status") == "SUCCESS" and not final.get("error") and returncode == 0)
        ok = ok and bool(steps or self.last)  # A success with nothing in it is no answer of the model.
        self.last = self.last if ok else ""
        self._record_usage(seen, final, ok, len(steps))
        self.budget.turns += len(steps) or (1 if ok else 0)
        if forbidden is not None:
            raise Invalid(f"used built-in tool: {forbidden}")
        if garbled:  # The lost line may have named a tool, so nobody can say that the run was clean.
            raise Lost("agy printed a line that is not whole")
        if stopped or ok:
            return None
        why = (final or {}).get("error") or err_text or (final or {}).get("status")
        return str(why or f"agy stopped with code {returncode}")[-300:]


def session_kind(model: str):
    """Choose the session backend from the model name."""
    if model.startswith("claude"):
        return ClaudeSession
    if model.startswith("gemini-"):
        return AntigravitySession
    return LocalSession
