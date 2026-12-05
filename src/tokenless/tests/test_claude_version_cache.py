"""Regression tests for invalid/truncated Claude Code version cache entries."""

from __future__ import annotations

import runpy
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

_ADAPTERS = Path(__file__).resolve().parents[1] / "adapters" / "tokenless"
_COMMON_HOOKS = _ADAPTERS / "common" / "hooks"
_CLAUDE_ADAPTER = _ADAPTERS / "claude-code" / "hook_adapter.py"


class ClaudeVersionCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        with patch.dict(sys.modules), patch.object(
            sys, "path", [str(_COMMON_HOOKS), *sys.path]
        ):
            for name in ("hook_utils", "result_utils"):
                sys.modules.pop(name, None)
            adapter = runpy.run_path(str(_CLAUDE_ADAPTER))
        self.cached_version = adapter["_cached_claude_version"]
        self.replacement_capability = adapter["post_tool_replacement_capability"]

        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.cache = Path(temporary.name) / ".claude-version"
        binary = Path(temporary.name) / "claude"
        binary.touch()
        self.binary = str(binary)
        stat = binary.stat()
        self.cache_key = f"{binary}:{int(stat.st_mtime)}:{stat.st_size}"
        self.cached_version.__globals__["_CLAUDE_VERSION_CACHE"] = str(self.cache)

    def test_invalid_cache_is_repaired_and_then_reused(self) -> None:
        version_line = "2.1.125 (Claude Code)"
        probe = subprocess.CompletedProcess([], 0, version_line + "\n", "")
        invalid_lines = [b"", b"unknown version", b"\x81"]
        digit_limit = getattr(sys, "get_int_max_str_digits", lambda: 0)()
        if digit_limit:
            invalid_lines.append(b"9" * (digit_limit + 1) + b".1.1")
        for invalid_line in invalid_lines:
            with self.subTest(invalid_line=invalid_line):
                self.cache.write_text(f"{self.cache_key}\n")
                with self.cache.open("ab") as cache_file:
                    cache_file.write(invalid_line)
                with patch("subprocess.run", return_value=probe) as run:
                    self.assertEqual(self.cached_version(self.binary), (2, 1, 125))
                    self.assertEqual(
                        self.cache.read_text(), f"{self.cache_key}\n{version_line}"
                    )
                    self.assertEqual(self.cached_version(self.binary), (2, 1, 125))
                    run.assert_called_once_with(
                        [self.binary, "--version"],
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )

    def test_permission_errors_do_not_discard_the_probed_version(self) -> None:
        version_line = "2.1.125 (Claude Code)"
        probe = subprocess.CompletedProcess([], 0, version_line, "")
        with (
            patch("builtins.open", side_effect=PermissionError("cache read denied")),
            patch("subprocess.run", return_value=probe) as run,
            patch("os.open", side_effect=PermissionError("cache write denied")) as write,
        ):
            self.assertEqual(self.cached_version(self.binary), (2, 1, 125))
            run.assert_called_once()
            write.assert_called_once()

    def test_failed_reprobe_disables_replacement(self) -> None:
        truncated = f"{self.cache_key}\n"
        self.cache.write_text(truncated)
        outcomes = [
            subprocess.CompletedProcess([], 1, "", "version unavailable"),
            subprocess.CompletedProcess([], 0, "unknown version", ""),
            subprocess.TimeoutExpired([self.binary, "--version"], 5),
        ]
        digit_limit = getattr(sys, "get_int_max_str_digits", lambda: 0)()
        if digit_limit:
            outcomes.append(
                subprocess.CompletedProcess([], 0, "9" * (digit_limit + 1) + ".1.1", "")
            )
        for outcome in outcomes:
            with (
                self.subTest(outcome=type(outcome).__name__),
                patch.dict(
                    self.cached_version.__globals__,
                    {"resolve_binary": lambda _: self.binary},
                ),
                patch("subprocess.run") as run,
            ):
                if isinstance(outcome, Exception):
                    run.side_effect = outcome
                else:
                    run.return_value = outcome
                self.assertEqual(self.replacement_capability(), "none")
                run.assert_called_once()
                self.assertEqual(self.cache.read_text(), truncated)


if __name__ == "__main__":
    unittest.main()
