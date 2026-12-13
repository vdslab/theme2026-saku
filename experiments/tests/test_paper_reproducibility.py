"""Unit tests for paper reproducibility verification helpers."""

from __future__ import annotations

import json
from pathlib import Path

from verify_paper_reproducibility import _read_dotenv_key_names, compare_metric_rows


def test_read_dotenv_key_names_never_exposes_values(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\nGRB_WLSACCESSID=secret-id-123\nGRB_WLSSECRET=secret-val-456\n",
        encoding="utf-8",
    )
    keys = _read_dotenv_key_names(env_file)
    assert keys == ["GRB_WLSACCESSID", "GRB_WLSSECRET"]
    serialized = json.dumps(keys)
    assert "secret-id-123" not in serialized
    assert "secret-val-456" not in serialized


def test_compare_metric_rows_exact_and_mismatch() -> None:
    expected = {
        "status": "ok",
        "seam_method_used": "joint",
        "geometric_crossings": "8",
        "total_edge_length": "130.561063",
    }
    actual_ok = {
        "status": "ok",
        "seam_method_used": "joint",
        "geometric_crossings": 8,
        "total_edge_length": 130.5610634,
    }
    ok, diffs = compare_metric_rows(
        expected,
        actual_ok,
        str_fields=("status", "seam_method_used"),
        int_fields=("geometric_crossings",),
        float_fields=("total_edge_length",),
    )
    assert ok
    assert diffs == []

    actual_bad = {**actual_ok, "geometric_crossings": 9}
    ok_bad, diffs_bad = compare_metric_rows(
        expected,
        actual_bad,
        str_fields=("status", "seam_method_used"),
        int_fields=("geometric_crossings",),
        float_fields=("total_edge_length",),
    )
    assert not ok_bad
    assert len(diffs_bad) == 1
    assert "geometric_crossings" in diffs_bad[0]
