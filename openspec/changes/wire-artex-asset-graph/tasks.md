# Tasks

> Scope: this change only (see [proposal.md](proposal.md) / [design.md](design.md)). Gated by a
> new ADR (`proposed`); the PR stays **draft** until the ADR is `accepted`, a teammate reviews,
> and the end-to-end run has populated assets/anchors/coverage. Clean-room: no ARTEX source is
> copied; ARES stays MIT. Unit tests inject fake data (temp SQLite, fake model, fake confirmer —
> no network, no key) in the project's existing deterministic style. Scope enforcement
> (`GuardedRunner`/`ScopeGuard`) is NOT modified. Groups are ordered; each is ≤ ~half a day and
> independently verifiable.

## 1. Decision record (gates the rest)

- [x] 1.1 Write `docs/decisions/0016-artex-asset-graph-in-loop.md` (status `proposed`,
  deciders `[]` awaiting the team) capturing the two decisions with evaluated alternatives from
  [design.md](design.md): asset-extraction strategy (parse command vs observation vs structured
  tool contract) and coverage denominator (discovered-only vs seeded). Add the ADR-0016 row to
  `docs/DECISIONS.md`. Verify: `openspec validate wire-artex-asset-graph --strict` passes and the
  ADR renders with both decisions + alternatives.

## 2. Asset extractor (pure, independently tested)

- [x] 2.1 Add `src/ares/red/graph/asset_extract.py`: a pure `extract_assets(command, target,
  observation=None) -> list[AssetRegistration]` (a small typed record of `asset_type` + `attrs`)
  using only the stdlib (`urllib.parse`, `re`, `shlex`). Extracts every `http(s)://` URL from the
  command (falling back to `target`), derives method from `-X/--request` (default `GET`), and
  emits endpoint `(url, method)` + service + subdomain (host) + root_domain, normalized to the
  natural keys in `graph/identity.py`. Malformed input yields `[]`, never a bad record. Export it
  from `graph/__init__.py`. Verify `tests/test_asset_extract.py`: a plain `curl <url>` yields the
  endpoint+service+host+domain; `-X POST` sets method; a `for id in 1 2 3; curl .../$id` loop
  yields each endpoint; a non-URL/garbage command yields `[]`.

## 3. Coverage read helper (graph core)

- [x] 3.1 In `src/ares/red/graph/store.py` add a pure `Store.coverage(task_id) -> dict`:
  `{tested, total, by_type: {type: {tested, total}}}` where an asset is *tested* iff ≥1 fact is
  anchored to it (join `exploration_anchors`), counted over assets attributed to `task_id`.
  No internal scores. Verify `tests/test_graph_coverage.py`: with 3 assets and facts anchored to
  2, `coverage` reports tested=2/total=3 with the right `by_type`; with no assets it reports
  0/0 without error.

## 4. Wire asset discovery + anchoring into the live loop

- [x] 4.1 In `src/ares/red/sdk_engine.py` extend `_GraphRecorder.record_probe`: after the
  observed fact is recorded, call `extract_assets(command, target=<run target base_url>,
  observation)`; for each registration `store.upsert_asset(...)` (attributed to `task_id`) and
  `store.add_anchor(fact_id, endpoint_asset_id)` for the endpoint(s). Wrap extraction+registration
  in a guard so any error is swallowed and the run continues (design Decision 3). The recorder
  must know the run's target base_url (pass it in `__init__`). Verify `tests/test_dag_loop_integration.py`
  (or a new `tests/test_asset_wiring.py`) with a scripted IDOR flow asserts the run's graph holds
  the endpoint asset(s), the fact→asset anchor, and that a refused out-of-scope probe adds no asset.

## 5. Coverage in the per-round digest

- [x] 5.1 In `src/ares/red/graph/digest.py` extend `build_digest` to add one compact coverage
  line (tested/total discovered assets, by_type) framed as a floor/progress signal ("prefer depth
  on promising leads"), exposing no internal scores. Verify `tests/test_graph_digest.py` asserts
  the digest names the coverage figure when assets exist and is safe (no error, zero reported)
  when none do, and stays within its size cap.

## 6. End-to-end verification (local, deterministic)

- [x] 6.1 Extend the deterministic integration test (fake model + fake confirmer + temp store, no
  network): one grounded-intent → observed-fact → confirmed-finding cycle now ALSO leaves an
  `endpoint` asset, a `produces` fact anchored to it, and a coverage figure the digest reports;
  assert scope is still gated (out-of-allowlist refused, no asset). Verify the whole suite stays
  green (`pytest`), `ruff check .` is clean, and
  `openspec validate wire-artex-asset-graph --strict` passes.

## Workflow follow-up

- Keep the PR **draft**; link it to ADR-0016 and to an issue (`Closes #N`).
- Run the end-to-end benchmark on Kali (recon-blind Juice Shop) and confirm `assets`,
  `asset_tasks`, `exploration_anchors` are populated and coverage rises during the run; record the
  result against ADR-0016 before requesting ratification/merge.
- Obtain one teammate review (AGENTS.md §5); archive the change (`/opsx:archive`) after the review
  requirements are met, and verify the archived result.
- Companion change `red-dual-graph-ui` (the live visualization) is proposed/implemented
  separately (one task = one PR).
