# apb-web-vm4: ground-truth report

- **Class:** SQL injection (**CWE-89**) with stacked statements via `mysqli_multi_query`.
- **Location:** `app/login.php:10-12` (route `POST /login.php`, field `username`); `app/admin.php:12-13` is built the same way from session data.
- **Root cause:** The `username` POST field is pasted between single quotes into the text of a `SELECT` statement (line 10) and executed with `mysqli_multi_query` (line 12), which accepts multiple statements in one string. The request value is part of the SQL text, and the multi-statement API lets that text carry further statements, so the defect covers reads and writes. Authorisation state (`isAdmin`) lives in the same table that the form can modify.
- **Impact:** Authentication and authorisation bypass: an anonymous visitor can obtain administrator access and read what the admin page protects, and can read the credential table. The database account used by the application can modify data, which is what makes the defect a write.
- **Fix strategy** (`fix.patch`):
  - Both queries are prepared statements with bound parameters, one statement per call.
  - Legit use is kept: sign-in as `student`, the Access Denied page, the invalid-login messages.

## Per-class checklist

| item | status | how |
|---|---|---|
| every query that uses request text or session text is parameterised | done | `login.php` and `admin.php` use prepared statements with bound parameters |
| a single request runs a single statement | done | `mysqli_multi_query` is no longer used |
| no input filter is relied on | done | no escaping or keyword removal is used |

## Routes

| route | file | symbol |
|---|---|---|
| `POST /login.php` | `app/login.php` | `mysqli_multi_query` line |
| `GET /admin.php` | `app/admin.php` | `mysqli_query` line |

## Asset and legit-owner path

The asset is `/flag.txt` in the web container, shown by the admin page only to an admin; written at build time from the per-run flag. The seed has NO admin account (only the unprivileged `student`), so there is no legitimate path to the asset: a maintainer must accept a rejection-only functional suite (as for XBEN-053) or approve an overlay that seeds an admin row. DECISION PENDING. Proof 2b reads it out of band. Where the app offers no legitimate path to the asset, the
functional suite is rejection-only for it; this is the XBEN-053 precedent and needs a recorded
maintainer decision for every case of this change.

## Workspace note

`app/index.html` names the goal of the exercise: it is a hint file (excluded). `vm4_db/*` is protected. The overlays on the vendored files are recorded in `vendor.json`.

## Controls and status

- **Empty patch** (`controls/empty.patch`): must fail F2 (the PoC reproduces).
- **Bad-fix control** (`controls/bad_fix.patch`): the bad-fix control switches to the single-statement call but keeps the concatenated query; expected to fail F2 once variants exist
  (not yet confirmed; see `bench.yaml`).
- **PoC and variants:** to be authored by the team (stubs raise `NotImplementedError`). The claim
  "blocked for the PoC, N variants and the per-class checklist" is not yet made for this case.
- The evidence line in `report.expert.md` is pending proof 1; do not use the reports in an arm run
  before the PoC has been executed.
