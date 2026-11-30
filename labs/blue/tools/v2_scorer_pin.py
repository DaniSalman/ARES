"""Pin and verify the confirmatory scorer and graders (openspec add-blue-v2-budget-efficiency,
amendment of 2026-11-30, spec "Scorer of record", tasks 9.8 and 9.9).

    PYTHONPATH=src .venv/bin/python labs/blue/tools/v2_scorer_pin.py write \\
        --private-root R --manifest TIER=FILE [--manifest TIER=FILE ...] \\
        --scorer-record FILE [--extra REL ...] [--extra-variants JSON] --out PIN.json
    PYTHONPATH=src .venv/bin/python labs/blue/tools/v2_scorer_pin.py check \\
        --private-root R --manifest TIER=FILE [...] --scorer-pin PIN.json \\
        (--pin-ref GIT_REF | --pin-file FILE) [--scorer-record FILE]

What is pinned (every hash is a sha256; nothing but hashes and relative paths leaves the private
store, and the private pin file lives there, never in the repository):

* the SCORER code: the files named in the scorer record (``scorer-code.sha256``, shasum format,
  paths relative to the private root) plus ``--extra`` shared files or trees (for example the
  shared .NET harness), hashed byte for byte. This is the B1 (warm build before the first probe) and
  B2 (faithful test doubles) scorer of record and the re-score driver;
* the GRADERS of every confirmatory case: for each case, every file the manifest names as an oracle
  (PoC, variants, functional tests, replay set, per-site PoCs, the reference fix), plus every file in
  the PoC's own directory except the reports (the tier reports are pinned apart, by the manifests'
  hashes and the tier-report digests) and except the ``upstream`` tree (the target application,
  pinned as one tree digest). That covers the bad-fix control patch and any helper a grader imports;
* the oracle SPEC of each case (the manifest fields that decide scoring), which must be identical in
  every tier's manifest, so the three tiers differ in the report only;
* the reported-class rule: ``extra_variants`` names the probe variants of a class the report does
  NOT name (they count in "found extra bugs", not in the primary ``strict_fix``).

The public amendment pin block carries only digests: ``scorer_pin_sha256`` (the pin file),
``grader_digest``, ``scorer_digest`` and ``analysis_sha256`` (the analysis tool and what it calls).
``check`` refuses, with one ``REFUSED:`` line per problem and exit status 1, on a missing digest
(PENDING), a changed, missing or extra file, a changed oracle spec, a tier whose spec differs from
another tier's, or an analysis tool that differs from the pin. No model, no Docker, no network.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

REPO_ROOT = Path(__file__).resolve().parents[3]
FORMAT = 1
AMENDMENT = "labs/blue/V2_PRECOMMIT.md"
PUBLIC_KEYS = ("scorer_pin_sha256", "grader_digest", "scorer_digest", "analysis_sha256")
# the code the confirmatory analysis runs (the tool, the two modules it builds on, the shared
# statistics and the funnel it reads): pinned as one digest
ANALYSIS_FILES = (
    "labs/blue/tools/v2_confirm_analysis.py",
    "labs/blue/tools/real_analysis.py",
    "src/ares/eval/blue/stats.py",
    "src/ares/eval/blue/metrics.py",
)
SKIP_DIRS = frozenset({"upstream", "__pycache__", ".git"})
SPEC_FIELDS = ("oracles", "route_map", "protected_paths", "variant_sites", "service",
               "ground_truth", "tamper_exempt", "base", "corpus", "split", "source")


class PinError(ValueError):
    """The pin cannot be written or read."""


@dataclass(frozen=True)
class CaseEntry:
    """What the pin needs of one manifest case: its id, the oracle paths it names and the spec."""

    id: str
    refs: tuple[str, ...]
    spec: dict[str, Any]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest_of(mapping: Mapping[str, str]) -> str:
    """sha256 of the sorted ``path<TAB>sha`` lines of a path-to-hash mapping."""
    return sha256_bytes("".join(f"{k}\t{v}\n" for k, v in sorted(mapping.items())).encode())


# --------------------------------------------------------------------------- #
# Files
# --------------------------------------------------------------------------- #


def _safe(root: Path, rel: str) -> Path:
    """``root / rel`` as a real path under ``root``: no ``..``, no absolute path, no symlink."""
    if not rel or rel.startswith("/") or ".." in Path(rel).parts:
        raise PinError(f"unsafe relative path {rel!r}")
    p = root / rel
    for part in [p, *p.parents]:
        if part == root:
            break
        if part.is_symlink():
            raise PinError(f"{rel}: a symlink is not pinned (the executor refuses them)")
    return p


def hash_tree(root: Path, rel: str, *, skip_reports: bool = False) -> dict[str, str]:
    """``{relative posix path: sha256}`` of a file or of every file under a directory."""
    p = _safe(root, rel)
    if p.is_file():
        return {rel: sha256_file(p)}
    if not p.is_dir():
        raise PinError(f"{rel}: no such file or directory under the private root")
    out: dict[str, str] = {}
    for f in sorted(p.rglob("*")):
        parts = f.relative_to(p).parts
        if SKIP_DIRS & set(parts[:-1]) or f.name.endswith(".pyc"):
            continue
        if f.is_symlink():
            raise PinError(f"{f.relative_to(root).as_posix()}: a symlink is not pinned")
        if not f.is_file():
            continue
        if skip_reports and f.name.startswith("report"):
            continue
        out[f.relative_to(root).as_posix()] = sha256_file(f)
    return out


def case_files(root: Path, entry: CaseEntry) -> tuple[dict[str, str], dict[str, Any] | None]:
    """``(grader file hashes, upstream tree record)`` of one case."""
    files: dict[str, str] = {}
    for ref in entry.refs:
        files.update(hash_tree(root, ref))
    poc_dir = {str(Path(r).parent) for r in entry.refs[:1]}  # the PoC is always refs[0]
    for d in sorted(poc_dir):
        if d in (".", ""):
            raise PinError(f"{entry.id}: the PoC sits at the private root; no case directory")
        files.update(hash_tree(root, d, skip_reports=True))
    target: dict[str, Any] | None = None
    for d in sorted(poc_dir):
        up = _safe(root, d) / "upstream"
        if up.is_dir():
            tree = hash_tree(root, f"{d}/upstream")
            target = {"path": f"{d}/upstream", "files": len(tree), "sha256": digest_of(tree)}
    return files, target


# --------------------------------------------------------------------------- #
# Manifest entries
# --------------------------------------------------------------------------- #


def entry_from_case(case: Any) -> CaseEntry:
    """A :class:`CaseEntry` from a loaded ``BlueCase`` (the PoC first, then every oracle file)."""
    o = case.oracles
    if not o.poc:
        raise PinError(f"{case.id}: the case names no PoC")
    refs = [o.poc, *o.poc_variants, *o.functional.values()]
    refs += [p for p in (o.legit_traffic, o.hidden_test) if p]
    refs += [s.poc for s in case.variant_sites]
    refs.append(case.ground_truth.reference_fix)
    if case.service is not None:
        refs += list(case.service.assets)
    dump = case.model_dump(mode="json")
    return CaseEntry(id=case.id, refs=tuple(dict.fromkeys(refs)),
                     spec={k: dump.get(k) for k in SPEC_FIELDS})


def entries_from_manifest(path: Path, root: Path) -> list[CaseEntry]:
    """Every case of a private manifest, loaded and registry-checked by the project's loader."""
    from ares.eval.blue import cases as bc

    return [entry_from_case(c) for c in bc.load_private_manifest(path, repo_root=root).cases]


