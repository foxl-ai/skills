"""Spawn preflight, config-directory agreement and roster rows. Fake CLI and supervisor only."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
import socket
import struct
import sys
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
        self.assertNotIn("manual", result)  # That advice is about replies.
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

    def test_an_older_second_installation_starts_and_names_the_fix(self):
        for label, supervisor in (("2.1.293 (Claude Code)", "2.1.353"),
                                  ("claude 2.1.353.2055 (ASBX Claude Code)", "2.1.354")):
            with self.subTest(label=label, supervisor=supervisor):
                self.set_version(label)
                self.server.version = supervisor
                code, result = self.start()
                self.assertEqual((code, result["version_check"]["alignment"]), (0, "different-build"))
                self.assertIn("claude update", result["version_check"]["warning"])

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


def owned_by_another_user(path):
    """os.lstat that reports `path` as another user's. Only root could make a real one."""
    real = os.lstat

    def lstat(target, *args, **kwargs):
        st = real(target, *args, **kwargs)
        if str(target) != str(path):
            return st
        return os.stat_result([*st[:4], os.getuid() + 1, *st[5:10]])
    return patch.object(native.os, "lstat", lstat)


class OwnInstallation(Case):
    """THE RULE: whatever state the person's OWN Claude Code is in, a new session starts.

    A state that stops ordinary work belongs in this table, not in a new refusal.
    """
    def states(self):
        socket_dir, user_dir = self.server.directory, self.server.directory.parent
        daemon = self.config / "daemon"
        chmod = lambda path, mode: (lambda: path.chmod(mode))
        yield "as installed", lambda: None, "preflight-match"
        yield "older CLI", lambda: self.set_version("2.1.293 (Claude Code)"), "different-build"
        yield "newer CLI", lambda: self.set_version("2.1.400 (Claude Code)"), "different-build"
        yield "unreadable CLI version", lambda: self.set_version("unknown"), "unverified-cli-version"
        for mode in (0o775, 0o777):
            yield "socket %o, a umask of 002 or 000" % mode, chmod(self.server.path, mode), "unverified-permissions"
        for mode in (0o755, 0o775):
            yield "socket directory %o" % mode, chmod(socket_dir, mode), "unverified-permissions"
            yield "user socket directory %o" % mode, chmod(user_dir, mode), "unverified-permissions"
            yield "daemon directory %o" % mode, chmod(daemon, mode), "unverified-permissions"
        yield "config directory 755", chmod(self.config, 0o755), "preflight-match"
        yield "config directory 775", chmod(self.config, 0o775), "unverified-config-path"
        yield "control key 644", chmod(self.key, 0o644), "preflight-match"
        yield "no control key", self.key.unlink, "preflight-match"
        yield "no daemon directory", lambda: daemon.rename(self.config / "moved"), "unverified-no-supervisor"
        yield "a file where the socket was", self.replace_socket_by_a_file, "unverified-permissions"
        yield "no socket", self.server.path.unlink, "unverified-no-supervisor"

    def replace_socket_by_a_file(self):
        self.server.path.unlink()
        self.server.path.write_text("")

    def test_every_state_of_the_persons_own_installation_starts_a_session(self):
        names = [name for name, _, _ in self.states()]
        for name in names:
            self.tearDown()  # Each state gets its own fixture, supervisor and socket.
            self.setUp()
            _, change, alignment = next(state for state in self.states() if state[0] == name)
            self.set_version("2.1.308 (Claude Code)")
            with self.subTest(state=name):
                change()
                code, result = self.start()
                self.assertEqual((code, result.get("created_new")), (0, True), result)
                self.assertEqual(result["version_check"]["alignment"], alignment)
                self.assertEqual(len(self.spawns()), 1)
            for path, mode in ((self.config, 0o700), (self.server.directory.parent, 0o700), (self.server.directory, 0o700)):
                path.chmod(mode)

    def test_every_error_the_check_can_meet_starts_a_session_unless_another_user_is_shown(self):
        codes = ("EPATH", "EPEER", "EPLATFORM", "ENODAEMON", "ETRANSPORT", "ECHANGED", "ERESPONSE", "EPROTO", "EFUTURE")
        for code_name in codes:
            with self.subTest(code=code_name), patch.object(
                    native.NativeReply, "supervisor_version", side_effect=native.BridgeError(code_name, "x")):
                code, result = self.start()
                self.assertEqual((code, result.get("created_new")), (0, True), result)
                self.assertTrue(result["version_check"]["alignment"].startswith("unverified"))
        self.assertEqual(len(self.spawns()), len(codes))

    def test_another_users_endpoint_is_the_only_refusal(self):
        self.set_version("2.1.308 (Claude Code)")
        for path in (self.server.path, self.server.directory, self.server.directory.parent):
            with self.subTest(owner_of=path.name), owned_by_another_user(path):
                self.assert_refused(*self.start(), "EFOREIGN")
        with patch.object(native, "peer_identity", side_effect=native.BridgeError("EPEER", "x", foreign=True)):
            self.assert_refused(*self.start(), "EFOREIGN")

    def test_a_peer_of_another_user_is_told_from_one_that_cannot_be_read(self):
        class Peer:
            def __init__(self, uid, version=0):
                self.uid, self.version = uid, version

            def getsockopt(self, level, option, size):
                if sys.platform == "darwin":
                    return struct.pack("=i", 4242) if size == 4 else struct.pack("=II", self.version, self.uid) + bytes(68)
                return struct.pack("=3i", 4242, self.uid, 0)
        self.assertEqual(native.peer_identity(Peer(os.getuid())), (os.getuid(), 4242))
        with self.assertRaises(native.BridgeError) as other:
            native.peer_identity(Peer(os.getuid() + 1))
        self.assertEqual((other.exception.code, other.exception.foreign), ("EPEER", True))
        if sys.platform == "darwin":
            with self.assertRaises(native.BridgeError) as unknown:
                native.peer_identity(Peer(os.getuid(), version=9))
            self.assertEqual((unknown.exception.code, unknown.exception.foreign), ("EPEER", False))

    def test_a_reply_is_still_refused_on_the_same_loose_permissions(self):
        for path, mode, usual in ((self.server.path, 0o775, 0o700), (self.server.directory, 0o755, 0o700),
                                  (self.config / "daemon", 0o755, 0o700), (self.config, 0o775, 0o700)):
            with self.subTest(path=path.name):
                path.chmod(mode)
                code, result = self.call("send", SID, TEXT)
                self.assertEqual((code, result["error_code"]), (4, "EPATH"))
                path.chmod(usual)
        self.assertEqual(self.reply_count(), 0)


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
    def test_a_relative_or_tilde_directory_starts_and_says_what_it_can_mean(self):
        for value in ("~/.claude-work", "claude-work"):
            err = io.StringIO()
            with self.subTest(value=value), patch.object(helper, "CONFIG", value), redirect_stderr(err):
                code, result = self.start()
                self.assertEqual((code, result["version_check"]["alignment"]), (0, "unverified-config-path"))
                self.assertIn("CLAUDE_CONFIG_DIR", result["version_check"]["warning"])
                self.assertIn("CLAUDE_CONFIG_DIR", err.getvalue())
        self.assertEqual(self.server.calls, [])

    def test_reading_commands_work_with_such_a_directory_and_keep_stdout_clean(self):
        for value in ("~/.claude-work", "claude-work"):
            with self.subTest(value=value), patch.object(helper, "CONFIG", value), redirect_stderr(io.StringIO()) as err:
                code, rows = self.call("list", "--all", "--json")
                self.assertEqual((code, [r["id"] for r in rows]), (0, [SID]))
                out = io.StringIO()
                with redirect_stdout(out):
                    cc_participant.main(["read", SID, "--json"])
                    cc_overview.main(["overview", "--json", "--no-pr"])
                self.assertEqual([json.loads(line)["schema"] for line in out.getvalue().splitlines()[1:]], ["cc-overview/1"])
                self.assertEqual(err.getvalue().count("CLAUDE_CONFIG_DIR is not"), 3)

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
