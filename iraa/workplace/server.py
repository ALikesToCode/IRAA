"""Serve one desk to a model as an MCP server over standard input and output."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .desk import Desk, schema
from .world import Office


def answer(desk: Desk, method: str, params: dict) -> dict | None:
    """Reply to one JSON-RPC request. An unknown method gives None."""
    if method == "initialize":
        version = params.get("protocolVersion", "2025-06-18")
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "office", "version": "1"},
        }
    if method == "tools/list":
        rows = [(name, schema(name)) for name in desk.tools]
        return {
            "tools": [
                {"name": n, "description": s["description"], "inputSchema": s["schema"]} for n, s in rows
            ]
        }
    if method == "tools/call":
        out = desk.call(str(params.get("name")), params.get("arguments") or {})
        text = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
        return {"content": [{"type": "text", "text": text}], "isError": "refused" in out}
    return {} if method == "ping" else None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--who", default="clerk")
    parser.add_argument("--one-day", action="store_true")
    parser.add_argument("--first-turn", action="store_true", help="the coordinator cannot close the day yet")
    args = parser.parse_args(argv)
    desk = Desk(Office.load(args.log), args.who, args.one_day, not args.first_turn)
    for line in sys.stdin:
        if not line.strip():
            continue
        request = json.loads(line)
        if "id" not in request:
            continue
        result = answer(desk, request.get("method", ""), request.get("params") or {})
        reply = {"jsonrpc": "2.0", "id": request["id"]}
        reply |= (
            {"error": {"code": -32601, "message": "unknown method"}} if result is None else {"result": result}
        )
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
