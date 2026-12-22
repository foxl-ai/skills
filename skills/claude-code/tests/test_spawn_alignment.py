"""Spawn preflight, config-directory agreement and roster rows. Fake CLI and supervisor only."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
import socket
import unittest
from unittest.mock import patch

from test_native_send import IsolatedCase, SID, TEXT, helper, native
import cc_overview
import cc_participant

NEW_ID = "fedcba98"  # The ID the fake CLI gives a new session.


class Case(IsolatedCase):
    def set_version(self, version):
        (self.root / "version.txt").write_text(version)

    def start(self, *options):
        return self.call("spawn", "--cwd", str(self.root), "--no-worktree", *options, "--", TEXT)

    def spawns(self):
        return [args for args in self.cli_calls() if args[:1] == ["--bg"]]

    def update_switch(self):
        """{first CLI argument: DISABLE_AUTOUPDATER values the CLI child saw}."""
        seen = {}
        for line in (self.root / "autoupdater.jsonl").read_text().splitlines():
            args, value = json.loads(line)
            seen.setdefault(args[0], set()).add(value)
        return seen

    def assert_refused(self, code, result, error):
        self.assertEqual((code, result["error_code"], result["accepted"]), (4, error, False))
        self.assertEqual(self.spawns(), [])
        self.assertEqual(self.reply_count(), 0)


class SpawnAlignment(Case):
    def test_standalone_and_wrapper_labels_match_their_supervisor(self):
        for label, supervisor, cli in (
                ("2.1.354 (Claude Code)", "2.1.354", "2.1.354"),
                ("claude 2.1.353.2055 (ASBX Claude Code, channel head)", "2.1.353", "2.1.353.2055"),
                ("claude 2.1.353.2055 (ASBX Claude Code)", "2.1.353.2055", "2.1.353.2055")):
            with self.subTest(label=label, supervisor=supervisor):
                self.set_version(label)
                self.server.version = supervisor
                code, result = self.start()
                self.assertEqual(code, 0)
                self.assertEqual(result["version_check"], {
                    "cli_version": cli, "daemon_version": supervisor, "alignment": "preflight-match"})
        self.assertEqual(len(self.spawns()), 3)

    def test_after_an_update_a_session_starts_and_says_so(self):
        """An ordinary installation: the CLI updated, its supervisor has not restarted yet."""
        for label, supervisor in (("2.1.354 (Claude Code)", "2.1.353"),
                                  ("2.2.0 (Claude Code)", "2.1.999"),
                                  ("2.1.100 (Claude Code)", "2.1.99"),
                                  ("claude 2.1.354.2060 (ASBX Claude Code)", "2.1.353"),
                                  ("2.1.354-beta.1 (Claude Code)", "2.1.354"),
                                  ("2.1.353 (Claude Code)", "2.1.353.2055")):
            with self.subTest(label=label, supervisor=supervisor):
                before = len(self.spawns())
                self.set_version(label)
                self.server.version = supervisor
                code, result = self.start()
                self.assertEqual((code, result["created_new"]), (0, True))
                self.assertEqual(result["version_check"]["alignment"], "different-build")
                self.assertIn(supervisor, result["version_check"]["warning"])
                self.assertEqual(len(self.spawns()), before + 1)

    def test_an_older_second_installation_is_refused_with_the_fix(self):
        for label, supervisor in (("2.1.293 (Claude Code)", "2.1.354"),
                                  ("claude 2.1.353.2055 (ASBX Claude Code)", "2.1.354")):
            with self.subTest(label=label, supervisor=supervisor):
                self.set_version(label)
                self.server.version = supervisor
                code, result = self.start()
                self.assert_refused(code, result, "EVERSION")
                self.assertIn("claude update", result["note"])
                self.assertNotIn("manual", result)  # That advice is about replies.

    def test_an_unreadable_cli_version_starts_unverified(self):
        self.set_version("not-a-version")
        code, result = self.start()
        self.assertEqual((code, result["version_check"]["alignment"]), (0, "unverified-cli-version"))
        self.assertIsNone(result["version_check"]["cli_version"])

    def test_nothing_to_compare_is_unverified_not_a_match(self):
        self.set_version("2.1.354 (Claude Code)")
        for error, alignment in (("ENODAEMON", "unverified-no-supervisor"), ("EPLATFORM", "unverified-platform")):
            with self.subTest(error=error), patch.object(native.NativeReply, "supervisor_version",
                                                        side_effect=native.BridgeError(error, "x")):
                code, result = self.start()
                self.assertEqual(code, 0)
                self.assertEqual(result["version_check"], {
                    "cli_version": "2.1.354", "daemon_version": None, "alignment": alignment})

    def test_an_absent_endpoint_is_found_by_the_real_probe(self):
        self.server.path.unlink()
        self.assertEqual(self.start()[1]["version_check"]["alignment"], "unverified-no-supervisor")

    def test_an_unsafe_or_foreign_supervisor_is_refused(self):
        self.set_version("2.1.308 (Claude Code)")
        with patch.object(native, "peer_identity", side_effect=native.BridgeError("EPEER", "wrong peer")):
            self.assert_refused(*self.start(), "EPEER")
        self.server.path.chmod(0o777)
        self.assert_refused(*self.start(), "EPATH")
        self.server.path.chmod(0o700)
        self.server.directory.chmod(0o755)
        self.assert_refused(*self.start(), "EPATH")
        self.server.directory.chmod(0o700)

    def assert_started_unverified(self, alignment):
        before = len(self.spawns())
        code, result = self.start()
        self.assertEqual((code, result.get("created_new")), (0, True), result)
        self.assertEqual(result["version_check"], {
            "cli_version": "2.1.308", "daemon_version": None, "alignment": alignment})
        self.assertEqual(len(self.spawns()), before + 1)

    def test_a_supervisor_that_never_answers_does_not_block_a_new_session(self):
        self.set_version("2.1.308 (Claude Code)")
        self.server.close()
        self.server.path.unlink()
        silent = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(silent.close)
        silent.bind(str(self.server.path))
        self.server.path.chmod(0o700)
        silent.listen(5)  # Accepts the connection in its backlog and never replies.
        self.assert_started_unverified("unverified-no-answer")

    def test_a_supervisor_replaced_during_the_ping_does_not_block_a_new_session(self):
        self.set_version("2.1.308 (Claude Code)")
        with patch.object(native.NativeReply, "_rpc", side_effect=native.BridgeError("ECHANGED", "replaced")):
            self.assert_started_unverified("unverified-no-answer")

    def test_an_unknown_protocol_or_answer_does_not_block_a_new_session(self):
        self.set_version("2.1.308 (Claude Code)")
        self.server.proto = 2
        self.assert_started_unverified("unverified-protocol")
        self.server.proto = 1
        self.server.version = "two words"
        self.assert_started_unverified("unverified-protocol")
        self.server.version = "9" * (native.MAX_RESPONSE + 1)
        self.assert_started_unverified("unverified-protocol")
        self.server.version, self.server.proto = "2.1.308", 2
        self.assertEqual(self.call("send", SID, TEXT)[1]["error_code"], "EPROTO")  # The send gate is unchanged.

    def test_a_refusal_this_helper_does_not_know_still_stops_the_start(self):
        with patch.object(native.NativeReply, "supervisor_version", side_effect=native.BridgeError("ENEW", "x")):
            self.assert_refused(*self.start(), "ENEW")

    def test_preflight_needs_neither_the_queue_format_nor_the_control_key(self):
        """A build that cannot take a queued reply (2.1.293) can still start sessions."""
        self.set_version("2.1.293 (Claude Code)")
        self.server.version = "2.1.293"
        self.server.carried_prompts_format = None
        with patch.object(native.NativeReply, "_auth", side_effect=AssertionError("key read")):
            code, result = self.start()
        self.assertEqual((code, result["version_check"]["alignment"]), (0, "preflight-match"))
        self.assertEqual([c["op"] for c in self.server.calls], ["ping"])
        self.assertEqual(self.call("send", SID, TEXT)[1]["error_code"], "EPROTO")  # The send gate is unchanged.

    def test_an_older_existing_worker_neither_blocks_nor_is_touched(self):
        self.set_version("2.1.308 (Claude Code)")
        self.server.jobs[0]["cliVersion"] = "2.1.307"
        self.assertEqual(self.start()[0], 0)
        self.assertEqual([c["op"] for c in self.server.calls], ["ping"])
        self.assertTrue(all(args[0] in ("--help", "--version", "--bg") for args in self.cli_calls()))

    def test_update_switch_reaches_helper_calls_but_not_a_supervisor_it_may_start(self):
        self.set_version("2.1.308 (Claude Code)")
        with patch.dict(os.environ, {"DISABLE_AUTOUPDATER": "0"}):
            self.start()
            self.assertEqual(self.update_switch(), {"--help": {"1"}, "--version": {"1"}, "--bg": {"1"}})
            self.assertEqual(os.environ["DISABLE_AUTOUPDATER"], "0")
            (self.root / "autoupdater.jsonl").unlink()
            self.server.path.unlink()
            self.start()
            self.assertEqual(self.update_switch(), {"--help": {"1"}, "--version": {"1"}, "--bg": {"0"}})


class ModelOptions(Case):
    def test_model_and_effort_pass_through_and_are_never_defaulted(self):
        self.set_version("2.1.308 (Claude Code)")
        model = "global.anthropic.claude-opus-5-6[1m]"
        self.start("--model", model, "--effort", "xhigh")
        self.start()
        chosen, default = self.spawns()
        self.assertEqual(chosen[chosen.index("--model") + 1], model)
        self.assertEqual(chosen[chosen.index("--effort") + 1], "xhigh")
        self.assertNotIn("--model", default)
        self.assertNotIn("--effort", default)


class ConfigDirectory(Case):
    def test_relative_or_tilde_directory_is_refused_before_any_cli_call(self):
        for value in ("~/.claude-work", "claude-work"):
            for main, args in ((helper.main, ["list"]), (helper.main, ["doctor"]),
                               (helper.main, ["spawn", "--cwd", str(self.root), "--", TEXT]),
                               (cc_overview.main, ["overview"]), (cc_participant.main, ["read", SID])):
                err = io.StringIO()
                with self.subTest(value=value, args=args), patch.object(helper, "CONFIG", value), \
                        redirect_stderr(err), self.assertRaises(SystemExit) as stop:
                    main(args)
                self.assertEqual(stop.exception.code, 2)
                self.assertIn("absolute", err.getvalue())
        self.assertEqual(self.cli_calls(), [])

    def test_a_linked_directory_starts_unverified_without_probing_another_endpoint(self):
        link = self.root / "linked-config"
        link.symlink_to(self.config)
        with patch.object(helper, "CONFIG", str(link)):
            code, result = self.start()
        self.assertEqual((code, result["version_check"]["alignment"]), (0, "unverified-config-path"))
        self.assertEqual(self.server.calls, [])

    def test_a_group_writable_directory_starts_unverified_and_still_refuses_a_reply(self):
        """A umask of 002 leaves ~/.claude like this on an ordinary Linux account."""
        self.set_version("2.1.308 (Claude Code)")
        self.config.chmod(0o775)
        code, result = self.start()
        self.assertEqual((code, result["version_check"]["alignment"]), (0, "unverified-config-path"))
        self.assertEqual(self.server.calls, [])
        self.assertEqual(self.call("send", SID, TEXT)[1]["error_code"], "EPATH")
        self.config.chmod(0o700)
        self.assertEqual(self.start()[1]["version_check"]["alignment"], "preflight-match")

    def test_a_directory_that_does_not_exist_yet_starts_unverified(self):
        with patch.object(helper, "CONFIG", str(self.root / "first-run")):
            code, result = self.start()
        self.assertEqual((code, result["version_check"]["alignment"]), (0, "unverified-no-supervisor"))

    def test_start_says_whether_the_session_is_in_this_directory(self):
        self.set_version("2.1.308 (Claude Code)")
        self.assertIs(self.start()[1]["config_dir_confirmed"], False)
        (self.config / "jobs" / NEW_ID).mkdir(parents=True)
        self.assertIs(self.start()[1]["config_dir_confirmed"], True)

    def test_no_supervisor_message_names_the_directory_setting(self):
        self.server.path.unlink()
        code, result = self.call("doctor")
        self.assertEqual((code, result["error_code"]), (4, "ENODAEMON"))
        self.assertIn("CLAUDE_CONFIG_DIR", result["note"])


class RosterRows(Case):
    TERMINAL = {"kind": "interactive", "pid": 4242, "status": "idle", "name": "open terminal", "cwd": "/synthetic",
                "sessionId": "87654321-1234-5678-9abc-123456789abc", "startedAt": 1}

    def roster_fails(self, row):
        self.set_sessions([self.session, row])
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            helper.main(["list", "--json"])

    def test_an_open_terminal_does_not_hide_the_background_sessions(self):
        self.set_sessions([self.TERMINAL, self.session])
        code, rows = self.call("list", "--all", "--json")
        self.assertEqual((code, [r["id"] for r in rows]), (0, [SID]))
        code, result = self.call("overview", "--json", "--no-pr")
        self.assertEqual((result["roster"]["total"], result["roster"]["interactive_not_listed"]), (1, 1))
        self.assertEqual(self.call("send", SID, TEXT)[0], 0)

    def test_an_open_terminal_is_never_a_target(self):
        self.set_sessions([self.TERMINAL, self.session])
        for ref in (self.TERMINAL["sessionId"], self.TERMINAL["name"]):
            for command in (["send", ref, TEXT], ["stop", ref]):
                err = io.StringIO()
                with self.subTest(command=command), redirect_stderr(err), self.assertRaises(SystemExit):
                    helper.main(command)
                self.assertIn("terminal", err.getvalue())
        self.assertEqual(self.reply_count(), 0)
        self.assertFalse([args for args in self.cli_calls() if args[0] == "stop"])

    def test_other_rows_without_a_valid_id_still_fail_closed(self):
        no_id = {k: v for k, v in self.session.items() if k != "id"}
        for row in (no_id, {**no_id, "kind": "future-kind"}, {**self.TERMINAL, "id": "not-an-id"},
                    {k: v for k, v in self.TERMINAL.items() if k != "kind"}, dict(self.session)):
            with self.subTest(row=row):
                self.roster_fails(row)


if __name__ == "__main__":
    unittest.main()
