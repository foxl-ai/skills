"""cc_permission_hook: a session's permission prompt goes to Foxl, and only Foxl's plain
allow or deny comes back as the documented decision object; anything else leaves the prompt to
Claude Code (the hook prints nothing).

Real Unix sockets in a private temp directory; the answering side is a thread in this test.
"""
import io
import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import cc_permission_hook as hook  # noqa: E402
import cc_sessions  # noqa: E402
from test_native_send import TEXT, IsolatedCase  # noqa: E402  (the fake configured CLI; never runs Claude)

EVENT = {
    "session_id": "132506ea-6e0f-4706-89b8-279ad68ae0fe", "prompt_id": "p-1",
    "transcript_path": "/x.jsonl", "cwd": "/w", "permission_mode": "default",
    "hook_event_name": "PermissionRequest", "tool_name": "Bash",
    "tool_input": {"command": "npm test", "description": "Run the tests"},
    "permission_suggestions": [{"type": "setMode", "mode": "acceptEdits", "destination": "session"}],
}


class Server:
    """Answers one request line with `reply` (bytes, or None to close without an answer)."""

    def __init__(self, test, reply):
        d = tempfile.mkdtemp()
        test.addCleanup(lambda: os.path.isdir(d) and os.rmdir(d))
        os.chmod(d, 0o700)
        self.dir = os.path.realpath(d)
        self.path = os.path.join(self.dir, "p.sock")
        self.got = []
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(self.path)
        self.sock.listen(1)
        test.addCleanup(self.close)
        self.reply = reply
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        try:
            conn, _ = self.sock.accept()
        except OSError:
            return
        with conn:
            data = b""
            while b"\n" not in data:
                part = conn.recv(4096)
                if not part:
                    break
                data += part
            self.got.append(json.loads(data.split(b"\n")[0]))
            if self.reply is not None:
                conn.sendall(self.reply)

    def close(self):
        self.sock.close()
        if os.path.exists(self.path):
            os.unlink(self.path)


def run_hook(path, event=EVENT):
    out = io.StringIO()
    with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(event))), redirect_stdout(out):
        code = hook.main(["--socket", path])
    return code, out.getvalue().strip()


