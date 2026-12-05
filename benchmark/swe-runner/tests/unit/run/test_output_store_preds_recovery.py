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

"""Truncated ``preds.json`` recovery tests for ``RunOutputStore``.

``write_prediction`` rewrote ``preds.json`` in place and re-parsed it with
``json.loads`` on the next call. A run interrupted mid-write leaves a truncated
or empty file, and every later prediction then raised ``JSONDecodeError``, so a
resumed batch could never write another prediction. A file that is valid JSON
but not an object failed the same way, one step later, on item assignment.
"""

import errno
import json
from pathlib import Path

import pytest

from swe_runner.common.models import AgentResult, InstanceResult, Prediction, SWEInstance
from swe_runner.run.io.output_store import RunOutputStore


def _prediction(instance_id: str, patch: str = "diff") -> Prediction:
    return Prediction(instance_id=instance_id, model_name_or_path="test", model_patch=patch)


@pytest.fixture
def store(tmp_path: Path) -> RunOutputStore:
    return RunOutputStore(tmp_path / "run")


class TestTruncatedPredictionsFile:
    """Resume prediction writes after corrupt files or transient read failures."""

    @pytest.mark.parametrize(
        ("content", "warning"),
        [
            (b"", "OUTPUT_LOAD_PREDICTIONS_FAILED"),
            (b'{"django__django-1": ', "OUTPUT_LOAD_PREDICTIONS_FAILED"),
            (b'{"model_patch": "\xff"}', "OUTPUT_LOAD_PREDICTIONS_FAILED"),
            (b"null", "OUTPUT_LOAD_PREDICTIONS_NOT_OBJECT"),
            (b"[1, 2]", "OUTPUT_LOAD_PREDICTIONS_NOT_OBJECT"),
        ],
        ids=["empty", "truncated-json", "invalid-utf8", "null", "array"],
    )
    def test_corrupt_preds_file_is_rebuilt(
        self,
        store: RunOutputStore,
        content: bytes,
        warning: str,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        store.output_dir.mkdir(parents=True)
        store.predictions_path.write_bytes(content)

        prediction = _prediction("django__django-2")
        store.write_prediction(prediction)

        written = json.loads(store.predictions_path.read_text(encoding="utf-8"))
        assert written == {prediction.instance_id: prediction.model_dump()}
        assert warning in caplog.text

    def test_existing_entries_are_kept(self, store: RunOutputStore) -> None:
        store.write_prediction(_prediction("django__django-1"))
        store.write_prediction(_prediction("django__django-2"))

        written = json.loads(store.predictions_path.read_text(encoding="utf-8"))
        assert sorted(written) == ["django__django-1", "django__django-2"]

    def test_one_prediction_replaces_its_own_entry(self, store: RunOutputStore) -> None:
        store.write_prediction(_prediction("django__django-1", "old"))
        store.write_prediction(_prediction("django__django-1", "new"))

        written = json.loads(store.predictions_path.read_text(encoding="utf-8"))
        assert written["django__django-1"]["model_patch"] == "new"

    def test_no_temporary_file_is_left_behind(self, store: RunOutputStore) -> None:
        store.write_prediction(_prediction("django__django-1"))

        assert [path.name for path in store.output_dir.iterdir()] == ["preds.json"]

    @pytest.mark.parametrize("errno_value", [errno.EIO, errno.EACCES], ids=["EIO", "EACCES"])
    def test_transient_read_error_preserves_existing_predictions(
        self,
        store: RunOutputStore,
        sample_instance: SWEInstance,
        monkeypatch: pytest.MonkeyPatch,
        errno_value: int,
    ) -> None:
        existing = _prediction("django__django-1", "keep")
        incoming = _prediction(sample_instance.instance_id, "new")
        result = InstanceResult(
            instance=sample_instance,
            prediction=incoming,
            agent_result=AgentResult(raw_output="", patch="new", success=True, duration_seconds=1.0),
            success=True,
        )
        store.write_prediction(existing)
        original = store.predictions_path.read_bytes()

        def fail_read(path: Path, *, encoding: str) -> str:
            assert path == store.predictions_path
            assert encoding == "utf-8"
            raise OSError(errno_value, "temporary read failure", str(path))

        with monkeypatch.context() as patch:
            patch.setattr(Path, "read_text", fail_read)
            with pytest.raises(OSError) as exc_info:
                store.save_instance_result(result)

        assert exc_info.value.errno == errno_value
        assert store.predictions_path.read_bytes() == original
        assert store.load_attempted_instance_ids() == set()
        store.save_instance_result(result)
        assert store.load_attempted_instance_ids() == {incoming.instance_id}
        merged = json.loads(store.predictions_path.read_text(encoding="utf-8"))
        assert merged == {
            existing.instance_id: existing.model_dump(),
            incoming.instance_id: incoming.model_dump(),
        }


def test_write_prediction_recovers_from_huge_integer_value_error(tmp_path: Path) -> None:
    store = RunOutputStore(tmp_path)
    store.predictions_path.write_text('{"huge": ' + ("9" * 5000) + '}', encoding="utf-8")
    store.write_prediction(
        Prediction(
            instance_id="inst-huge",
            model_name_or_path="test-model",
            model_patch="diff --git a/h b/h\n",
        )
    )
    saved = json.loads(store.predictions_path.read_text(encoding="utf-8"))
    assert list(saved.keys()) == ["inst-huge"]
