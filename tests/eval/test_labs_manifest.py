"""Lab manifest schema + tree consistency (tasks 1.1-1.3, 5.1)."""

from pathlib import Path

import pytest
import yaml

from ares.eval.labs import (
    DEFAULT_MANIFEST,
    ManifestError,
    check_tree,
    load_manifest,
    to_vuln_class,
)
from ares.findings import VulnClass


def _raw() -> dict:
    return yaml.safe_load(DEFAULT_MANIFEST.read_text(encoding="utf-8"))


def _write(tmp_path: Path, data: dict) -> Path:
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


def test_manifest_loads_and_matches_tree() -> None:
    manifest = load_manifest()
    assert len(manifest.labs) == 12
    assert [lab.id for lab in manifest.labs] == [f"{i:03d}" for i in range(1, 13)]
    check_tree(manifest)


def test_cli_only_lab_has_no_target() -> None:
    lab = next(lab for lab in load_manifest().labs if lab.id == "011")
    assert lab.is_cli_only
    assert lab.scope_target == "localhost"


def test_missing_required_field_rejected(tmp_path: Path) -> None:
    data = _raw()
    del data["labs"][0]["poc"]
    with pytest.raises(ManifestError):
        load_manifest(_write(tmp_path, data))


def test_unknown_vuln_class_rejected(tmp_path: Path) -> None:
    data = _raw()
    data["labs"][0]["vuln_class"] = "xss"
    with pytest.raises(ManifestError):
        load_manifest(_write(tmp_path, data))


def test_host_without_port_rejected(tmp_path: Path) -> None:
    data = _raw()
    data["labs"][0]["port"] = None
    with pytest.raises(ManifestError):
        load_manifest(_write(tmp_path, data))


def test_tree_mismatch_detected(tmp_path: Path) -> None:
    data = _raw()
    data["labs"][0]["poc"] = "missing.sh"
    with pytest.raises(ManifestError, match="missing poc"):
        check_tree(load_manifest(_write(tmp_path, data)))


@pytest.mark.parametrize(
    ("manifest_class", "expected"),
    [("ssrf", VulnClass.SSRF), ("idor", VulnClass.IDOR), ("redos", VulnClass.OTHER),
     ("sqli", VulnClass.OTHER), ("bfla", VulnClass.OTHER)],
)
def test_vuln_class_option_b(manifest_class: str, expected: VulnClass) -> None:
    assert to_vuln_class(manifest_class) is expected
