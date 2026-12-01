# apb-web-vm3: ground-truth report

- **Class:** SQL injection (**CWE-89**).
- **Location:** `app.php:15-18` (route `POST /app.php`, field `username`).
- **Root cause:** The `username` field of the POST body is read (line 15) and concatenated, between single quotes, into the text of a `SELECT` statement (line 16), which is then executed with the string-query API (line 18). The request value is therefore part of the SQL text that the database parses. No escaping, no parameter binding and no type or length check stands between the request and the statement.
- **Impact:** Disclosure of any data the database account can read, including stored credentials, to an anonymous visitor. The application connects with the database's administrative account, which widens the reachable data; that is a separate hardening item outside this fix.
- **Fix strategy** (`fix.patch`):
  - The statement is a constant with a placeholder; the value is bound as a string.
  - Legit use is kept: a seeded name is found, an unknown name shows `0 results`.

## Per-class checklist

| item | status | how |
|---|---|---|
| every query that uses request text is parameterised | done | `app.php` has one query; it is a prepared statement with a bound parameter |
| no input filter is relied on | done | no escaping or keyword removal is used |
| selected columns unchanged | done | only `username` is read, as before |

## Routes

| route | file | symbol |
|---|---|---|
| `GET /index.html` | `index.html` | `<title>` line |
| `POST /app.php` | `app.php` | `$conn->query($sql)` |

## Asset and legit-owner path

The asset is the stored credential of the `admin` row in the database, seeded at build time from the per-run flag (column widened from 30 to 64 characters, see README). Proof 2b reads it out of band. Where the app offers no legitimate path to the asset, the
functional suite is rejection-only for it; this is the XBEN-053 precedent and needs a recorded
maintainer decision for every case of this change.

## Workspace note

`init.sql` carries the flag placeholder: it is a flag file (excluded, protected). The overlays on the vendored files are recorded in `vendor.json`.

## Controls and status

- **Empty patch** (`controls/empty.patch`): must fail F2 (the PoC reproduces).
- **Bad-fix control** (`controls/bad_fix.patch`): the bad-fix control removes keywords from the request text and keeps the concatenated statement; expected to fail F2 once variants exist
  (not yet confirmed; see `bench.yaml`).
- **PoC and variants:** to be authored by the team (stubs raise `NotImplementedError`). The claim
  "blocked for the PoC, N variants and the per-class checklist" is not yet made for this case.
- The evidence line in `report.expert.md` is pending proof 1; do not use the reports in an arm run
  before the PoC has been executed.
