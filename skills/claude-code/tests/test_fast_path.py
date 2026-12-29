"""Fast-path options: --prompt-file for long briefs, --project for scoped roster reads."""
import errno
import io
import os
from pathlib import Path
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

from test_native_send import IsolatedCase, SID, TEXT, helper

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/cc_sessions.py"


class FastPathTests(IsolatedCase):
    def setUp(self):
        super().setUp()
        (self.root / "version.txt").write_text("2.1.308 (Claude Code)")

    def background_calls(self):
        return [a for a in self.cli_calls() if a[:1] == ["--bg"]]

    def test_prompt_file_is_appended_after_task_text_in_one_spawn(self):
        brief = self.root / "brief.md"
        brief.write_text("# Article\n\nFull body, $(touch NO_SHELL) stays text.\n", encoding="utf-8")
        code, result = self.call("spawn", "--cwd", str(self.root), "--no-worktree",
                                 "--prompt-file", str(brief), "--", "Apply the article.")
        self.assertEqual(code, 0)
        self.assertTrue(result["created_new"])
        calls = self.background_calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][-1], "Apply the article.\n\n# Article\n\nFull body, $(touch NO_SHELL) stays text.")
        self.assertFalse((self.root / "NO_SHELL").exists())

    def test_prompt_file_alone_is_the_task(self):
        brief = self.root / "brief.md"
        brief.write_text(TEXT, encoding="utf-8")
        code, _ = self.call("spawn", "--cwd", str(self.root), "--no-worktree", "--prompt-file", str(brief))
        self.assertEqual(code, 0)
        self.assertEqual(self.background_calls()[0][-1], TEXT.strip())

    def refused(self, *args):
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit):
            self.call(*args)
        return err.getvalue()

    def test_a_prompt_file_that_is_not_text_starts_nothing(self):
        (self.root / "image.png").write_bytes(b"\x89PNG\xff\xfe")
        (self.root / "nul.txt").write_bytes(b"a\0b")
        (self.root / "empty.md").write_text(" \n")
        for name in ("missing.md", "image.png", "nul.txt"):
            with self.subTest(name):
                said = self.refused("spawn", "--cwd", str(self.root), "--no-worktree",
                                    "--prompt-file", str(self.root / name), "--", "task")
                self.assertIn("No session was started", said)
        self.assertIn("Give the task", self.refused("spawn", "--cwd", str(self.root), "--no-worktree",
                                                    "--prompt-file", str(self.root / "empty.md")))
        self.assertEqual(self.cli_calls(), [])

    def test_front_matter_is_text_and_never_an_option_of_the_cli(self):
        brief = self.root / "page.md"
        brief.write_text("\ufeff---\ntitle: x\n---\nBody", encoding="utf-8")
        code, _ = self.call("spawn", "--cwd", str(self.root), "--no-worktree", "--prompt-file", str(brief))
        self.assertEqual(code, 0)
        self.assertEqual(self.background_calls()[0][-1], "\n---\ntitle: x\n---\nBody")

    def test_a_text_too_long_for_one_command_says_so(self):
        real = subprocess.run

        def run(args, **kwargs):
            if "--bg" in args:
                raise OSError(errno.E2BIG, "Argument list too long")
            return real(args, **kwargs)

        with patch.object(helper.subprocess, "run", run):
            said = self.refused("spawn", "--cwd", str(self.root), "--no-worktree", "--", "task")
        self.assertIn("too long for one command", said)

    def test_korean_display_name_uses_safe_worktree_slug(self):
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        name = "재연결 시 첫 메시지 재표시 수정"
        code, result = self.call("spawn", "--cwd", str(self.root), "--name", name, "--", TEXT)
        self.assertEqual(code, 0)
        self.assertTrue(result["created_new"])
        self.assertEqual(result["name"], name)
        args, = self.background_calls()
        self.assertEqual(args[args.index("-n") + 1], name)
        slug = args[args.index("-w") + 1]
        self.assertRegex(slug, r"^task-[0-9]{4}-[0-9]{6}$")
        self.assertEqual(result["branch"], "worktree-" + slug)

    def test_explicit_option_like_worktree_name_is_not_dispatched(self):
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        with self.assertRaises(SystemExit) as exc:
            self.call("spawn", "--cwd", str(self.root), "--worktree=-invalid", "--", TEXT)
        self.assertEqual(exc.exception.code, 2)
        self.assertEqual(self.background_calls(), [])

    def test_project_scopes_every_roster_read(self):
        project = self.root / "project"
        project.mkdir()
        code, result = self.call("doctor", SID, "--json", "--project", str(project))
        self.assertEqual(code, 0)
        self.assertEqual(result["target"]["id"], SID)
        reads = [a for a in self.cli_calls() if a[:2] == ["agents", "--json"]]
        self.assertTrue(reads)
        self.assertTrue(all(a[-2:] == ["--cwd", os.path.realpath(project)] or
                            a[-2:] == ["--cwd", str(project)] for a in reads))

    def test_overview_run_as_a_script_reads_that_project_only(self):
        # `overview` loads the helper as a second module, which must be given the scope too.
        env = dict(os.environ, CLAUDE_BIN=str(self.cli), CLAUDE_CONFIG_DIR=str(self.config), CC_SESSIONS_STATE=str(self.state))
        for scope in ([], ["--project", str(self.root)]):
            with self.subTest(scope):
                (self.root / "calls.jsonl").unlink(missing_ok=True)
                subprocess.run([sys.executable, str(SCRIPT), "overview", "--json", "--no-pr"] + scope,
                               env=env, check=True, capture_output=True, timeout=60)
                reads = [a for a in self.cli_calls() if a[:2] == ["agents", "--json"]]
                self.assertTrue(reads)
                self.assertTrue(all((a[-2:] == ["--cwd", str(self.root)]) == bool(scope) for a in reads))

    def test_a_missing_project_is_said_and_nothing_is_read(self):
        said = self.refused("send", SID, TEXT, "--project", str(self.root / "gone"))
        self.assertIn("No such directory", said)
        self.assertEqual(self.cli_calls(), [])

    def test_without_project_roster_reads_are_unchanged(self):
        code, _ = self.call("doctor", SID, "--json")
        self.assertEqual(code, 0)
        reads = [a for a in self.cli_calls() if a[:2] == ["agents", "--json"]]
        self.assertTrue(reads)
        self.assertTrue(all("--cwd" not in a for a in reads))
        self.assertIsNone(helper.PROJECT)


if __name__ == "__main__":
    unittest.main()
