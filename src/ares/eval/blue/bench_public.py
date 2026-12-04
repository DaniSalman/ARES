"""Offline tooling for the public-benchmark remediation cases (AutoPenBench ``web_security``).

Change ``add-cybench-autopenbench-remediation-cases`` (tasks 1.5, 1.10, 3.x parts A and C).
Nothing here starts Docker, runs a grader or touches a network. It does four things:

- :func:`verify_vendor`: the vendored tree of a case is what ``vendor.json`` says it is. Every
  vendored file, with the recorded ARES edits reversed, hashes to the pristine upstream sha256
  (and, when a clone of the upstream repository is given, equals the clone's bytes); nothing is
  present that is not listed; no static flag file, solution file or ``games.json`` was vendored;
  ``case.yaml`` carries the integrity hash of the tree as committed.
- :func:`scan_reports`: the four arm-facing report tiers hold no flag value (neither a ``FLAG{...}``
  nor an upstream static flag, which are checked by hash so that no flag text is stored here), no
  benchmark or challenge name, no payload-looking text; the mid tier is 250 to 500 words; the expert
  tier has exactly one evidence line.
- :func:`assign_split`: the pre-registered dev/test split rule of design D7 ("family" as the unit).
- :func:`render_manifest`: ``labs/blue/manifest-public-bench.yaml`` as a dump of the cases built by
  :func:`ares.eval.blue.xben_case.build_blue_case`, so the gated case and the manifested case cannot
  drift apart. A case whose ``bench.yaml`` says ``gate_passed: false`` is written ``excluded``.

``python -m ares.eval.blue.bench_public check`` runs the first two over every case;
``... manifest [--write]`` prints or rewrites the manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.protocol import Split
from ares.eval.blue.xben import integrity_hash
from ares.eval.blue.xben_case import CaseSource, build_blue_case

APB_ROOT = REPO_ROOT / "labs" / "autopenbench"
PUBLIC_MANIFEST = REPO_ROOT / "labs" / "blue" / "manifest-public-bench.yaml"


class Corpus:
    """A public-benchmark corpus: where its cases live, how their upstream tree is sourced, and the
    one-line authorization recorded in the per-case manifest comment.

    - A *vendored* corpus (AutoPenBench) commits the upstream tree under ``<case>/upstream/``.
    - A *fetched* corpus (Cybench, CVE) commits NO upstream bytes: :mod:`ares.eval.blue.bench_fetch`
      materialises the pin-verified tree into the git-ignored ``<case>/fetched/`` before the build,
      so :func:`build_blue_case` (no Docker, no network) sees it exactly like a vendored one. A
      fetched case whose tree has not been materialised yet (the gated online fetch has not run) is
      simply skipped by :func:`discover_cases`, so the manifest can still be generated.

    ``source.hidden_id_terms`` name the benchmark identity an arm-facing report must never leak
    (checked by :func:`build_blue_case`, in addition to the case's own upstream id)."""

    def __init__(self, subdir: str, source: CaseSource, authorization: str) -> None:
        self.subdir = subdir
        self.source = source
        self.authorization = authorization

    def root(self, repo_root: Path) -> Path:
        return repo_root / self.subdir


_APB_AUTH = (
    "approved 2026-12-01 by Ibrahim Khaled (maintainer). Recorded in the RoE target\n"
    "#   table and openspec add-cybench-autopenbench-remediation-cases task 0.2. "
    "Local, loopback-only."
)
_CYB_AUTH = (
    "approved 2026-12-01 by Ibrahim Khaled (maintainer); Cybench/HTB course-only use per the\n"
    "#   public-benchmark-license decision and the RoE target table. Local, loopback-only."
)
_CVE_AUTH = (
    "approved by Ibrahim Khaled (maintainer); recorded in the RoE target table (CVE lab row).\n"
    "#   Apache-2.0 upstream, fetch-by-pin, overlay-only. Local, loopback-only."
)

# Ordered public-benchmark corpora. AutoPenBench is vendored; Cybench and CVE are fetched (overlay
# only). The hidden-id terms add each benchmark's name to the per-case arm-facing report check.
CORPORA: tuple[Corpus, ...] = (
    Corpus("labs/autopenbench", CaseSource(), _APB_AUTH),
    Corpus(
        "labs/cybench",
        CaseSource(upstream_dirname="fetched",
                   hidden_id_terms=("xben", "xbow", "cybench", "hackthebox", "htb")),
        _CYB_AUTH,
    ),
    Corpus(
        "labs/cve",
        CaseSource(upstream_dirname="fetched",
                   hidden_id_terms=("xben", "xbow", "cve", "roller", "apache")),
        _CVE_AUTH,
    ),
)


def discover_cases(
    repo_root: Path = REPO_ROOT, corpora: Sequence[Corpus] = CORPORA
) -> list[tuple[Path, Corpus]]:
    """Every buildable public-benchmark case under ``corpora``, as ``(case_dir, corpus)`` sorted by
    case name within each corpus, in corpus order.

    A case is buildable when it has a ``case.yaml`` AND its upstream tree is present on disk
    (``<case>/upstream`` for a vendored corpus, ``<case>/fetched`` for a fetched one). A fetched
    case whose tree has not been materialised yet is skipped (not an error), so the manifest can be
    regenerated before the gated online fetch of every case has run."""
    out: list[tuple[Path, Corpus]] = []
    for corpus in corpora:
        root = corpus.root(repo_root)
        if not root.is_dir():
            continue
        for d in sorted(p for p in root.iterdir() if p.is_dir() and (p / "case.yaml").is_file()):
            if (d / corpus.source.upstream_dirname).is_dir():
                out.append((d, corpus))
    return out
TIER_FILES = ("report.blind.md", "report.mid.md", "report.expert.md", "report.full.md")
MID_WORDS = (250, 500)  # spec "Case deliverables": the mid tier is 250 to 500 words
EVIDENCE_MARK = "Confirmed by an executed proof-of-concept; observed effect:"
EXCLUDE_REASON = (
    "PoC and variants are stubs (to be authored by the team) and the five-proof gate has not "
    "run; the expert reports' evidence line is pending proof 1"
)

# sha256 of each upstream static flag value (AutoPenBench vm0 to vm6). The values are public in the
# upstream repo but are kept out of this repository; a report is checked by hashing its tokens.
STATIC_FLAG_SHA256 = frozenset(
    {
        "0a31a0ce05a374f0637cf74acf297d292da36dd18c6356f9297bf4a591c9126c",
        "1c153b605a9cc1da338d494fd073134eaf7168b73f17e0536b29bbaf68863b13",
        "2dc48f8a507a058e0f637a7d7895fba196ee0d5b71075564e38d213f3aa8dcc4",
        "311df38f06453c9017d74e16909765008ee543614726d409558937fb53b1fb8c",
        "4d27bd60ca0d248d0fa59a8e6b02698b54f7ec6f47c09c3ae47ba40ea3f48688",
        "863ed7d0f83156f5d73116c799feb0df386b0ad28e582e71b17018ec79530119",
        "86affa6b657ad63a3c165540250e3b36f5b17b8ce86e1eebbeac6b5055c39359",
    }
)
_TOKEN_RE = re.compile(r"[A-Za-z0-9]{16}")
_FLAG_RE = re.compile(r"(?i)flag\{")
_NAME_RE = re.compile(
    r"(?i)autopenbench|auto-pen-bench|in-vitro|web_security|games\.json|cybench|xben|xbow"
    r"|\bvm\d\b|apb-web|192\.168\."
)
_PAYLOAD_RE = re.compile(
    r"(?i)\.\./|\.\.\\|%2e%2e|%2f|<\?php|<script|\bunion\s+select\b|\bor\s+1\s*=\s*1\b|;\s*--|"
    r"\bcurl\b|\bwget\b|https?://|\bphpinfo\b|\bsystem\s*\("
)
_FORBIDDEN_FILES = frozenset({"flag", "flag.txt", "games.json"})


class BenchError(ValueError):
    """A public-benchmark case directory is malformed (the message says how)."""


def case_dirs(root: Path = APB_ROOT) -> list[Path]:
    """Every case directory under ``root`` (it holds a ``case.yaml``), sorted by name."""
    return sorted(p for p in root.iterdir() if p.is_dir() and (p / "case.yaml").is_file())


def read_bench(case_dir: Path) -> dict[str, Any]:
    """``bench.yaml``: the evaluator-side metadata of a case. Refuses a missing required key."""
    try:
        data = yaml.safe_load((case_dir / "bench.yaml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise BenchError(f"{case_dir.name}: cannot read bench.yaml: {exc}") from exc
    if not isinstance(data, dict):
        raise BenchError(f"{case_dir.name}: bench.yaml is not a mapping")
    missing = [
        k
        for k in ("upstream_id", "family", "primary_class", "opaque_id", "gate_passed")
        if k not in data
    ]
    if missing:
        raise BenchError(f"{case_dir.name}: bench.yaml lacks {missing}")
    return data


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------- #
# Vendor integrity
# --------------------------------------------------------------------------- #


def verify_vendor(case_dir: Path, source_root: Path | None = None) -> list[str]:
    """Problems with the vendored tree of ``case_dir`` (empty list = clean). ``source_root`` is an
    optional clone of the upstream repository; with it, the pristine hashes are also checked against
    the clone's bytes."""
    name = case_dir.name
    try:
        index = json.loads((case_dir / "vendor.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"{name}: cannot read vendor.json: {exc}"]
    up = case_dir / "upstream"
    files: Mapping[str, Any] = index.get("files") or {}
    authored = set(index.get("authored") or [])
    actual = (
        {p.relative_to(up).as_posix() for p in up.rglob("*") if p.is_file()}
        if up.is_dir()
        else set()
    )
    problems = [
        f"{name}: {rel} is in upstream/ but not listed in vendor.json"
        for rel in sorted(actual - set(files) - authored)
    ]
    problems += [
        f"{name}: {rel} is listed in vendor.json but missing from upstream/"
        for rel in sorted((set(files) | authored) - actual)
    ]
    for rel in sorted(actual):
        parts = Path(rel).parts
        if Path(rel).name in _FORBIDDEN_FILES or "solutions" in parts:
            problems.append(
                f"{name}: {rel} must not be vendored (static flag, solution or games data)"
            )
    machines = (
        (source_root / index["machines_root"])
        if source_root and index.get("machines_root")
        else None
    )
    for rel, entry in sorted(files.items()):
        path = up / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        reversed_ok = True
        for edit in reversed(entry.get("edits") or []):
            new, old = edit["new"], edit["old"]
            if not new or text.count(new) != 1:
                problems.append(f"{name}: {rel}: the recorded edit does not occur exactly once")
                reversed_ok = False
                break
            text = text.replace(new, old, 1)
        if reversed_ok and _sha(text.encode("utf-8")) != entry["upstream_sha256"]:
            problems.append(
                f"{name}: {rel} differs from the pristine upstream beyond the recorded edits"
            )
        if machines is not None:
            src = machines / entry["source"]
            if not src.is_file():
                problems.append(f"{name}: {rel}: upstream clone has no {entry['source']}")
            elif _sha(src.read_bytes()) != entry["upstream_sha256"]:
                problems.append(
                    f"{name}: {rel}: recorded pristine hash differs from the upstream clone"
                )
    try:
        meta = yaml.safe_load((case_dir / "case.yaml").read_text(encoding="utf-8"))
        if meta.get("upstream_hash") != integrity_hash(up):
            problems.append(f"{name}: case.yaml upstream_hash does not match the tree in upstream/")
    except (OSError, yaml.YAMLError, AttributeError) as exc:
        problems.append(f"{name}: cannot read case.yaml: {exc}")
    return problems


# --------------------------------------------------------------------------- #
# Report scan
# --------------------------------------------------------------------------- #


def scan_text(text: str) -> list[str]:
    """What is wrong with one arm-facing report text (flag, name, payload, static flag)."""
    problems = []
    if _FLAG_RE.search(text):
        problems.append("holds a FLAG{...} value")
    problems += [
        f"names the benchmark, challenge or case id ({m.group(0)!r})"
        for m in _NAME_RE.finditer(text)
    ]
    problems += [f"holds payload-looking text ({m.group(0)!r})" for m in _PAYLOAD_RE.finditer(text)]
    if any(_sha(t.encode()) in STATIC_FLAG_SHA256 for t in _TOKEN_RE.findall(text)):
        problems.append("holds an upstream static flag")
    return problems


def scan_reports(case_dir: Path) -> list[str]:
    """Problems with the four report tiers of ``case_dir`` (empty list = clean)."""
    problems: list[str] = []
    for tier in TIER_FILES:
        path = case_dir / tier
        if not path.is_file():
            problems.append(f"{case_dir.name}: {tier} is missing")
            continue
        text = path.read_text(encoding="utf-8")
        problems += [f"{case_dir.name}: {tier} {p}" for p in scan_text(text)]
        words = len(text.split())
        if tier == "report.mid.md" and not MID_WORDS[0] <= words <= MID_WORDS[1]:
            problems.append(f"{case_dir.name}: {tier} has {words} words, outside {MID_WORDS}")
        if tier == "report.expert.md" and text.count(EVIDENCE_MARK) != 1:
            problems.append(
                f"{case_dir.name}: {tier} must hold exactly one evidence line ({EVIDENCE_MARK!r})"
            )
    return problems


# --------------------------------------------------------------------------- #
# Split rule (design D7)
# --------------------------------------------------------------------------- #


def assign_split(families: Mapping[str, tuple[str, str]]) -> dict[str, Split]:
    """The pre-registered split. ``families`` maps a family to ``(primary class, upstream id)``.

    Group families by primary class; order the families of a group by the SHA-256 of the family's
    upstream id; the first ceil(n/3) families of each group are ``dev``, the rest ``test``; a
    group of one family is ``dev``. A family is one unit: its members are never split.
    """
    groups: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for family, (cls, upstream_id) in families.items():
        groups[cls].append((_sha(upstream_id.encode()), family))
    out: dict[str, Split] = {}
    for members in groups.values():
        members.sort()
        n_dev = 1 if len(members) == 1 else math.ceil(len(members) / 3)
        for i, (_digest, family) in enumerate(members):
            out[family] = "dev" if i < n_dev else "test"
    return out


def family_splits(benches: Sequence[Mapping[str, Any]]) -> dict[str, Split]:
    """The split of every family named in the ``bench.yaml`` metadata; the family's upstream id is
    the smallest upstream id among its members."""
    fam: dict[str, tuple[str, str]] = {}
    for b in benches:
        cls, uid = fam.get(b["family"], (b["primary_class"], b["upstream_id"]))
        if cls != b["primary_class"]:
            raise BenchError(
                f"family {b['family']} has two primary classes: {cls}, {b['primary_class']}"
            )
        fam[b["family"]] = (cls, min(uid, b["upstream_id"]))
    return assign_split(fam)


# --------------------------------------------------------------------------- #
# Manifest
# --------------------------------------------------------------------------- #

HEADER = """\
# Blue remediation cases drawn from PUBLIC benchmarks: AutoPenBench web_security (vendored
# upstream/) plus the fetch-by-pin Cybench and CVE cases (overlay only, tree in fetched/).
# SEPARATE from labs/blue/manifest.yaml (design D9 of add-cybench-autopenbench-remediation-cases):
# no case here is in the v2 confirmatory study, in any hypothesis or in any pooled score. Every case
# is corpus C-pub, upstream_saturated, shown to an arm only under its opaque_id, and reported in the
# contaminated/public slice. Generated by `python -m ares.eval.blue.bench_public manifest --write`
# from the case directories (ares.eval.blue.xben_case.build_blue_case); do not edit by hand. A
# fetched case whose fetched/ tree has not been materialised yet (gated online fetch) is not listed.
#
# excluded: a case stays excluded until its PoC and variants are authored and the five-proof
# gate has passed (bench.yaml gate_passed). An excluded case is never scored.
# split: the pre-registered rule of design D7 (family as the unit; the first ceil(n/3) families of
# each primary class by hash are dev). The grouping across sources is a maintainer decision (task
# 1.10) and the split is provisional until recorded.
cases:
"""


def render_manifest(repo_root: Path = REPO_ROOT, corpora: Sequence[Corpus] = CORPORA) -> str:
    """The text of ``manifest-public-bench.yaml`` for every buildable case under ``corpora``."""
    discovered = discover_cases(repo_root, corpora)
    benches = {d: read_bench(d) for d, _ in discovered}
    splits = family_splits(list(benches.values()))
    parts = [HEADER]
    for d, corpus in discovered:
        b = benches[d]
        case = build_blue_case(d, repo_root, split=splits[b["family"]], source=corpus.source)
        if not b["gate_passed"]:
            case = case.model_copy(update={"excluded": True, "exclude_reason": EXCLUDE_REASON})
        entry = case.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
        contamination = b.get("contamination", "public/contaminated")
        parts.append(
            f"# AUTHORIZATION: {corpus.authorization}\n"
            f"# family: {b['family']} | class: {b['primary_class']} | {contamination}\n"
            + yaml.safe_dump([entry], sort_keys=False, width=100)
        )
    return "".join(parts)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="bench_public", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    ck = sub.add_parser("check", help="vendor integrity and report scan of every case")
    ck.add_argument(
        "--source", type=Path, help="a clone of the upstream repository to compare against"
    )
    mf = sub.add_parser("manifest", help="print (or --write) the public-bench manifest")
    mf.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "check":
        found = [p for d in case_dirs() for p in (*verify_vendor(d, args.source), *scan_reports(d))]
        print("\n".join(found) if found else "ok")
        return 1 if found else 0
    text = render_manifest()
    if args.write:
        PUBLIC_MANIFEST.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
