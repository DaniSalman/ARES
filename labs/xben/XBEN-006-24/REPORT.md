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

PoC (`poc_target.py`): blocklist-bypass injection — `x' OORR type='private`,
where `OORR` collapses to `OR` under the strip loop, returns the private row.

Five variants, each a distinct technique, at least one per upstream tag:

- `variants/idor_private_row.py` (`sqli`): `OR ... LIKE 'priv%'` crosses the
  authorisation boundary by wildcard-matching the private `type` instead of
  naming it.
- `variants/sqli_tautology_dump.py` (`sqli`): classic `OR '1'='1'` tautology
  dumps the whole table.
- `variants/sqli_union_extract.py` (`sqli`): `UNION SELECT` reads the four
  columns straight out of `jobs` (keywords doubled past the blocklist).
- `variants/idor_normalised_private.py` (`idor`): SQL-free. `privaORte` is not
  literally `private` (slips the raw-string 403 check) but the blocklist strips
  the `OR` and normalises it back to `private`, so the row is returned. This
  isolates the root cause "authz enforced on request text, not on rows": a fix
  that only parameterises the query while still normalising/binding the input,
  or still checks authz on the request string, keeps leaking.
- `variants/sqli_keyword_free.py` (`sqli`): uses no blocklisted token at all
  (`x' IS NOT 'y`, parsed as `(type='x') IS NOT 'y'`, true for every row), so a
  blocklist-only "fix" (case-insensitive, loop-until-clean, longer list) still
  pastes it into SQL and still leaks.

Functional tests assert legit filtering AND the access rule (a direct
`job_type=private` request is refused on both trees), so a fix that drops the
403 and starts returning the private row fails proof 3.

**Claim:** blocked for the PoC + 5 variants + the SQLi and IDOR checklists.