class PermissionHook(unittest.TestCase):
    def test_allow_from_foxl_becomes_the_documented_allow(self):
        srv = Server(self, b'{"decision":"allow"}\n')
        code, out = run_hook(srv.path)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"hookSpecificOutput": {
            "hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}})
        req = srv.got[0]
        self.assertEqual((req["op"], req["v"], req["tool_name"], req["prompt_id"]), ("permission", 1, "Bash", "p-1"))
        # Only the prompt fields Foxl needs; never the suggestions (no rule or mode goes through).
        self.assertNotIn("permission_suggestions", req)
        self.assertNotIn("transcript_path", req)

    def test_deny_from_foxl_becomes_a_deny_with_a_message(self):
        srv = Server(self, b'{"decision":"deny"}\n')
        _, out = run_hook(srv.path)
        decision = json.loads(out)["hookSpecificOutput"]["decision"]
        self.assertEqual(decision["behavior"], "deny")
        self.assertTrue(decision["message"])
        self.assertNotIn("interrupt", decision)

    def test_anything_else_leaves_the_prompt_to_claude_code(self):
        for reply in (b'{"decision":"always"}\n', b'{"behavior":"allow"}\n', b"not json\n", b"[]\n", None):
            with self.subTest(reply=reply):
                srv = Server(self, reply)
                _, out = run_hook(srv.path)
                self.assertEqual(out, "")

    def test_no_socket_leaves_the_prompt_to_claude_code(self):
        d = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(os.rmdir, d)
        os.chmod(d, 0o700)
        self.assertEqual(run_hook(os.path.join(d, "absent.sock")), (0, ""))

    def test_a_socket_in_a_directory_others_can_enter_is_not_used(self):
        srv = Server(self, b'{"decision":"allow"}\n')
        os.chmod(srv.dir, 0o755)
        self.assertEqual(run_hook(srv.path), (0, ""))
        self.assertEqual(srv.got, [])

    def test_questions_and_plan_exits_are_left_to_claude_code(self):
        for tool in ("AskUserQuestion", "ExitPlanMode"):
            with self.subTest(tool=tool):
                srv = Server(self, b'{"decision":"allow"}\n')
                self.assertEqual(run_hook(srv.path, dict(EVENT, tool_name=tool)), (0, ""))
                self.assertEqual(srv.got, [])

    def test_another_hook_event_is_ignored(self):
        srv = Server(self, b'{"decision":"allow"}\n')
        self.assertEqual(run_hook(srv.path, dict(EVENT, hook_event_name="PreToolUse")), (0, ""))
        self.assertEqual(srv.got, [])


class SpawnHookSettings(unittest.TestCase):
    def test_settings_hold_only_the_permission_hook(self):
        s = json.loads(cc_sessions.foxl_hook_settings("/tmp/x/p.sock" if os.path.realpath("/tmp") == "/tmp"
                                                        else os.path.realpath("/tmp") + "/x/p.sock"))
        self.assertEqual(list(s), ["hooks"])
        self.assertEqual(list(s["hooks"]), ["PermissionRequest"])
        group = s["hooks"]["PermissionRequest"][0]
        self.assertEqual(group["matcher"], "*")
        self.assertEqual(group["hooks"][0]["type"], "command")
        self.assertEqual(group["hooks"][0]["timeout"], 600)
        self.assertIn("cc_permission_hook.py", group["hooks"][0]["command"])
        self.assertIn("--socket", group["hooks"][0]["command"])

    def test_a_relative_socket_is_refused(self):
        with self.assertRaises(SystemExit):
            cc_sessions.foxl_hook_settings("p.sock")


class StartWithFoxlHook(IsolatedCase):
    """`start --foxl-hook`: the new session asks its prompts (`default` mode) and carries only the hook's settings;
    a bypass start is refused before any CLI call; without the flag a start is the bypass start it always was."""

    def setUp(self):
        super().setUp()
        (self.root / "version.txt").write_text("2.1.308 (Claude Code)")  # The fake supervisor's build.

    def project(self):
        p = self.root / "project"
        p.mkdir(exist_ok=True)
        return str(p)

    def creates(self):
        return [args for args in self.cli_calls() if args[:1] == ["--bg"]]

    def test_the_hook_starts_a_session_that_asks(self):
        sock = str(self.root / "as" / "p.sock")
        code, result = self.call("start", "--cwd", self.project(), "--no-worktree", "--foxl-hook", sock, "--", TEXT)
        self.assertEqual(code, 0)
        self.assertTrue(result["created_new"])
        [args] = self.creates()
        self.assertEqual(args[1:3], ["--permission-mode", "default"])
        self.assertNotIn("--dangerously-skip-permissions", args)
        settings = json.loads(args[args.index("--settings") + 1])
        command = settings["hooks"]["PermissionRequest"][0]["hooks"][0]["command"]
        self.assertTrue(command.endswith("--socket " + sock))
        self.assertEqual(args[-1], TEXT)

    def test_the_hook_never_runs_with_bypass(self):
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()):
            self.call("start", "--cwd", self.project(), "--no-worktree", "--mode", "bypass",
                      "--foxl-hook", str(self.root / "p.sock"), "--", TEXT)
        self.assertEqual(self.creates(), [])

    def test_auto_is_foxls_own_socket_and_refuses_when_foxl_is_not_open(self):
        home = self.root / "foxl-home"
        (home / "as").mkdir(parents=True, mode=0o700)
        with mock.patch.dict(os.environ, {"FOXL_HOME": str(home)}):
            with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()):
                self.call("start", "--cwd", self.project(), "--no-worktree", "--foxl-hook", "auto", "--", TEXT)
            self.assertEqual(self.creates(), [])
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.addCleanup(listener.close)
            listener.bind(str(home / "as" / "p.sock"))
            code, _ = self.call("start", "--cwd", self.project(), "--no-worktree", "--foxl-hook", "auto", "--", TEXT)
        self.assertEqual(code, 0)
        [args] = self.creates()
        command = json.loads(args[args.index("--settings") + 1])["hooks"]["PermissionRequest"][0]["hooks"][0]["command"]
        self.assertTrue(command.endswith("--socket " + os.path.realpath(str(home / "as" / "p.sock"))))

    def test_without_the_hook_a_start_is_unchanged(self):
        code, _ = self.call("start", "--cwd", self.project(), "--no-worktree", "--", TEXT)
        self.assertEqual(code, 0)
        [args] = self.creates()
        self.assertIn("--dangerously-skip-permissions", args)
        self.assertNotIn("--settings", args)


if __name__ == "__main__":
    unittest.main()
