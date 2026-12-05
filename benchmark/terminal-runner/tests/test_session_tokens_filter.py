"""Regression test for filtering trajectory JSONL files in token collection."""

from __future__ import annotations

import json
import os
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


def test_collect_session_tokens_ignores_newer_trajectory_jsonl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for mod, attr in (
        ("harbor.agents.base", "BaseAgent"),
        ("harbor.environments.base", "BaseEnvironment"),
        ("harbor.models.agent.context", "AgentContext"),
    ):
        monkeypatch.setitem(sys.modules, mod, SimpleNamespace(**{attr: object}))

    agent_path = (
        Path(__file__).resolve().parents[1]
        / "external_agent"
        / "openclaw_external_agent.py"
    )
    agent_cls = runpy.run_path(str(agent_path))["OpenClawExternalAgent"]

    sessions_dir = tmp_path / "agents" / "main" / "sessions"
    sessions_dir.mkdir(parents=True)
    session_file = sessions_dir / "s.jsonl"
    traj_file = sessions_dir / "s.trajectory.jsonl"

    session_file.write_text(
        json.dumps(
            {
                "type": "message",
                "message": {"usage": {"totalTokens": 7, "input": 5, "output": 2}},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    traj_file.write_text(json.dumps({"type": "trace"}) + "\n", encoding="utf-8")
    os.utime(session_file, (1_700_000_000, 1_700_000_000))
    os.utime(traj_file, (1_700_000_100, 1_700_000_100))

    report = agent_cls._collect_session_tokens(None, str(tmp_path), "main")
    assert report is not None
    assert report["session_file"] == "s.jsonl"
    assert report["total_tokens"] == 7
