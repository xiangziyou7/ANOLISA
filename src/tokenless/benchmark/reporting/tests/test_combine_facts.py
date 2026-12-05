import sys
from pathlib import Path

import pytest

REPORTING_ROOT = Path(__file__).resolve().parents[1]
if str(REPORTING_ROOT) not in sys.path:
    sys.path.insert(0, str(REPORTING_ROOT))

from reportgen.model import ReportError, Row, combine  # noqa: E402


def _make_row(facts: tuple[int, int] | None) -> Row:
    return Row(
        "l1",
        "tokenless",
        "default",
        "sample-1",
        "logs",
        10,
        4,
        facts=facts,
        output_hash="abc123",
    )


def test_conflicting_facts_raise_in_either_order() -> None:
    with pytest.raises(ReportError):
        combine([_make_row((1, 1)), _make_row((0, 1))])
    with pytest.raises(ReportError):
        combine([_make_row((0, 1)), _make_row((1, 1))])


def test_missing_plus_known_facts_is_order_independent() -> None:
    forward = combine([_make_row(None), _make_row((1, 1))])
    backward = combine([_make_row((1, 1)), _make_row(None)])
    assert len(forward) == 1 and forward[0].facts == (1, 1)
    assert len(backward) == 1 and backward[0].facts == (1, 1)


def test_identical_facts_merge_cleanly() -> None:
    merged = combine([_make_row((1, 1)), _make_row((1, 1))])
    assert len(merged) == 1
    assert merged[0].observations == 2
    assert merged[0].facts == (1, 1)
