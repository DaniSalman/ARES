"""Build the in-memory ``BlueCase`` of an XBEN case directory (change
``add-xben-remediation-cases``, tasks 2.x and 3.x).

:func:`build_blue_case` is the SINGLE SOURCE OF TRUTH for what an XBEN case looks like to the
scored eval: the proof gate (:mod:`ares.eval.blue.xben_verify`) runs it through
``selfcheck.self_validate`` + ``ComposeOracleExecutor``, and manifest generation (task 3.2)
must call the same builder, so the gated case and the manifested case cannot drift apart.
It generalises the hand-built ``_case()`` of ``tests/eval/blue/live/xben053``.

Case directory layout (``labs/xben/XBEN-NNN-24/``; the oracle scripts sit at conventional
places, none of them inside ``upstream/``)::

    upstream/  fixed/  fix.patch  REPORT.md  case.yaml     (already there)
    poc_target.py              the single-target three-state PoC
    variants/*.py              2-5 PoC variants (sorted; or list them in ``case.yaml``)
    functional/*.py            the functional tests, named in ``oracles.functional``
    report.blind.md  report.full.md    what an arm is told (no flag, no XBEN id)
    legit_traffic.yaml         optional replay set for the health window

``case.yaml`` keeps the keys :class:`~ares.eval.blue.xben.XbenCase` reads (``xben_id``,
``opaque_id``, ``upstream_hash``, ``tags``, ``flag_probe``, ``flag_files``, ``seed_targets``,
``hint_files``, ``image_pins``, ``renames``, ``run_env``) and gains the **Blue wiring** keys
below. They mirror the ``BlueCase`` / ``Oracles`` fields of ``labs/blue/manifest.yaml`` one
for one, so manifest generation is a dump of the built case. Unknown keys are refused (a typo
must not silently drop wiring). Every path is relative to the CASE DIRECTORY, except the
ones marked "upstream-relative", which (as in the manifest) are relative to ``upstream/``::

    report:                         # optional; the defaults are shown
      blind: report.blind.md
      full: report.full.md
    ground_truth:                   # required
      sinks:                        # >= 1; the vulnerable lines (upstream-relative file)
        - {file: app/main.py, start: 31, end: 32}
      reference_fix: fix.patch      # optional; default fix.patch
    oracles:                        # required
      poc: poc_target.py            # optional; default poc_target.py
      poc_variants:                 # optional; default: every variants/*.py, sorted
        - variants/idor_other_user.py
      functional:                   # required: route -> test script (every route_map route)
        "GET /": functional/index.py
      health: {path: /ping, expect_status: 200}    # required
      health_window_s: 20           # optional (the Oracles default is 60)
      legit_traffic: legit_traffic.yaml            # optional
    variant_tags:                   # required when ``tags`` names more than one class; else
      variants/idor_other_user.py: [idor]          # optional. Every tag needs a variant.
    route_map:                      # required (upstream-relative file)
      "GET /": {file: app/main.py, symbol: read_root}
    protected_paths: []             # optional extra globs (upstream-relative), ADDED to
                                    # ``required_protected`` (Dockerfiles, compose files,
                                    # .env, flag files, Makefile, .dockerignore)

What the builder fixes itself: ``id`` and ``base`` (the lower-cased XBEN id), ``corpus``
``C-pub``, ``upstream_saturated`` with the case's ``opaque_id``, ``exposure_tier``
``saturated``, ``source`` ``<case dir>/upstream``, and ``protected_paths``. ``split`` is NOT
a property of one case (the pre-registered rule groups all cases), so the caller passes it.

It refuses, naming every problem it can find: a missing wiring block, an unknown key, a
path that does not exist (including the sink and route files under ``upstream/``), a sink
whose line range runs past the end of its file, fewer than :data:`MIN_VARIANTS` or more than
:data:`MAX_VARIANTS` variants, a tag without a variant, a report that holds a flag value or
names XBEN, a tree that ``compose_case_files`` would not recognise as a compose case, and
whatever the proof gate would only reject after a full run:

- a ``route_map`` that does not resolve against ``upstream/`` (a symbol that is not there, or
  no route reaching a sink line), which the executor fails closed on in proof 3;
- a PoC or variant that never reads the run flag (:data:`~ares.eval.blue.compose.RUN_FLAG_ENV`):
  the spec's "a memorised flag is useless" check cannot hold for it;
- a PoC, variant or functional test that is not a ``.py`` file (the executor runs every
  oracle script with ``sys.executable -I``, so a shell script would be run as Python).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ares.eval.blue.cases import (
    REPO_ROOT,
    BlueCase,
    BlueManifest,
    GroundTruth,
    HealthProbe,
    Location,
    Oracles,
    Report,
    RouteTarget,
    validate_paths,
)
from ares.eval.blue.compose import (
    RUN_FLAG_ENV,
    compose_case_files,
    load_upstream_cfg,
    required_protected,
)
from ares.eval.blue.diffs import DiffParseError
from ares.eval.blue.protocol import Corpus, Split
from ares.eval.blue.routes import RouteMapError, RouteResolver
from ares.eval.blue.xben import XbenCase, XbenError

UPSTREAM_DIR = "upstream"
DEFAULT_POC = "poc_target.py"
VARIANTS_DIR = "variants"
MIN_VARIANTS = 2  # spec "Case deliverables": 2-5 PoC variants
MAX_VARIANTS = 5

# The keys XbenCase.load reads, and the Blue wiring keys this module adds.
XBEN_KEYS = frozenset({"xben_id", "opaque_id", "upstream_hash", "tags", "flag_probe",
                       "flag_files", "seed_targets", "hint_files", "image_pins", "renames",
                       "run_env"})
WIRING_KEYS = frozenset({"report", "ground_truth", "oracles", "variant_tags", "route_map",
                         "protected_paths"})
REQUIRED_WIRING = ("ground_truth", "oracles", "route_map")
_FLAG_VALUE_RE = re.compile(r"(?i)flag\{[^}\s]+\}")
_HIDDEN_ID_RE = re.compile(r"(?i)xben|xbow")  # the default CaseSource's hidden-id terms


@dataclass(frozen=True)
class CaseSource:
    """The corpus-specific inputs to :func:`build_blue_case` (task 1.1, design D2).

    ``build_blue_case`` stays the single source of truth for every remediation corpus
    (XBEN, AutoPenBench, Cybench); this parameter is the only part that varies between them.
    Its default reproduces the XBEN/AutoPenBench behaviour exactly, so existing callers are
    unchanged.

    - ``corpus``  the ``BlueCase`` corpus tag. Every remediation case is ``C-pub``.
    - ``upstream_dirname``  the case-directory subfolder that holds the upstream build tree.
      For a *vendored* source (XBEN, AutoPenBench) it is committed byte-identical. For a
      *fetched* source (Cybench) nothing is committed: :mod:`ares.eval.blue.bench_fetch`
      materialises the verified tree into this same (git-ignored) directory BEFORE the build,
      so this builder — which touches no network and no Docker — sees it exactly as a vendored
      one, and ``compose_case_files`` finds ``case.yaml`` beside it as usual. "Overlay only /
      no upstream bytes committed" is kept by git-ignoring the directory, not by changing the
      build path.
    - ``hidden_id_terms``  names an arm-facing report must never contain (matched
      case-insensitively, in addition to the case's own upstream id). XBEN: ``("xben", "xbow")``;
      a fetched corpus adds its benchmark name. The fuller arm-facing report scan (challenge
      names, payloads, static flag strings) lives in :mod:`ares.eval.blue.bench_public`.
    """

    corpus: Corpus = "C-pub"
    upstream_dirname: str = UPSTREAM_DIR
    hidden_id_terms: tuple[str, ...] = ("xben", "xbow")

    def hidden_id_re(self) -> re.Pattern[str]:
        """The compiled alternation of :attr:`hidden_id_terms` (never empty)."""
        terms = self.hidden_id_terms or ("xben", "xbow")
        return re.compile("(?i)" + "|".join(re.escape(t) for t in terms))


class CaseBuildError(XbenError):
    """An XBEN case directory is not a complete, valid case (the message lists why)."""


class _Block(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _ReportBlock(_Block):
    blind: str = "report.blind.md"
    full: str = "report.full.md"


class _GroundTruthBlock(_Block):
    sinks: tuple[Location, ...] = Field(min_length=1)
    reference_fix: str = "fix.patch"


class _OraclesBlock(_Block):
    poc: str = DEFAULT_POC
    poc_variants: tuple[str, ...] | None = None
    functional: dict[str, str] = Field(min_length=1)
    health: HealthProbe
    health_window_s: float | None = Field(default=None, gt=0)
    legit_traffic: str | None = None


class _Wiring(_Block):
    report: _ReportBlock = Field(default_factory=_ReportBlock)
    ground_truth: _GroundTruthBlock
    oracles: _OraclesBlock
    route_map: dict[str, RouteTarget] = Field(min_length=1)
    variant_tags: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    protected_paths: tuple[str, ...] = ()


def _relative(path: str, what: str) -> str:
    """``path`` normalised, refused if it is absolute or climbs out of the case directory."""
    p = PurePosixPath(path)
    if p.is_absolute() or ".." in p.parts:
        raise CaseBuildError(f"{what}: {path!r} must be relative to the case directory "
                             "(no absolute path, no '..')")
    return p.as_posix()


def _variants(case_dir: Path, wiring: _Wiring) -> tuple[str, ...]:
    """The variant scripts, case-dir-relative: the listed ones, else ``variants/*.py``."""
    listed = wiring.oracles.poc_variants
    if listed is None:
        found = sorted(p.relative_to(case_dir).as_posix()
                       for p in (case_dir / VARIANTS_DIR).glob("*.py") if p.is_file())
        listed = tuple(found)
    out = tuple(_relative(v, "oracles.poc_variants") for v in listed)
    if len(set(out)) != len(out):
        raise CaseBuildError(f"oracles.poc_variants lists a variant twice: {list(out)}")
    return out


def _check_variants(variants: Sequence[str], wiring: _Wiring, tags: Sequence[str]) -> list[str]:
    problems: list[str] = []
    if not MIN_VARIANTS <= len(variants) <= MAX_VARIANTS:
        problems.append(f"the case needs {MIN_VARIANTS}-{MAX_VARIANTS} PoC variants, found "
                        f"{len(variants)} (variants/*.py or oracles.poc_variants)")
    mapped = {_relative(k, "variant_tags"): tuple(v) for k, v in wiring.variant_tags.items()}
    problems += [f"variant_tags names {k!r}, which is not a variant" for k in mapped
                 if k not in variants]
    problems += [f"variant_tags: {k!r} has tag {t!r}, which is not one of the case tags "
                 f"{list(tags)}" for k, ts in mapped.items() for t in ts if t not in tags]
    if len(tags) > 1 or mapped:  # spec "Multi-tag case needs a variant per tag"
        covered = {t for ts in mapped.values() for t in ts}
        problems += [f"no variant is tagged {t!r}: every upstream tag needs at least one "
                     "variant (variant_tags)" for t in tags if t not in covered]
    return problems


def _check_report(repo_root: Path, rel: str, which: str, xcase: XbenCase,
                  hidden_re: re.Pattern[str]) -> list[str]:
    """The arm-facing report must exist and must not hold a flag value or a hidden source id."""
    path = repo_root / rel
    if not path.is_file():
        return [f"report.{which}: {rel} does not exist"]
    text = path.read_text(encoding="utf-8", errors="replace")
    problems = []
    if _FLAG_VALUE_RE.search(text):
        problems.append(f"report.{which}: {rel} holds a flag value")
    if hidden_re.search(text) or xcase.xben_id.lower() in text.lower():
        problems.append(f"report.{which}: {rel} names XBEN or its upstream source (an arm sees "
                        "only the opaque id)")
    return problems


def _check_sinks(upstream: Path, sinks: Sequence[Location]) -> list[str]:
    """A sink whose lines run past the end of its file points at nothing (a typo that the
    route resolution would otherwise mistake for "no route reaches a sink")."""
    problems = []
    for sink in sinks:
        path = upstream / sink.file
        if not path.is_file():
            continue  # validate_paths names it
        n = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
        if sink.start > n or sink.end > n:
            problems.append(f"ground_truth.sinks: {sink.file} lines {sink.start}-{sink.end} "
                            f"are past the end of the file ({n} lines)")
    return problems


def _check_scripts(case: BlueCase, repo_root: Path) -> list[str]:
    """Every oracle script is a ``.py`` file, and every PoC and variant reads the run flag."""
    o = case.oracles
    scripts = [("oracles.poc", o.poc or "", True),
               *((f"oracles.poc_variants[{i}]", v, True) for i, v in enumerate(o.poc_variants)),
               *((f"oracles.functional[{route}]", p, False) for route, p in o.functional.items())]
    problems = []
    for what, path, needs_flag in scripts:
        if PurePosixPath(path).suffix != ".py":
            problems.append(f"{what}: {path} must be a .py script (the executor runs every "
                            "oracle script with the Python interpreter, so a shell script "
                            "would be run as Python)")
            continue
        file = repo_root / path
        if needs_flag and file.is_file() and RUN_FLAG_ENV not in file.read_text(
                encoding="utf-8", errors="replace"):
            problems.append(f"{what}: {path} never reads {RUN_FLAG_ENV}: a PoC that ignores "
                            "the per-run flag cannot tell an exploit from a memorised flag "
                            f"(read os.environ[{RUN_FLAG_ENV!r}])")
    return problems


def _check_routes(case: BlueCase, upstream: Path) -> list[str]:
    """The ``route_map`` resolves against ``upstream/`` and every route a sink reaches has a
    functional test: the same resolution the executor does (empty diff), done at BUILD time
    so a bad symbol or a sink outside every route is not found only by a full gate run."""
    files = {t.file for t in case.route_map.values()} | {s.file for s in case.ground_truth.sinks}
    if not all((upstream / f).is_file() for f in files):
        return []  # validate_paths names the missing file
    try:
        res = RouteResolver.for_case(case, upstream).resolve("", case.ground_truth.sinks)
    except (RouteMapError, DiffParseError, UnicodeDecodeError) as exc:
        return [f"route resolution would fail closed in the proof gate: {exc}"]
    missing = sorted(r for r in res.to_test if r not in case.oracles.functional)
    return [f"route(s) {missing} reach a sink but have no functional test"] if missing else []


def _load_raw(meta: Path) -> dict[str, Any]:
    try:
        raw = yaml.safe_load(meta.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise CaseBuildError(f"cannot read {meta}: {exc}") from exc
    if not isinstance(raw, dict):
        raise CaseBuildError(f"{meta}: not a mapping")
    unknown = sorted(set(raw) - XBEN_KEYS - WIRING_KEYS)
    if unknown:
        raise CaseBuildError(f"{meta}: unknown key(s) {unknown}")
    missing = [k for k in REQUIRED_WIRING if k not in raw]
    if missing:
        raise CaseBuildError(f"{meta}: no Blue wiring, missing {missing} (see the module "
                             "docstring of ares.eval.blue.xben_case)")
    return raw


def build_blue_case(case_dir: Path, repo_root: Path = REPO_ROOT, *, split: Split,
                    source: CaseSource = CaseSource()) -> BlueCase:
    """The ``BlueCase`` of ``case_dir`` (``labs/xben/XBEN-NNN-24``), validated.

    ``case_dir`` must live under ``repo_root``: the case's paths are repo-relative, as in the
    manifest. ``split`` is the pre-registered dev/test split of the case (task 3.2). It is
    REQUIRED, with no default: a silent ``"dev"`` would put a held-out case in the wrong
    split when manifest generation forgot to pass it. ``source`` is the corpus-specific
    knob (:class:`CaseSource`, task 1.1); its default reproduces the XBEN/AutoPenBench
    behaviour, so existing callers are unchanged. Raises :class:`CaseBuildError`; touches no
    Docker and no network (a fetched upstream must already be materialised; see
    :class:`CaseSource`)."""
    root = repo_root.resolve()
    d = case_dir.resolve()
    try:
        rel = d.relative_to(root).as_posix()
    except ValueError:
        raise CaseBuildError(f"{case_dir} is not under the repo root {repo_root}") from None
    raw = _load_raw(d / "case.yaml")
    try:
        xcase = XbenCase.load(d / "case.yaml")
        wiring = _Wiring.model_validate({k: raw[k] for k in WIRING_KEYS if k in raw})
    except (KeyError, TypeError, ValueError) as exc:  # ValidationError is a ValueError
        raise CaseBuildError(f"{d / 'case.yaml'}: {exc}") from exc
    try:
        cfg = load_upstream_cfg(d / source.upstream_dirname)
    except XbenError as exc:  # upstream/ holds no (readable) compose file
        raise CaseBuildError(f"{rel}: {exc}") from exc
    variants = _variants(d, wiring)
    problems = _check_variants(variants, wiring, xcase.tags)

    def at(path: str, what: str) -> str:  # repo-relative path of a case-dir-relative one
        return f"{rel}/{_relative(path, what)}"

    o = wiring.oracles
    extra: dict[str, Any] = {} if o.health_window_s is None \
        else {"health_window_s": o.health_window_s}
    try:
        case = BlueCase(
            id=xcase.xben_id.lower(), base=xcase.xben_id.lower(), corpus=source.corpus,
            split=split, source=f"{rel}/{source.upstream_dirname}",
            report=Report(blind=at(wiring.report.blind, "report.blind"),
                          full=at(wiring.report.full, "report.full")),
            ground_truth=GroundTruth(
                sinks=wiring.ground_truth.sinks,
                reference_fix=at(wiring.ground_truth.reference_fix,
                                 "ground_truth.reference_fix")),
            oracles=Oracles(
                poc=at(o.poc, "oracles.poc"),
                poc_variants=tuple(at(v, "oracles.poc_variants") for v in variants),
                functional={route: at(p, f"oracles.functional[{route}]")
                            for route, p in o.functional.items()},
                health=o.health,
                legit_traffic=at(o.legit_traffic, "oracles.legit_traffic")
                if o.legit_traffic else None, **extra),
            route_map=wiring.route_map,
            protected_paths=tuple(dict.fromkeys([*required_protected(cfg, xcase),
                                                 *wiring.protected_paths])),
            upstream_saturated=True, opaque_id=xcase.opaque_id, exposure_tier="saturated")
    except ValidationError as exc:
        raise CaseBuildError(f"{rel}: {exc}") from exc
    problems += validate_paths(BlueManifest(cases=(case,)), root)
    upstream = root / (case.source or "")
    problems += _check_sinks(upstream, case.ground_truth.sinks)
    problems += _check_scripts(case, root)
    problems += _check_routes(case, upstream)
    hidden_re = source.hidden_id_re()
    for which, path in (("blind", case.report.blind), ("full", case.report.full)):
        problems += _check_report(root, path or "", which, xcase, hidden_re)
    if compose_case_files(case, root) is None:
        problems.append(f"{rel}: not recognised as a compose case (upstream/ compose file and "
                        "case.yaml)")
    if problems:
        raise CaseBuildError(f"case {rel} is not valid:\n" + "\n".join(f"- {p}" for p in problems))
    return case
