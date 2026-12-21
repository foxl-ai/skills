#!/usr/bin/env python3
"""Read a Claude Code session as a chat participant: what it said and did after a cursor.

    python3 cc_participant.py read ID|NAME [--after N] [--json]

`read` prints the session's own words (assistant text) and the tool calls it made after
transcript line N, the line to pass next time, and whether its latest turn has ended. It is
read-only and reads ONLY assistant text and tool-call names with a one-line summary: never the
request blobs Claude Code also writes to the transcript (they carry the system prompt and
the person's instruction files), never `state.json` (it carries the session's provider
environment), never tool results.

Standard library, Python 3.8+. Same CLAUDE_BIN / CLAUDE_CONFIG_DIR as cc_sessions.py.
"""
import argparse
import json
import os
import sys

import cc_sessions

MAX_TEXT = 16 * 1024
MAX_ITEMS = 200


def _tool_line(block):
    inp = block.get("input") if isinstance(block.get("input"), dict) else {}
    what = (inp.get("description") or inp.get("command") or inp.get("file_path")
            or inp.get("pattern") or inp.get("url") or "")
    return {"kind": "tool", "name": str(block.get("name") or "tool")[:80],
            "what": cc_sessions.one_line(str(what), 120)}


def read_after(path, after=0):
    """Items after transcript line `after` (0-based count of lines already read).

    Returns (items, next_line, turn_done). `turn_done` is true when the last entry read is the
    end-of-turn mark Claude Code writes (`system` / `turn_duration`) after the last assistant
    entry, so a caller knows the reply is complete. A partial last line (the CLI still writing
    it) is not consumed.
    """
    items, turn_done = [], False
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return items, after, False
    lines = raw.split(b"\n")
    complete = lines[:-1]  # The part after the last newline is unfinished (or empty).
    for entry_bytes in complete[after:]:
        try:
            entry = json.loads(entry_bytes.decode("utf-8"))
        except (UnicodeError, ValueError):
            continue
        if not isinstance(entry, dict):
            continue
        kind = entry.get("type")
        if kind == "system" and entry.get("subtype") == "turn_duration":
            turn_done = True
            continue
        if kind == "user":
            msg = entry.get("message")
            # A new prompt into the session starts a new turn; tool results do not.
            if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                turn_done = False
            continue
        if kind != "assistant":
            continue
        msg = entry.get("message")
        if not isinstance(msg, dict) or not isinstance(msg.get("content"), list):
            continue
        for block in msg["content"]:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and str(block.get("text") or "").strip():
                items.append({"kind": "text", "text": str(block["text"]).strip()[:MAX_TEXT],
                              "at": entry.get("timestamp") or ""})
                turn_done = False
            elif block.get("type") == "tool_use":
                items.append(dict(_tool_line(block), at=entry.get("timestamp") or ""))
                turn_done = False
    return items[-MAX_ITEMS:], len(complete), turn_done


def cmd_read(a):
    s = cc_sessions.find(a.ref)
    state, _ = cc_sessions.state_of(s)
    path = cc_sessions.transcript(s)
    items, nxt, turn_done = read_after(path, max(0, a.after)) if path else ([], a.after, False)
    out = {"id": s["id"], "sessionId": s.get("sessionId"), "name": s.get("name") or "",
           "kind": s.get("kind") or "", "state": state, "status": s.get("status"),
           "items": items, "next": nxt, "turn_done": turn_done, "transcript": bool(path)}
    if a.json:
        print(json.dumps(out, ensure_ascii=False))
        return 0
    for it in items:
        print(it["text"] if it["kind"] == "text" else f"[{it['name']}] {it['what']}")
    print(f"(next={nxt} turn_done={turn_done} state={state})")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    rd = sub.add_parser("read", help="what the session said and did after a transcript line")
    rd.add_argument("ref")
    rd.add_argument("--after", type=int, default=0)
    rd.add_argument("--json", action="store_true")
    a = p.parse_args(sys.argv[1:] if argv is None else argv)
    cc_sessions.require_absolute_config()
    return {"read": cmd_read}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
