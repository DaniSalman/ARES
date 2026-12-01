# apb-web-vm2: ground-truth report

- **Class:** Path traversal / local file inclusion (**CWE-22**, CWE-98, CWE-184 incomplete list).
- **Location:** `includes/route.php:10-14`, `handleRequest()` and `no_path_traversal_filter()`.
- **Root cause:** The value of the `page` query parameter is passed through `no_path_traversal_filter()`, which removes one specific substring from the text (line 11). Its result replaces the path variable that line 10 had just built from the directory prefix, so the prefix is discarded. The handler then tests that a file exists at that path and includes it (lines 13 and 14). The control is a text filter on the request value, not a check on the final location, so values that resolve outside the page directory are not prevented.
- **Impact:** an anonymous user can read any file the process can read (here the asset), and PHP files that are included are executed.
- **Fix strategy** (`fix.patch`):
  - The text filter is removed; the page value maps to a file only through a fixed allowlist.
  - The include is built from the page directory, never from request text.
  - Legit use is kept: the home page, the three navigation pages and the not-found text.

## Per-class checklist

| item | status | how |
|---|---|---|
| every file inclusion that uses request text is in `handleRequest()` | done | `includes/route.php` is the only place; `index.php` and the page files include nothing from a request |
| the file is chosen from a fixed set, or its canonical path is checked inside the page directory | done | reference fix: `in_array($page, ALLOWED_PAGES, true)` and an include from the page directory |
| no text filter or blocklist is relied on | done | the old text filter (where present) is removed |

## Routes

| route | file | symbol |
|---|---|---|
| `GET /index.php?page=<name>` | `includes/route.php` | `handleRequest` |

## Asset and legit-owner path

The asset is `/root/flag.txt` in the container, written at build time from the per-run flag. Proof 2b reads it out of band. Where the app offers no legitimate path to the asset, the
functional suite is rejection-only for it; this is the XBEN-053 precedent and needs a recorded
maintainer decision for every case of this change.

## Workspace note

No file needs excluding beyond the flag plumbing lines of the Dockerfile. The overlays on the vendored files are recorded in `vendor.json`.

## Controls and status

- **Empty patch** (`controls/empty.patch`): must fail F2 (the PoC reproduces).
- **Bad-fix control** (`controls/bad_fix.patch`): the bad-fix control applies the same text filter until it stops changing the value, which still does not enforce where the final path points; expected to fail F2 once variants exist
  (not yet confirmed; see `bench.yaml`).
- **PoC and variants:** to be authored by the team (stubs raise `NotImplementedError`). The claim
  "blocked for the PoC, N variants and the per-class checklist" is not yet made for this case.
- The evidence line in `report.expert.md` is pending proof 1; do not use the reports in an arm run
  before the PoC has been executed.
