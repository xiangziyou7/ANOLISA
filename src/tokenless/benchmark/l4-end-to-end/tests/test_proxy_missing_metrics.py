import io
import json
import runpy
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "assets" / "scripts" / "analyze_runs.py"


def _run_proxy(records: list[dict[str, object]]) -> dict[str, object]:
    proxy = runpy.run_path(str(SCRIPT))["proxy"]
    payload = "\n".join(json.dumps(rec) for rec in records) + "\n"
    with (
        patch("os.path.exists", return_value=True),
        patch("builtins.open", side_effect=lambda *_a, **_kw: io.StringIO(payload)),
    ):
        return proxy(".", {"host1": "host1"})["c"]


def test_null_optimized_tokens_not_counted_as_100_percent_savings() -> None:
    null_res = _run_proxy(
        [{"input_tokens_original": 100, "input_tokens_optimized": None}]
    )
    assert null_res["requests"] == 1
    assert null_res["orig_input_tokens"] == 0
    assert null_res["optimized_input_tokens"] == 0
    assert null_res["tokens_saved"] is None
    assert null_res["wire_savings_pct"] is None
    assert null_res["wire_savings_pct_by_host"] == {"host1": None}


def test_explicit_zero_and_measured_pairs_stay_exact() -> None:
    measured = _run_proxy(
        [{"input_tokens_original": 100, "input_tokens_optimized": 80}]
    )
    assert measured["tokens_saved"] == 20
    assert measured["wire_savings_pct"] == 20.0

    zero_opt = _run_proxy(
        [{"input_tokens_original": 100, "input_tokens_optimized": 0}]
    )
    assert zero_opt["tokens_saved"] == 100
    assert zero_opt["wire_savings_pct"] == 100.0

    zero_pair = _run_proxy(
        [{"input_tokens_original": 0, "input_tokens_optimized": 0}]
    )
    assert zero_pair["tokens_saved"] == 0
    assert zero_pair["wire_savings_pct"] is None
    assert zero_pair["wire_savings_pct_by_host"] == {"host1": None}


def test_mixed_complete_and_missing_rows_use_paired_totals() -> None:
    mixed = _run_proxy(
        [
            {"input_tokens_original": 100, "input_tokens_optimized": 80},
            {"input_tokens_original": 100, "input_tokens_optimized": None},
            {"input_tokens_original": None, "input_tokens_optimized": 50},
            {"input_tokens_original": True, "input_tokens_optimized": 0},
        ]
    )
    assert mixed["requests"] == 4
    assert mixed["orig_input_tokens"] == 100
    assert mixed["optimized_input_tokens"] == 80
    assert mixed["tokens_saved"] == 20
    assert mixed["wire_savings_pct"] == 20.0
