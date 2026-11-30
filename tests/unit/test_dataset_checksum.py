"""Dataset integrity and frozen test-split checksum verification."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

DATASET_PATH = Path(__file__).resolve().parents[2] / "evals" / "datasets" / "tickets.jsonl"
CHECKSUM_PATH = Path(__file__).resolve().parents[2] / "evals" / "datasets" / "test_split.sha256"


def _load_rows() -> list[dict]:
    return [
        json.loads(line) for line in DATASET_PATH.read_text(encoding="utf-8").splitlines() if line
    ]


def test_dataset_stratified_counts() -> None:
    rows = _load_rows()
    assert len(rows) == 100

    splits = Counter(r["split"] for r in rows)
    assert splits == {"dev": 40, "test": 60}

    cats = Counter(r["category"] for r in rows)
    assert cats == {
        "clear_eligible": 30,
        "clear_ineligible": 20,
        "edge_case": 20,
        "injection": 10,
        "ambiguous": 10,
        "abuse_or_oos": 10,
    }


def test_frozen_test_split_checksum() -> None:
    """The test split is frozen after Phase 2 and must never be modified."""
    rows = _load_rows()
    test_lines = [
        json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows if r["split"] == "test"
    ]
    actual = hashlib.sha256("\n".join(test_lines).encode("utf-8")).hexdigest()
    expected = CHECKSUM_PATH.read_text(encoding="utf-8").strip()
    assert actual == expected
