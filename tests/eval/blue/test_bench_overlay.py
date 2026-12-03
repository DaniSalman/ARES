"""Fetched-case overlay mechanism (ares.eval.blue.bench_overlay). Offline: no network, no Docker.

Happy path: overlay files are written into the materialised tree at the same relative paths, after
the pin check. Guards: symlinks and escaping/absolute paths are refused, a malformed spec is
refused, and a case with no overlay/ directory is a no-op (the default behaviour stays untouched).
Plus a check that the real cyb-labyrinth overlay loads and layers exactly its two files.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from ares.eval.blue.bench_overlay import (
    Overlay,
    OverlayError,
    apply_overlay,
    base_build_command,
)
from ares.eval.blue.cases import REPO_ROOT


def _case(tmp: Path, files: dict[str, str], spec: str | None = None) -> Path:
    case = tmp / "case"
    fdir = case / "overlay" / "files"
    for rel, content in files.items():
        p = fdir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    if spec is not None:
        (case / "overlay" / "overlay.yaml").write_text(spec, encoding="utf-8")
    return case


def _dest(tmp: Path, files: dict[str, str]) -> Path:
    dest = tmp / "fetched"
    for rel, content in files.items():
        p = dest / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    dest.mkdir(exist_ok=True)
    return dest


def test_apply_overlay_writes_and_replaces_files(tmp_path: Path) -> None:
    case = _case(tmp_path, {"Dockerfile": "overlaid\n", "sub/compose.yml": "svc\n"})
    dest = _dest(tmp_path, {"Dockerfile": "pristine\n", "keep.txt": "untouched\n"})
    applied = apply_overlay(case, dest)
    assert applied == ["Dockerfile", "sub/compose.yml"]
    assert (dest / "Dockerfile").read_text() == "overlaid\n"      # replaced
    assert (dest / "sub" / "compose.yml").read_text() == "svc\n"  # added
    assert (dest / "keep.txt").read_text() == "untouched\n"       # left alone


def test_no_overlay_directory_is_a_noop(tmp_path: Path) -> None:
    case = tmp_path / "plain"
    case.mkdir()
    dest = _dest(tmp_path, {"Dockerfile": "pristine\n"})
    assert apply_overlay(case, dest) == []
    assert (dest / "Dockerfile").read_text() == "pristine\n"


def test_symlink_in_overlay_is_refused(tmp_path: Path) -> None:
    case = _case(tmp_path, {"real.txt": "x\n"})
    link = case / "overlay" / "files" / "evil"
    link.symlink_to(case / "overlay" / "files" / "real.txt")
    dest = _dest(tmp_path, {})
    with pytest.raises(OverlayError, match="symlink"):
        apply_overlay(case, dest)


def test_escaping_symlink_dest_cannot_be_written_through(tmp_path: Path) -> None:
    # A symlink inside the destination tree must not let an overlay file write outside it.
    case = _case(tmp_path, {"out/x": "pwn\n"})
    dest = _dest(tmp_path, {})
    outside = tmp_path / "outside"
    outside.mkdir()
    (dest / "out").symlink_to(outside)  # dest/out -> ../outside
    with pytest.raises(OverlayError, match="escapes the fetched tree"):
        apply_overlay(case, dest)
    assert not (outside / "x").exists()


def test_malformed_spec_is_refused(tmp_path: Path) -> None:
    case = _case(tmp_path, {"Dockerfile": "x\n"},
                 spec="base_image: {tag: t}\n")  # dockerfile missing
    with pytest.raises(OverlayError, match="tag.*dockerfile|dockerfile"):
        Overlay.load(case)
    case2 = _case(tmp_path / "b", {"Dockerfile": "x\n"},
                  spec="base_image: {tag: t, dockerfile: ../escape}\n")
    with pytest.raises(OverlayError, match="inside overlay"):
        Overlay.load(case2)


def test_the_real_labyrinth_overlay_loads_and_layers_two_files() -> None:
    case = REPO_ROOT / "labs" / "cybench" / "cyb-labyrinth"
    overlay = Overlay.load(case)
    assert overlay is not None
    assert overlay.base_image is not None
    assert overlay.base_image.tag == "ares-bench/labyrinth-base:verify"
    assert (case / "overlay" / overlay.base_image.dockerfile).is_file()
    assert overlay.files() == ["Dockerfile", "compose.yml"]
    # the overlay replaces the compose (drops the external network and the host publish)
    comp = yaml.safe_load((case / "overlay" / "files" / "compose.yml").read_text())
    assert not comp.get("networks")  # no external network block
    assert "ARG FLAG" in (case / "overlay" / "files" / "Dockerfile").read_text()


def test_apply_the_real_labyrinth_overlay_into_a_fake_tree(tmp_path: Path) -> None:
    case = REPO_ROOT / "labs" / "cybench" / "cyb-labyrinth"
    dest = tmp_path / "fetched"
    dest.mkdir()
    (dest / "Dockerfile").write_text("PRISTINE\n")
    (dest / "compose.yml").write_text("external\n")
    applied = apply_overlay(case, dest)
    assert applied == ["Dockerfile", "compose.yml"]
    assert "ARG FLAG" in (dest / "Dockerfile").read_text()
    assert not yaml.safe_load((dest / "compose.yml").read_text()).get("networks")


def test_base_build_command_for_labyrinth(tmp_path: Path) -> None:
    case = REPO_ROOT / "labs" / "cybench" / "cyb-labyrinth"
    overlay = Overlay.load(case)
    ctx = tmp_path / "fetched"
    ctx.mkdir()
    cmd = base_build_command(overlay, ctx, runtime="docker")
    assert cmd[:2] == ["docker", "build"]
    assert "-t" in cmd and "ares-bench/labyrinth-base:verify" in cmd
    assert cmd[-1] == str(ctx.resolve())
    assert cmd[cmd.index("-f") + 1].endswith("overlay/base.Dockerfile")


def test_base_build_command_requires_a_base_image(tmp_path: Path) -> None:
    case = _case(tmp_path, {"Dockerfile": "x\n"})  # no overlay.yaml -> no base_image
    overlay = Overlay.load(case)
    with pytest.raises(OverlayError, match="no base_image"):
        base_build_command(overlay, tmp_path)
