"""Regression tests for maxSnapshotsDuration bare-integer rejection."""

import json
from unittest.mock import patch

import pytest

from hermes.tools import handle_ws_ckpt_config


@pytest.mark.parametrize("bad_value", ["7", "+7", " +7 ", "", " \t\n"])
def test_max_snapshots_duration_rejects_counts_and_empty(bad_value: str) -> None:
    with patch("hermes.tools._require_workspace", return_value=("demo", None)), patch(
        "hermes.tools._run_ws_ckpt_cmd"
    ) as run_cmd:
        result = json.loads(
            handle_ws_ckpt_config(
                {"action": "update", "key": "maxSnapshotsDuration", "value": bad_value}
            )
        )
    assert result["success"] is False
    assert "time unit" in result["error"]
    run_cmd.assert_not_called()


@pytest.mark.parametrize(("value", "expected"), [("7d", "7d"), (" 24h ", "24h")])
def test_max_snapshots_duration_accepts_unit_suffix(value: str, expected: str) -> None:
    with patch("hermes.tools._require_workspace", return_value=("demo", None)), patch(
        "hermes.tools._run_ws_ckpt_cmd", return_value=(True, "")
    ) as run_cmd:
        result = json.loads(
            handle_ws_ckpt_config(
                {"action": "update", "key": "maxSnapshotsDuration", "value": value}
            )
        )
    assert result["success"] is True
    assert run_cmd.call_args.args[0][-2:] == ["--auto-cleanup-keep", expected]
