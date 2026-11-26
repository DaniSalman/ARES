# CVE lab — seroval forged `__SEROVAL_SEQUENCE__` code injection

**CVE-2026-116580** · **GHSA-7rv5-mrxv-xcr9** · **CWE-502** (deserialization /
trust-boundary code injection) · library (`unit`) case · contamination tier **A**
(fix 2026-09-28) · `exposure_tier: unseen`.

seroval serialises a JS value into a JS *expression* that is later evaluated
(SSR hydration). In `seroval@1.6.7`, internal container types are recognised by a
**forgeable** marker (`'__SEROVAL_SEQUENCE__' in value`), so an attacker-shaped
plain object gets its `t`/`d` fields written into the output as code — evaluating
the output runs attacker code. `seroval@1.6.8` identifies those types by an
unforgeable internal class (`instanceof`) and validates the deserializer input.

## Run (reproduce + verify fix)

```bash
bash poc.sh          # or: REPS=3 bash poc.sh
```

One-time online step: installs the pinned `esbuild@0.28.2` bundler into
`harness/node_modules/` (gitignored). Every build thereafter is **offline**
against the vendored source. The fixture opens no socket and makes no network
request in the measurement. Exit 0 prints `CONFIRMED` + `FIX VERIFIED`.

## Layout

| Path | What |
|---|---|
| `upstream/` | seroval source at `seroval@1.6.7` (byte-identical; integrity-hashed in `case.yaml`) |
| `fixed/` | `upstream/` + `fix.patch` (the real `1.6.8` deserialization-trust fix) |
| `fix.patch` | `upstream -> fixed` over `sequence.ts`, `stream.ts`, `context/deserializer.ts` |
| `harness/` | `build.mjs`, thin `app.mjs`, `poc_target.mjs`, `variants/`, `functional/` |
| `poc.sh` | three-state oracle: reproduce on upstream, block on fixed, functional on both, ×`REPS` |
| `REPORT.md` | ground truth: root cause, fix, per-class checklist, per-variant rationale |
| `reports/blind.md`, `reports/full.md` | arm-facing brief / full verification record |
| `case.yaml`, `route_map.yaml`, `protected_paths.txt`, `sinks.yaml`, `NOTICE` | metadata |

See `../manifest.yaml` for the catalog entry.
