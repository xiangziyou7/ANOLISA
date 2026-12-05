"""Regression tests for QwenCode tool response wrappers."""

from __future__ import annotations

import json
import runpy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

_ADAPTERS = Path(__file__).resolve().parents[1] / "adapters" / "tokenless"
_COMMON_HOOKS = _ADAPTERS / "common" / "hooks"
_QWENCODE_ADAPTER = _ADAPTERS / "qwencode" / "hook_adapter.py"

with patch.dict(sys.modules), patch.object(
    sys, "path", [str(_COMMON_HOOKS), *sys.path]
):
    for name in ("hook_utils", "result_utils"):
        sys.modules.pop(name, None)
    from result_utils import post_tool_payload_fields

    response = runpy.run_path(str(_QWENCODE_ADAPTER))["response"]


class QwenCodeReturnDisplayTests(unittest.TestCase):
    def test_return_display_keeps_process_error_and_exit_code(self) -> None:
        display = {"stderr": "command failed", "exitCode": 127}
        for visible in (display, json.dumps(display)):
            wrapper = {"returnDisplay": visible, "isError": False}
            for raw in (wrapper, json.dumps(wrapper)):
                with self.subTest(raw=raw):
                    result = response(
                        {"tool_name": "run_shell_command", "tool_response": raw}
                    )
                    self.assertEqual(result.value, visible)
                    self.assertEqual(result.status, "error")
                    self.assertEqual(
                        post_tool_payload_fields(result), ("command failed", 127, False)
                    )

    def test_llm_content_takes_precedence(self) -> None:
        wrapper = {
            "llmContent": "",
            "returnDisplay": {"stderr": "display only", "exitCode": 127},
            "isError": False,
        }
        for raw in (wrapper, json.dumps(wrapper)):
            with self.subTest(raw=raw):
                result = response(
                    {"tool_name": "run_shell_command", "tool_response": raw}
                )
                self.assertEqual(result.value, "")
                self.assertEqual(result.status, "success")
                self.assertEqual(post_tool_payload_fields(result), ("", None, False))

    def test_outer_error_flag_applies_to_visible_content(self) -> None:
        wrapper = {"llmContent": None, "returnDisplay": "request failed", "isError": True}
        for raw in (wrapper, json.dumps(wrapper)):
            with self.subTest(raw=raw):
                result = response({"tool_name": "CustomTool", "tool_response": raw})
                self.assertEqual(result.status, "error")
                self.assertEqual(
                    post_tool_payload_fields(result), ("request failed", None, False)
                )

    def test_business_json_retains_original_text(self) -> None:
        for raw in (
            '{ "items": [{ "returnDisplay": "business data", "isError": true }] }\n',
            '[ { "returnDisplay": "in an array", "isError": true } ]',
            '{"returnDisplay": "summary", "user": "alice", "count": 3}',
            '{"isError": true, "ok": 1}',
            '"a JSON string"',
            "null",
        ):
            with self.subTest(raw=raw):
                result = response({"tool_name": "run_shell_command", "tool_response": raw})
                self.assertEqual(result.value, raw)
                self.assertEqual(result.envelope, raw)
                self.assertEqual(result.status, "success")
                self.assertEqual(post_tool_payload_fields(result), (raw, None, False))


if __name__ == "__main__":
    unittest.main()
