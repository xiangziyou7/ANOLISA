# Copyright 2026 Alibaba Cloud
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import yaml
from ce_runner import mcp_mock_services, parallel


def _endpoint(authority: str, route: str) -> str:
    query = "?" if route == "health" else "?source=localhost:9101&limit=2"
    return f"http://{authority}/calendar/{route}{query}"


def _write_task(tmp_path: Path, authority: str) -> Path:
    task = {
        "services": [
            {
                "name": "calendar",
                "port": 9101,
                "command": "python mock.py",
                "health_check": _endpoint(authority, "health"),
                "reset_endpoint": _endpoint(authority, "reset"),
                "ready_timeout": 0,
            }
        ],
        "tools": [{"name": "list_events"}],
        "tool_endpoints": [
            {"tool_name": "list_events", "url": _endpoint(authority, "events")}
        ],
    }
    task_yaml = tmp_path / "task.yaml"
    task_yaml.write_text(yaml.safe_dump(task), encoding="utf-8")
    return task_yaml


@pytest.mark.parametrize(
    ("authority", "expected_authority"),
    [
        ("localhost:9101", "localhost:9151"),
        ("127.0.0.1:9101", "127.0.0.1:9151"),
        ("[::1]:9101", "[::1]:9151"),
        ("localhost.example.com:9101", "localhost.example.com:9101"),
    ],
)
def test_worker_and_mcp_endpoints_apply_the_same_port_offset(
    tmp_path: Path, authority: str, expected_authority: str
) -> None:
    task_yaml = _write_task(tmp_path, authority)
    manager = mcp_mock_services.MockServiceManager(task_yaml, port_offset=50)
    assert manager.tool_endpoints[0]["endpoint_url"] == _endpoint(
        expected_authority, "events"
    )

    with patch.object(parallel.httpx, "post", return_value=Mock(status_code=200)) as post:
        parallel.start_mock_services_with_offset(str(task_yaml), str(tmp_path), 50)
        parallel.reset_services_with_offset(str(task_yaml), 50)
        manager.start_all()
        manager.reset_all()
        handler = Mock(path="/calendar/reset")
        mcp_mock_services.AuditHTTPServer(manager)._create_handler().do_POST(handler)

    health = _endpoint(expected_authority, "health")
    reset = _endpoint(expected_authority, "reset")
    assert [call.args[0] for call in post.call_args_list] == [
        health, reset, health, reset, reset
    ]
    handler._send_json.assert_called_once_with(200, {"status": "reset"})


@pytest.mark.parametrize("authority", ["localhost:bad", "127.0.0.1:65536", "[::1:9101"])
def test_malformed_endpoints_use_existing_health_and_reset_error_handling(
    tmp_path: Path, authority: str
) -> None:
    task_yaml = _write_task(tmp_path, authority)
    manager = mcp_mock_services.MockServiceManager(task_yaml, port_offset=50)
    assert manager.tool_endpoints[0]["endpoint_url"] == _endpoint(authority, "events")

    with (
        patch.object(
            parallel.httpx, "post", side_effect=parallel.httpx.InvalidURL("invalid URL")
        ) as post,
        patch.object(parallel.subprocess, "Popen"),
        patch.object(parallel, "log") as log,
    ):
        with pytest.raises(RuntimeError, match="calendar.*failed to become healthy"):
            parallel.start_mock_services_with_offset(str(task_yaml), str(tmp_path), 50)
        parallel.reset_services_with_offset(str(task_yaml), 50)
        manager.reset_all()

    log.assert_called_once_with("  [WARNING] reset calendar failed: invalid URL")
    assert [call.args[0] for call in post.call_args_list] == [
        _endpoint(authority, "health"),
        _endpoint(authority, "reset"),
        _endpoint(authority, "reset"),
    ]


def test_mcp_module_entry_point_loads_without_preimporting() -> None:
    result = subprocess.run(
        [sys.executable, "-W", "error::RuntimeWarning", "-m", "ce_runner.mcp_mock_services", "--help"],
        cwd=Path(mcp_mock_services.__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "--port-offset" in result.stdout
