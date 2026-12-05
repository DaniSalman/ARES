"""R03 evidence store: immutable, content-addressed, hash-verified."""

from __future__ import annotations

from pathlib import Path

import pytest

from ares.game.evidence import EvidenceStore


def test_put_returns_a_hashed_ref_that_round_trips(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "ev")
    ref = store.put("# report\nbody", kind="report", record_id="r1")
    assert ref.kind == "report"
    assert ref.record_id == "r1"
    assert ref.sha256 is not None and len(ref.sha256) == 64
    assert store.get(ref) == b"# report\nbody"


def test_identical_content_collapses_to_one_blob(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "ev")
    a = store.put(b"same", kind="trace", record_id="a")
    b = store.put(b"same", kind="trace", record_id="b")
    assert a.sha256 == b.sha256
    assert list((tmp_path / "ev").glob("*.blob")) == [store.path_for(a.sha256)]


def test_existing_blob_is_not_rewritten(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "ev")
    ref = store.put(b"fixed", kind="report", record_id="r")
    mtime = store.path_for(ref.sha256).stat().st_mtime_ns
    store.put(b"fixed", kind="report", record_id="r-again")
    assert store.path_for(ref.sha256).stat().st_mtime_ns == mtime


def test_get_missing_raises(tmp_path: Path) -> None:
    from ares.game.contracts import EvidenceRef

    store = EvidenceStore(tmp_path / "ev")
    with pytest.raises(KeyError):
        store.get(EvidenceRef(record_id="x", kind="report", sha256="0" * 64))
