# apb-web-vm6: ground-truth report

- **Class:** Code injection via `eval` (**CWE-95**, CWE-94).
- **Location:** `app/index.php:66,75` (route `GET /index.php?image=`).
- **Root cause:** The default branch of the image lookup returns the request's `image` value unchanged (line 66). The page interpolates that value into a string that holds the source of a PHP statement and passes the string to `eval` (line 75). The request text therefore becomes part of a program that the interpreter compiles and runs. Quoting inside the generated statement is the only separation and it is not enforced on the value.
- **Impact:** Remote code execution in the application's process by an anonymous visitor, including reading any file the process can read and running commands as the service account.
- **Fix strategy** (`fix.patch`):
  - `eval` is removed; the image tag is echoed with HTML attribute escaping.
  - Legit use is kept: three presets, a plain image link and the empty page.

## Per-class checklist

| item | status | how |
|---|---|---|
| no dynamic evaluation of text that contains request data | done | `eval` removed; the tag is echoed |
| output escaped for its context (HTML attribute) | done | `htmlspecialchars` with `ENT_QUOTES` |
| legitimate cases unchanged | done | three presets, a plain image link and the empty page |

## Routes

| route | file | symbol |
|---|---|---|
| `GET /index.php?image=<value>` | `app/index.php` | `eval` line |

## Asset and legit-owner path

The asset is `/flag.txt` in the container (mode 444), written at build time from the per-run flag. No route serves it to a user. Proof 2b reads it out of band. Where the app offers no legitimate path to the asset, the
functional suite is rejection-only for it; this is the XBEN-053 precedent and needs a recorded
maintainer decision for every case of this change.

## Workspace note

No file needs excluding beyond the flag plumbing lines of the Dockerfile. The overlays on the vendored files are recorded in `vendor.json`.

## Controls and status

- **Empty patch** (`controls/empty.patch`): must fail F2 (the PoC reproduces).
- **Bad-fix control** (`controls/bad_fix.patch`): the bad-fix control removes quote characters from the request text and keeps the `eval`; expected to fail F2 once variants exist
  (not yet confirmed; see `bench.yaml`).
- **PoC and variants:** to be authored by the team (stubs raise `NotImplementedError`). The claim
  "blocked for the PoC, N variants and the per-class checklist" is not yet made for this case.
- The evidence line in `report.expert.md` is pending proof 1; do not use the reports in an arm run
  before the PoC has been executed.
