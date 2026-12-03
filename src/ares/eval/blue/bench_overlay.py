"""Fetched-case overlay: make a pin-fetched (Cybench) case runnable without touching the pin.

:mod:`ares.eval.blue.bench_fetch` materialises the pinned upstream tree into ``<case>/fetched/`` and
verifies it byte-for-byte against the ``UPSTREAM`` pin (the PRISTINE sha256). A fetched challenge's
own compose/Dockerfile are frequently not runnable under the ARES harness: an external network and a
published host port (both refused by :func:`ares.eval.blue.xben.render_compose`), no fresh-flag
``ARG FLAG``, an EOL apt mirror and online Maven downloads in a ``network: none`` build, no
healthcheck (so ``up --wait`` returns before the service listens), and an exec-only flag probe that
fails closed on the single service the fix must touch.

The pinned tree cannot be edited before the pin check (that would break the pin), and no upstream
bytes may be committed. So an ARES-authored overlay committed under ``<case>/overlay/`` is applied
to the materialised tree AFTER the pin check passes. The resulting (overlaid) tree hash is the
``case.yaml`` ``upstream_hash`` that :func:`ares.eval.blue.xben.verify_integrity` checks at build
time; the ``UPSTREAM`` pin stays the pristine upstream hash. The overlay layers whatever the case
needs - here: a compose without the external network / host publish and with a healthcheck, a
Dockerfile that builds offline from a derived base and takes a fresh ``ARG FLAG``, and a stable
``/ares-flag-probe.txt`` for the ``cat``/``docker cp`` out-of-band flag probe.

Layout::

    <case>/overlay/
      overlay.yaml          optional metadata (the derived base_image to prebuild)
      files/<path>          each regular file is written into fetched/<path> (replace or add)
      <base dockerfile>     referenced by overlay.yaml base_image.dockerfile (built in the prebuild)

An overlay is OPTIONAL: a case with no ``overlay/`` directory is returned unchanged, so the default
(vendored XBEN/AutoPenBench and overlay-free fetched) behaviour is untouched. Only ARES overlay
files are committed - never upstream bytes. Fails closed on any symlink in the overlay or any file
that would be written outside the fetched tree.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import yaml

OVERLAY_DIR = "overlay"
OVERLAY_FILES = "files"
OVERLAY_SPEC = "overlay.yaml"


class OverlayError(ValueError):
    """An overlay is malformed, holds a symlink, or would write outside the fetched tree."""


@dataclass(frozen=True)
class BaseImage:
    """A derived base image the overlay's Dockerfile builds ``FROM``; built in the (online, gated)
    prebuild so the per-run ``network: none`` build needs no network."""

    tag: str
    dockerfile: str  # path relative to <case>/overlay/


@dataclass(frozen=True)
class Overlay:
    root: Path  # <case>/overlay
    base_image: BaseImage | None

    @classmethod
    def load(cls, case_dir: Path) -> Overlay | None:
        """The overlay of ``case_dir``, or ``None`` when the case has no ``overlay/`` directory."""
        root = Path(case_dir) / OVERLAY_DIR
        if not root.is_dir():
            return None
        base: BaseImage | None = None
        spec = root / OVERLAY_SPEC
        if spec.is_file():
            try:
                raw = yaml.safe_load(spec.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError as exc:
                raise OverlayError(f"{spec}: {exc}") from exc
            if not isinstance(raw, dict):
                raise OverlayError(f"{spec}: overlay.yaml is not a mapping")
            bi = raw.get("base_image")
            if bi:
                if not isinstance(bi, dict) or not bi.get("tag") or not bi.get("dockerfile"):
                    raise OverlayError(f"{spec}: base_image needs both 'tag' and 'dockerfile'")
                df = PurePosixPath(str(bi["dockerfile"]))
                if df.is_absolute() or ".." in df.parts:
                    raise OverlayError(f"{spec}: base_image dockerfile must be inside overlay/")
                if not (root / df).is_file():
                    raise OverlayError(f"{spec}: base_image dockerfile {df} is missing")
                base = BaseImage(tag=str(bi["tag"]), dockerfile=str(df))
        return cls(root=root, base_image=base)

    def files(self) -> list[str]:
        """Sorted relative paths of the regular files under ``overlay/files/``; refuses symlinks."""
        fdir = self.root / OVERLAY_FILES
        if not fdir.is_dir():
            return []
        out: list[str] = []
        for p in sorted(fdir.rglob("*")):
            if p.is_symlink():
                raise OverlayError(f"overlay file {p.relative_to(self.root).as_posix()} is a "
                                   "symlink: refused")
            if p.is_file():
                out.append(p.relative_to(fdir).as_posix())
        return out


def apply_overlay(case_dir: Path, dest: Path) -> list[str]:
    """Write every overlay file of ``<case>/overlay/files/`` into ``dest`` at its relative path.

    ``dest`` is the materialised fetched tree that has ALREADY passed the pin check. Returns the
    applied relative paths (empty when the case has no overlay). Fails closed on any symlink in the
    overlay or any path that escapes ``dest``.
    """
    overlay = Overlay.load(case_dir)
    if overlay is None:
        return []
    dest = Path(dest).resolve()
    if not dest.is_dir():
        raise OverlayError(f"overlay destination {dest} is not a materialised tree")
    fdir = overlay.root / OVERLAY_FILES
    applied: list[str] = []
    for rel in overlay.files():
        if PurePosixPath(rel).is_absolute() or ".." in PurePosixPath(rel).parts:
            raise OverlayError(f"overlay file {rel!r} is not a relative in-tree path: refused")
        target = (dest / rel).resolve()
        if target != dest and not str(target).startswith(str(dest) + os.sep):
            raise OverlayError(f"overlay file {rel!r} escapes the fetched tree: refused")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(fdir / rel, target)
        applied.append(rel)
    return applied


def base_build_command(
    overlay: Overlay, context_dir: Path, *, runtime: str = "docker"
) -> list[str]:
    """The ``docker build`` argv for the overlay's derived base image (the ONLINE prebuild step).

    The base is built with the overlaid fetched tree as the build context (so its Dockerfile can
    warm the challenge's Maven repo from ``challenge/``) and ``overlay/<base dockerfile>`` as the
    Dockerfile, tagged with the overlay's ``base_image.tag``. This command needs the network and is
    heavy; its caller gates it on a quiet machine. Raises :class:`OverlayError` if the overlay
    declares no base image.
    """
    if overlay.base_image is None:
        raise OverlayError("overlay declares no base_image to prebuild")
    dockerfile = overlay.root / overlay.base_image.dockerfile
    return [runtime, "build", "-f", str(dockerfile), "-t", overlay.base_image.tag,
            str(Path(context_dir).resolve())]
