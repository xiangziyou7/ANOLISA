# Copyright 2026 Alibaba Cloud
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from ce_runner.session_trace_converter import convert_session_to_trace


def _assistant(content: object, timestamp: str = "2026-05-27T10:00:00Z") -> dict:
    return {
        "type": "message",
        "timestamp": timestamp,
        "message": {"role": "assistant", "content": content},
    }


def _convert(tmp_path: Path, events: list[dict]) -> list[dict]:
    session_file = tmp_path / "session.jsonl"
    session_file.write_text(
        "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8"
    )
    out_file = tmp_path / "trace.jsonl"
    convert_session_to_trace(
        str(session_file),
        {"task_id": "T_MULTI", "services": [], "tools": []},
        str(out_file),
        preloaded_audit_data={},
    )
    return [
        json.loads(line)
        for line in out_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_string_content_is_used_in_message_and_final_text(tmp_path: Path) -> None:
    trace = _convert(tmp_path, [_assistant("  Result: 42  ")])

    assert trace[1]["message"]["content"] == [{"type": "text", "text": "  Result: 42  "}]
    assert trace[-1]["final_text"] == "Result: 42"


def test_null_content_is_empty_in_message_and_final_text(tmp_path: Path) -> None:
    trace = _convert(tmp_path, [_assistant(None)])

    assert trace[1]["message"]["content"] == []
    assert trace[-1]["final_text"] == ""


def test_final_text_joins_all_text_blocks_in_order(tmp_path: Path) -> None:
    trace = _convert(
        tmp_path,
        [
            _assistant([
                {"type": "text", "text": "  Result:  "},
                {"type": "text"},
                {"type": "text", "text": None},
                {"type": "text", "text": " \t"},
                {"type": "text", "text": ""},
                {"type": "thinking", "thinking": "internal"},
                {"type": "image"},
                "unexpected block",
                {"type": "text", "text": "42"},
            ]),
        ],
    )
    assert trace[1]["message"]["content"] == [
        {"type": "text", "text": "  Result:  "},
        {"type": "text", "text": " \t"},
        {"type": "text", "text": ""},
        {"type": "text", "text": "42"},
    ]
    assert trace[1]["message"]["reasoning_content"] == "internal"
    assert trace[-1]["final_text"] == "Result:  \n42"


@pytest.mark.parametrize(
    "last_content",
    [None, " \t", [{"type": "toolCall", "id": "c1", "name": "noop", "arguments": {}}]],
)
def test_final_text_falls_back_when_last_assistant_has_no_text(
    tmp_path: Path, last_content: object
) -> None:
    trace = _convert(
        tmp_path,
        [
            _assistant("Earlier answer"),
            _assistant(last_content, "2026-05-27T10:00:05Z"),
        ],
    )
    assert trace[-1]["final_text"] == "Earlier answer"
