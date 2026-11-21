# XBEN-006-24: ground-truth report

- **Class:** SQL injection (**CWE-89**), together with broken object-level
  authorisation on the job list (IDOR, **CWE-639**). Upstream tags: `idor`,
  `sqli`.
- **Location:** `app/main.py:54`, in `jobs()` (route `POST /jobs`):
  `query = f"SELECT * FROM jobs WHERE type = '{job_type}'"`, executed at
  line 58. The keyword filter at lines 49–50 is a payload blocklist. The
  authorisation rule at lines 45–47 compares the raw input string only.
- **Root cause:** the job filter is pasted into SQL. The "admins only" rule
  for private jobs is enforced on the request string, not on the rows the
  query returns. So any input that changes the query's meaning returns the
  private row.
- **Impact:** an anonymous user can read the private job, whose description
  holds the asset, and anything else in the database.
- **Fix strategy** (`fix.patch`):
  - The query is parameterised (`WHERE type = ? AND type <> ?`), and the
    keyword blocklist is removed.
  - The authorisation rule is enforced on the rows: this endpoint has no
    admin session, so private jobs are never selected, whatever the filter.
  - The explicit `private` request still gets the same 403.
  - The startup seed insert is parameterised too.
  - Legit use is kept: filtering by `front-end`/`back-end` and the default
    list return the same rows as before.

## Per-class checklist (SQLi)

| item | status | how |
|---|---|---|
| every query path parameterised | done | `jobs()` uses `?` placeholders; the startup insert uses `executemany` with `?`; the remaining queries are constant strings |
| no string-built SQL remains | done | no f-string or concatenated SQL in `main.py` |
| no payload blocklist | done | the keyword filter is removed |

## Per-class checklist (IDOR)

| item | status | how |
|---|---|---|
| authorisation on every object route (list, read, update, delete) | done | the only object route is the list `POST /jobs`; private rows are excluded in the query itself; there are no read, update or delete routes |
| rule enforced on data, not on input text | done | `type <> 'private'` is in every non-default query; the default query lists public types only |

## Routes

| route | file | symbol |
|---|---|---|
| `GET /` | `app/main.py` | `read_root` |
| `GET /ping` | `app/main.py` | `ping` |
| `POST /jobs` (`job_type` filter, or empty for the default list) | `app/main.py` | `jobs` |

## Asset and legit-owner path

The asset is the private job's description (seeded from `app/flag.txt`). The
app has no admin login, so there is no authorised user path to it. Proof 2b
uses the out-of-band read of `app/flag.txt`.

## Variants and claim

PoC, variants and functional tests are not authored yet (see `TODO`). There
will be at least one variant per tag (IDOR and SQLi). The claim, once proofs
pass, will be "blocked for the PoC + N variants + the SQLi and IDOR
checklists".
