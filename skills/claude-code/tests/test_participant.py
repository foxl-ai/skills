"""cc_participant.read_after: what a session said and did after a transcript cursor.

The entry shapes are the ones Claude Code 2.1.335 wrote for a real `claude --bg` session on
2026-12-03 (user prompt as a string, assistant thinking / tool_use / text blocks, tool results
as user entries with a list, request blobs, and the `system` / `turn_duration` end mark).
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import cc_participant  # noqa: E402


def entry(**kw):
    return json.dumps(kw) + "\n"


PROMPT = entry(type="user", message={"role": "user", "content": "Run the tests."}, timestamp="2026-12-03T17:19:19Z")
BLOB = entry(type="api-request-blob", message={"role": "system", "content": [{"type": "text", "text": "SYSTEM PROMPT"}]})
THINK = entry(type="assistant", message={"role": "assistant", "content": [{"type": "thinking", "thinking": "private"}]})
TOOL = entry(type="assistant", timestamp="2026-12-03T17:19:22Z", message={"role": "assistant", "content": [
    {"type": "tool_use", "name": "Bash", "input": {"command": "npm test", "description": "Run the tests"}}]})
RESULT = entry(type="user", message={"role": "user", "content": [{"type": "tool_result", "content": "SECRET OUTPUT"}]})
TEXT = entry(type="assistant", timestamp="2026-12-03T17:19:45Z", message={"role": "assistant", "content": [
    {"type": "text", "text": "All 12 tests pass."}]})
END = entry(type="system", subtype="turn_duration")


class ReadAfter(unittest.TestCase):
    def write(self, *parts, tail=""):
        fd, path = tempfile.mkstemp(suffix=".jsonl")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(parts) + tail)
        self.addCleanup(os.unlink, path)
        return path

    def test_reads_only_the_sessions_words_and_tool_calls(self):
        path = self.write(PROMPT, BLOB, THINK, TOOL, RESULT, TEXT, END)
        items, nxt, done = cc_participant.read_after(path, 0)
        self.assertEqual([i["kind"] for i in items], ["tool", "text"])
        self.assertEqual(items[0]["name"], "Bash")
        self.assertEqual(items[0]["what"], "Run the tests")
        self.assertEqual(items[1]["text"], "All 12 tests pass.")
        self.assertEqual(nxt, 7)
        self.assertTrue(done)
        # Never the request blob (system prompt), a tool result, or the model's thinking.
        dumped = json.dumps(items)
        for private in ("SYSTEM PROMPT", "SECRET OUTPUT", "private"):
            self.assertNotIn(private, dumped)

    def test_cursor_skips_what_was_read(self):
        path = self.write(PROMPT, TOOL, RESULT, TEXT, END)
        _, first, _ = cc_participant.read_after(path, 0)
        items, nxt, done = cc_participant.read_after(path, first)
        self.assertEqual((items, nxt, done), ([], first, False))

    def test_turn_not_done_until_the_end_mark(self):
        path = self.write(PROMPT, TOOL, RESULT, TEXT)
        items, _, done = cc_participant.read_after(path, 0)
        self.assertEqual(items[-1]["text"], "All 12 tests pass.")
        self.assertFalse(done)

    def test_a_new_prompt_after_the_end_mark_opens_a_turn(self):
        path = self.write(PROMPT, TEXT, END, PROMPT)
        _, _, done = cc_participant.read_after(path, 0)
        self.assertFalse(done)

    def test_a_line_still_being_written_is_not_consumed(self):
        path = self.write(PROMPT, TEXT, tail=TEXT.rstrip("\n")[:20])
        items, nxt, _ = cc_participant.read_after(path, 0)
        self.assertEqual(nxt, 2)
        self.assertEqual(len(items), 1)

    def test_missing_transcript_reads_nothing(self):
        self.assertEqual(cc_participant.read_after("/nonexistent/x.jsonl", 3), ([], 3, False))


if __name__ == "__main__":
    unittest.main()
