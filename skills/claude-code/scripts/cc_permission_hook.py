#!/usr/bin/env python3
"""Claude Code PermissionRequest hook: ask the person in Foxl chat, answer with their decision.

    python3 cc_permission_hook.py --socket /abs/path/permission.sock

Claude Code runs this when a session is about to show a permission prompt, with the prompt on
stdin (session_id, prompt_id, tool_name, tool_input, permission_suggestions). The hook passes it
to Foxl over a Unix socket in a private (0700, same user) directory, waits for the person's
answer in their chat, and prints the documented decision object:

    {"hookSpecificOutput": {"hookEventName": "PermissionRequest",
                            "decision": {"behavior": "allow"}}}

Contract: https://code.claude.com/docs/en/hooks#permissionrequest-decision-control (read
2026-12-03; measured on Claude Code 2.1.335: a `--settings` hook answers a `--bg` session's
prompt, and the session shows `blocked/waiting` while it waits).

It never decides by itself. When Foxl is not there, refuses, times out, or answers anything
but a plain allow or deny, it prints nothing, so Claude Code shows its own prompt as it would
without the hook. AskUserQuestion and ExitPlanMode are left to Claude Code: an allow for them
needs the answer inside `updatedInput`, which this hook never writes. It sends nothing but
the prompt fields Foxl needs, and never sets a rule or a permission mode.

Standard library, Python 3.8+. POSIX only (a Unix socket); elsewhere it prints nothing.
"""
import argparse
import json
import os
import socket
import stat
import sys

ANSWER_WAIT = 590  # Under the hook's own 600 s timeout in the settings Foxl passes.
MAX_INPUT = 512 * 1024
MAX_ANSWER = 64 * 1024
LEFT_TO_CLAUDE = frozenset(("AskUserQuestion", "ExitPlanMode"))
FIELDS = ("session_id", "prompt_id", "tool_name", "tool_input", "permission_mode", "cwd")


def socket_ok(path):
    """An absolute socket path in a directory only this user can enter, and a socket this user owns."""
    if not os.path.isabs(path) or os.path.realpath(path) != path:
        return False
    try:
        parent = os.lstat(os.path.dirname(path))
        sock = os.lstat(path)
    except OSError:
        return False
    return (stat.S_ISDIR(parent.st_mode) and parent.st_uid == os.getuid()
            and stat.S_IMODE(parent.st_mode) == 0o700
            and stat.S_ISSOCK(sock.st_mode) and sock.st_uid == os.getuid())


def ask_foxl(path, request, wait=ANSWER_WAIT):
    """One request line, one answer line. Returns the answer dict, or None on anything else."""
    data = bytearray()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(5)
            s.connect(path)
            s.sendall(json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
            s.settimeout(wait)
            while b"\n" not in data:
                part = s.recv(4096)
                if not part:
                    return None
                data.extend(part)
                if len(data) > MAX_ANSWER:
                    return None
        answer = json.loads(bytes(data).split(b"\n", 1)[0].decode("utf-8"))
    except (OSError, ValueError, UnicodeError):
        return None
    return answer if isinstance(answer, dict) else None


def decision_for(answer):
    """The hook output for Foxl's answer, or None to leave the prompt to Claude Code."""
    if not isinstance(answer, dict):
        return None
    if answer.get("decision") == "allow":
        return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}}
    if answer.get("decision") == "deny":
        return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {
            "behavior": "deny", "message": "The person denied this in Foxl."}}}
    return None


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--socket", required=True)
    a = p.parse_args(sys.argv[1:] if argv is None else argv)
    if os.name != "posix" or not hasattr(socket, "AF_UNIX"):
        return 0
    raw = sys.stdin.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        return 0
    try:
        event = json.loads(raw)
    except ValueError:
        return 0
    if (not isinstance(event, dict) or event.get("hook_event_name") != "PermissionRequest"
            or not isinstance(event.get("tool_name"), str) or event["tool_name"] in LEFT_TO_CLAUDE
            or not isinstance(event.get("session_id"), str) or not isinstance(event.get("prompt_id"), str)):
        return 0
    if not socket_ok(a.socket):
        return 0
    request = {"op": "permission", "v": 1}
    request.update({k: event.get(k) for k in FIELDS})
    out = decision_for(ask_foxl(a.socket, request))
    if out is not None:
        print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