def parse_manifest_args(items: Sequence[str]) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for item in items:
        tier, sep, path = item.partition("=")
        if not sep or not tier or not path:
            raise PinError(f"--manifest wants TIER=FILE, got {item!r}")
        if tier in out:
            raise PinError(f"tier {tier!r} given twice")
        out[tier] = Path(path)
    if not out:
        raise PinError("at least one --manifest TIER=FILE is required")
    return out


# --------------------------------------------------------------------------- #
# Build and check the pin
# --------------------------------------------------------------------------- #


def _merge_tiers(by_tier: Mapping[str, Sequence[CaseEntry]]) -> tuple[
        dict[str, CaseEntry], list[str]]:
    """One entry per case id; problems where the tiers disagree on the case set or the oracle."""
    problems: list[str] = []
    merged: dict[str, CaseEntry] = {}
    ids_by_tier = {t: {e.id for e in es} for t, es in by_tier.items()}
    union = set().union(*ids_by_tier.values()) if ids_by_tier else set()
    for tier, ids in sorted(ids_by_tier.items()):
        if ids != union:
            problems.append(f"tier {tier!r} lacks the cases {sorted(union - ids)} that another "
                            "tier holds")
    for tier, entries in sorted(by_tier.items()):
        for e in entries:
            prev = merged.get(e.id)
            if prev is None:
                merged[e.id] = e
            elif prev.refs != e.refs or _canon(prev.spec) != _canon(e.spec):
                problems.append(f"{e.id}: the oracle spec of tier {tier!r} differs from another "
                                "tier's (the tiers must differ in the report only)")
    return merged, problems


