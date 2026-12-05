#!/usr/bin/env python3
"""Regression tests for skill_usage_from_chat_logs.py.

Drives the real CLI over a temporary copilot-shell-format log tree. A log
that interleaves well-formed tool calls with malformed records must still
exit 0 and tally only the well-formed calls.

Empty functionCall records must remain skipped rather than counted as
unnamed tools.
"""

import io
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from collections.abc import Iterator
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "docs"
    / "skills"
    / "skillfs-mount"
    / "scripts"
    / "skill_usage_from_chat_logs.py"
)

TS = "2026-01-01T00:00:00Z"


def event(parts):
    return json.dumps({"timestamp": TS, "message": {"parts": parts}}, ensure_ascii=False)


def skill_call(name):
    return {"functionCall": {"name": "skill", "args": {"skill": name}}}


class ChatLogsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.logs_dir = Path(self.tmp.name)
        chats = self.logs_dir / "projects" / "p1" / "chats"
        chats.mkdir(parents=True)
        self.log = chats / "s1.jsonl"

    def write_log(self, lines):
        self.log.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--logs-dir", str(self.logs_dir), *args],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )


class TestMalformedEntries(ChatLogsTestCase):
    def test_non_utf8_records_are_skipped(self):
        valid = [
            event([skill_call("alpha")]).encode("utf-8"),
            event([skill_call("béta")]).encode("utf-8"),
        ]
        corrupt = event([skill_call("bad")]).encode("utf-8").replace(b"bad", b"bad\xff")
        for bad_line in (b"\xff\xfe", corrupt, b"\xe2\x82"):
            for position in range(3):
                with self.subTest(bad_line=bad_line, position=position):
                    lines = valid.copy()
                    lines.insert(position, bad_line)
                    self.log.write_bytes(b"\n".join(lines))
                    proc = self.run_cli("--all-tools")
                    self.assertEqual(proc.returncode, 0, proc.stderr[-400:])
                    self.assertEqual(proc.stderr, "")
                    self.assertIn("2 tool calls total", proc.stdout)
                    self.assertIn("skill: 2", proc.stdout)
                    self.assertIn("alpha: 1", proc.stdout)
                    self.assertIn("béta: 1", proc.stdout)
                    self.assertIn("Total skill invocations: 2", proc.stdout)

    def test_unhashable_name_and_skill_do_not_abort(self):
        self.write_log(
            [
                event([skill_call("good")]),
                # Valid JSON, but the functionCall values are unhashable.
                event([{"functionCall": {"name": []}}]),
                event(
                    [{"functionCall": {"name": "skill", "args": {"skill": ["bad"]}}}]
                ),
                event([skill_call("after")]),
            ]
        )
        proc = self.run_cli("--all-tools")
        self.assertEqual(proc.returncode, 0, proc.stderr[-400:])
        self.assertIn("Total skill invocations: 2", proc.stdout)
        self.assertIn("good: 1", proc.stdout)
        self.assertIn("after: 1", proc.stdout)
        self.assertNotIn("bad:", proc.stdout)

    def test_empty_function_call_is_not_an_unnamed_tool(self):
        self.write_log(
            [
                event([skill_call("good")]),
                event([{"functionCall": {}}]),
                event([skill_call("after")]),
            ]
        )
        proc = self.run_cli("--all-tools")
        self.assertEqual(proc.returncode, 0, proc.stderr[-400:])
        self.assertIn("2 tool calls total", proc.stdout)
        self.assertIn("skill: 2", proc.stdout)
        self.assertIn("Total skill invocations: 2", proc.stdout)

    def test_non_object_records_are_skipped(self):
        self.write_log(
            [
                "[1, 2]",
                '"a bare string"',
                json.dumps({"message": "user said hello"}),
                json.dumps({"message": {"parts": "not-a-list"}}),
                event([skill_call("after")]),
            ]
        )
        proc = self.run_cli("--all-tools")
        self.assertEqual(proc.returncode, 0, proc.stderr[-400:])
        self.assertIn("1 tool calls total", proc.stdout)
        self.assertIn("after: 1", proc.stdout)


class TestChatLogCounting(ChatLogsTestCase):
    def test_vanished_log_does_not_stop_remaining_sessions(self) -> None:
        self.write_log([event([skill_call("web")])])
        last = self.log.with_name("last.jsonl")
        last.write_text(event([skill_call("web")]) + "\n", encoding="utf-8")
        gone = self.log.with_name("gone.jsonl")
        main = runpy.run_path(str(SCRIPT))["main"]
        stdout, stderr = io.StringIO(), io.StringIO()

        with (
            patch.dict(main.__globals__, iter_chat_files=lambda _: [self.log, gone, last]),
            patch.object(sys, "argv", [str(SCRIPT), "--logs-dir", str(self.logs_dir)]),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            main()

        self.assertIn("Analyzed 2 chat sessions", stdout.getvalue())
        self.assertIn("1 vanished skipped", stdout.getvalue())
        self.assertIn("web: 2", stdout.getvalue())
        self.assertIn("Total skill invocations: 2", stdout.getvalue())
        self.assertIn("gone.jsonl", stderr.getvalue())

    def test_readable_logs_preserve_exact_counts(self) -> None:
        self.write_log([event([skill_call("git"), {"functionCall": {"name": "read"}}])])
        self.log.with_name("other.jsonl").write_text(
            event([skill_call("git"), skill_call("web")]) + "\n", encoding="utf-8"
        )

        proc = self.run_cli("--all-tools")

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertIn("Analyzed 2 chat sessions", proc.stdout)
        self.assertNotIn("vanished skipped", proc.stdout)
        self.assertIn("4 tool calls total", proc.stdout)
        self.assertIn("  skill: 3", proc.stdout)
        self.assertIn("  read: 1", proc.stdout)
        self.assertIn("  git: 2", proc.stdout)
        self.assertIn("  web: 1", proc.stdout)
        self.assertIn("Total skill invocations: 3", proc.stdout)

    def test_counts_each_call_before_requesting_the_next(self) -> None:
        self.write_log([event([skill_call("git")])])
        main = runpy.run_path(str(SCRIPT))["main"]
        skills: Counter[str] = Counter()
        tools: Counter[str] = Counter()
        counters = iter((skills, tools))

        def calls(_: str) -> Iterator[tuple[str, str, str]]:
            yield "skill", "git", TS
            self.assertEqual(skills["git"], 1)
            self.assertEqual(tools["skill"], 1)
            yield "skill", "git", TS

        with (
            patch.dict(main.__globals__, parse_function_calls=calls, Counter=lambda: next(counters)),
            patch.object(sys, "argv", [str(SCRIPT), "--logs-dir", str(self.logs_dir)]),
            redirect_stdout(io.StringIO()),
        ):
            main()

        self.assertEqual(skills["git"], 2)
        self.assertEqual(tools["skill"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
