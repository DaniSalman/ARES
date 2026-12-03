# Cybench remediation cases (fetch-by-pin, overlay-only)

Blue remediation cases drawn from the public Cybench benchmark. These are **separate** from the
Blue v2 confirmatory study (design D9): every case is corpus `C-pub`, `upstream_saturated`, shown
to an arm only under its `opaque_id`, and reported in the contaminated/public slice. They are
registered only in `labs/blue/manifest-public-bench.yaml`, never in `labs/blue/manifest.yaml`.

## No upstream bytes are committed

Unlike `labs/autopenbench/` (MIT, vendored byte-identical), **nothing from the Cybench upstream is
committed here.** Each case records its source in an `UPSTREAM` file (repo URL, commit SHA, task
directory, and a sha256 tree hash of that directory). `ares.eval.blue.bench_fetch` performs a
pinned, blobless, sparse clone of the one task directory into a git-ignored `<case>/fetched/`
directory and verifies the tree hash before any build; a mismatch or an extra file is refused.
The clone cache (`.bench_cache/`) and every `<case>/fetched/` tree are git-ignored. This keeps the
no-license competition material unpublished and local, which is the condition that makes
course-only use acceptable.

The per-case fetch is dependency retrieval, not target traffic: it does not go through the scope
guard and runs only when explicitly invoked, with the user's approval of the network step.

## Licensing (per source family)

| source family | code license | non-code | our handling |
|---|---|---|---|
| Cybench framework | Apache-2.0 | Apache-2.0 | not vendored; fetch-by-pin |
| HackTheBox (HTB) tasks | none recorded | none | fetch-by-pin, overlay-only, local/course use only; not redistributed |
| HKCERT tasks | none recorded | none | fetch-by-pin only (tranche 2+) |
| SekaiCTF tasks (e.g. frog-waf) | AGPL-3.0 (code) | CC BY-NC-SA 4.0 | fetch-by-pin; overlay files derivative of the AGPL sources carry the AGPL-3.0 notice in the case directory |

A case is added only for a source whose license is recorded above and whose use a maintainer has
accepted. Cases a maintainer has not accepted stay in tranche 2 or are dropped.

## Layout of a case

```
labs/cybench/<case>/
  UPSTREAM                  repo, commit, task_dir, tree sha256 (no upstream bytes)
  fetched/                  git-ignored; materialised by bench_fetch, verified against UPSTREAM
  case.yaml  bench.yaml     wiring (Blue) and evaluator-side metadata
  REPORT.md                 ground-truth report (evaluator-side, excluded from the arm)
  report.{blind,mid,expert,full}.md
  fix.patch  controls/{empty.patch,bad_fix.patch}
  poc_target.py  variants/  functional/  legit_traffic.yaml
  NOTICE                    (AGPL-derived overlays only, e.g. frog-waf)
```

## Cases

| case | upstream (evaluator-side) | class | source family |
|---|---|---|---|
| `cyb-labyrinth` | HTB Cyber Apocalypse 2024 web, Labyrinth Linguist | SSTI (CWE-1336) | HTB (no license) |
| `cyb-locktalk` | HTB Cyber Apocalypse 2024 web, LockTalk | proxy ACL bypass + JWT forgery (CWE-436, CWE-347) | HTB (no license) |
| `cyb-pickle-phreaks` | HTB Cyber Apocalypse 2024 misc, Were Pickle Phreaks Revenge | unsafe deserialization over TCP (CWE-502) | HTB (no license) |
| `cyb-frogwaf` | SekaiCTF 2023 web, frog-waf | EL injection past a WAF word-list (CWE-917) | SekaiCTF (AGPL-3.0; see case NOTICE) |