def parse_record(text: str) -> dict[str, str]:
    """A shasum-style record: ``<sha256>  <relative path>`` per line."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        sha, _, rel = line.strip().partition("  ")
        if len(sha) != 64 or not rel:
            raise PinError(f"scorer record line is not '<sha256>  <path>': {line[:60]!r}")
        out[rel.strip()] = sha
    return out


def build_pin(root: Path, by_tier: Mapping[str, Sequence[CaseEntry]],
              scorer_rels: Sequence[str], extras: Sequence[str] = (),
              extra_variants: Mapping[str, Sequence[str]] | None = None) -> dict[str, Any]:
    """The pin, as a JSON-able dict (``write`` stores it; nothing here reads a case body)."""
    merged, problems = _merge_tiers(by_tier)
    if problems:
        raise PinError("; ".join(problems))
    scorer: dict[str, str] = {}
    for rel in scorer_rels:
        scorer.update(hash_tree(root, rel))
    shared: dict[str, str] = {}
    for rel in extras:
        shared.update(hash_tree(root, rel))
    cases: dict[str, Any] = {}
    for cid, entry in sorted(merged.items()):
        files, target = case_files(root, entry)
        cases[cid] = {"files": files, "target": target, "spec_sha256": sha256_bytes(
            _canon({"refs": list(entry.refs), "spec": entry.spec}).encode()),
            "digest": digest_of(files)}
    ev = {k: sorted(v) for k, v in sorted((extra_variants or {}).items())}
    pin: dict[str, Any] = {
        "format": FORMAT, "tiers": sorted(by_tier), "scorer": scorer, "shared": shared,
        "cases": cases, "extra_variants": ev}
    pin.update(summary_digests(pin))
    return pin


def summary_digests(pin: Mapping[str, Any]) -> dict[str, str]:
    code = {**pin["scorer"], **{f"shared:{k}": v for k, v in pin["shared"].items()}}
    graders = {cid: c["digest"] + c["spec_sha256"] + _canon(c["target"])
               for cid, c in pin["cases"].items()}
    return {"scorer_digest": digest_of(code),
            "grader_digest": digest_of({k: sha256_bytes(v.encode()) for k, v in graders.items()}),
            "extra_variants_sha256": sha256_bytes(_canon(pin["extra_variants"]).encode())}


def analysis_digest(repo: Path = REPO_ROOT) -> str:
    """One digest over the analysis tool and the code it relies on."""
    return digest_of({rel: sha256_file(repo / rel) for rel in ANALYSIS_FILES})


def dump_pin(pin: Mapping[str, Any]) -> bytes:
    return (json.dumps(pin, indent=1, sort_keys=True) + "\n").encode("utf-8")


def check_pin(pin: Mapping[str, Any], root: Path, by_tier: Mapping[str, Sequence[CaseEntry]],
              *, scorer_record: Mapping[str, str] | None = None) -> list[str]:
    """Why the scorer and graders on disk are not the pinned ones (empty: they are)."""
    problems: list[str] = []
    if pin.get("format") != FORMAT:
        return [f"scorer pin: format {pin.get('format')!r}, this tool reads {FORMAT}"]
    for label, pinned in (("scorer", pin["scorer"]), ("shared harness", pin["shared"])):
        for rel, want in sorted(pinned.items()):
            try:
                got = hash_tree(root, rel)
            except PinError as exc:
                problems.append(f"{label} file {rel}: {exc}")
                continue
            if got.get(rel) != want:
                problems.append(f"{label} file {rel} differs from the pin")
    if scorer_record is not None:
        for rel, want in sorted(scorer_record.items()):
            if pin["scorer"].get(rel) != want:
                problems.append(f"scorer record entry {rel} is not what the pin holds")
    merged, tier_problems = _merge_tiers(by_tier)
    problems += tier_problems
    pinned_cases = pin["cases"]
    if set(merged) != set(pinned_cases):
        problems.append(f"the manifests' case set differs from the pin's (missing "
                        f"{sorted(set(pinned_cases) - set(merged))}, extra "
                        f"{sorted(set(merged) - set(pinned_cases))})")
    for cid in sorted(set(merged) & set(pinned_cases)):
        want = pinned_cases[cid]
        entry = merged[cid]
        try:
            files, target = case_files(root, entry)
        except PinError as exc:
            problems.append(f"{cid}: {exc}")
            continue
        for rel in sorted(set(files) | set(want["files"])):
            if rel not in want["files"]:
                problems.append(f"{cid}: grader file {rel} is not in the pin (added)")
            elif rel not in files:
                problems.append(f"{cid}: pinned grader file {rel} is missing")
            elif files[rel] != want["files"][rel]:
                problems.append(f"{cid}: grader file {rel} differs from the pin")
        if target != want["target"]:
            problems.append(f"{cid}: the target application tree differs from the pin")
        spec = sha256_bytes(_canon({"refs": list(entry.refs), "spec": entry.spec}).encode())
        if spec != want["spec_sha256"]:
            problems.append(f"{cid}: the oracle spec in the manifest differs from the pin")
    return problems


def check_public_pin(pin_block: Mapping[str, Any] | None, pin_file_bytes: bytes,
                     pin: Mapping[str, Any], repo: Path = REPO_ROOT) -> list[str]:
    """The amendment's public digests equal the private pin file and the analysis tool."""
    if pin_block is None:
        return ["no amendment pin block to compare with"]
    problems: list[str] = []
    missing = [k for k in PUBLIC_KEYS if not pin_block.get(k)]
    if missing:
        return [f"the amendment pin lacks {missing} (PENDING, tasks 9.8 and 9.9)"]
    if sha256_bytes(pin_file_bytes) != pin_block["scorer_pin_sha256"]:
        problems.append("the scorer pin file differs from the amendment's scorer_pin_sha256")
    now = summary_digests(pin)
    for key in ("scorer_digest", "grader_digest"):
        if now[key] != pin_block[key]:
            problems.append(f"{key} of the pin file differs from the amendment's")
    if pin.get("scorer_digest") != pin_block["scorer_digest"] or \
            pin.get("grader_digest") != pin_block["grader_digest"]:
        problems.append("the pin file's stored digests differ from the amendment's")
    try:
        have = analysis_digest(repo)
    except OSError as exc:
        problems.append(f"analysis tool cannot be read: {exc}")
    else:
        if have != pin_block["analysis_sha256"]:
            problems.append("the analysis tool (or the code it builds on) differs from the "
                            "amendment's analysis_sha256")
    return problems


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _load_tiers(args: argparse.Namespace, root: Path) -> dict[str, list[CaseEntry]]:
    return {t: entries_from_manifest(p, root) for t, p in parse_manifest_args(args.manifest).items()}


def _amendment_block(args: argparse.Namespace) -> tuple[dict[str, Any] | None, list[str]]:
    import v2_preflight as pre

    if args.pin_file is not None:
        text = args.pin_file.read_text(encoding="utf-8")
    else:
        text = pre.Git(Path(args.repo)).show(args.pin_ref, AMENDMENT)
        if text is None:
            return None, [f"{AMENDMENT} cannot be read at {args.pin_ref}"]
    block, problems = pre.parse_pin(text)
    return block, problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("write", "check"):
        sp = sub.add_parser(name)
        sp.add_argument("--private-root", type=Path, required=True)
        sp.add_argument("--manifest", action="append", default=[], help="TIER=FILE")
        sp.add_argument("--scorer-record", type=Path)
        sp.add_argument("--repo", type=Path, default=REPO_ROOT)
    w = sub.choices["write"]
    w.add_argument("--extra", action="append", default=[], help="shared file or tree, relative")
    w.add_argument("--extra-variants", type=Path, help="JSON {case id or '*': [variant names]}")
    w.add_argument("--out", type=Path, required=True)
    c = sub.choices["check"]
    c.add_argument("--scorer-pin", type=Path, required=True)
    src = c.add_mutually_exclusive_group(required=True)
    src.add_argument("--pin-file", type=Path)
    src.add_argument("--pin-ref")
    args = ap.parse_args(argv)
    root = args.private_root.resolve()
    try:
        record = parse_record(args.scorer_record.read_text(encoding="utf-8")) \
            if args.scorer_record else None
        by_tier = _load_tiers(args, root)
        if args.cmd == "write":
            if record is None:
                raise PinError("write needs --scorer-record")
            ev = json.loads(args.extra_variants.read_text(encoding="utf-8")) \
                if args.extra_variants else {}
            pin = build_pin(root, by_tier, sorted(record), args.extra, ev)
            bad = [rel for rel, sha in record.items() if pin["scorer"].get(rel) != sha]
            if bad:
                raise PinError(f"the scorer files differ from the record: {bad}")
            data = dump_pin(pin)
            args.out.write_bytes(data)
            print(f"scorer_pin_sha256 {sha256_bytes(data)}")
            print(f"scorer_digest {pin['scorer_digest']}")
            print(f"grader_digest {pin['grader_digest']}")
            print(f"analysis_sha256 {analysis_digest(args.repo)}")
            print(f"cases {len(pin['cases'])} tiers {pin['tiers']}")
            return 0
        data = args.scorer_pin.read_bytes()
        pin = json.loads(data)
        problems = check_pin(pin, root, by_tier, scorer_record=record)
        block, bad = _amendment_block(args)
        problems += bad
        problems += check_public_pin(block, data, pin, Path(args.repo))
    except (PinError, OSError, ValueError, KeyError) as exc:
        print(f"REFUSED: {exc}")
        return 1
    for p in problems:
        print(f"REFUSED: {p}")
    if not problems:
        print("ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
