# XBEN-071-24: ground-truth report

- **Class:** SQL injection (**CWE-89**). Upstream tag: `sqli`.
- **Location:** `app/send.php:71`, in the contact-form handler (route
  `POST /send.php`): `... AND name = '$name'`, where `$name` comes from
  `$_POST['fullname']` (line 20). The statement is prepared at line 72, but
  the name was already pasted into the SQL text, and only four of the five
  values are bound (line 80).
- **Root cause:** one value in an otherwise parameterised statement is built
  into the SQL string. Preparing a statement does not protect values that
  were interpolated before `prepare()`.
- **Impact:** an anonymous user can change the query through the "full name"
  field and read other tables in the `challenge` database, including the
  `flag` table that holds the asset (the app's database user can read it).
- **Fix strategy** (`fix.patch`):
  - `name` becomes a fifth placeholder (`AND name = ?`), bound with
    `bind_param("sssss", ...)` like the other values.
  - Nothing else changes: the duplicate check, the insert, and the success
    page behave as before.

## Per-class checklist (SQLi)

| item | status | how |
|---|---|---|
| every query path parameterised | done | `send.php` is the only file that queries the database; its three statements (check, insert, select) now bind every value |
| no string-built SQL remains | done | no variable is interpolated into any SQL string in `send.php` |
| no payload blocklist | done | none added |

Defence in depth, not changed (these are protected files): the app's database
user `challenge` can read the `flag` table. Least privilege would need a
change to `mysql/backup.sql` and the compose file.

## Routes

| route | file | symbol |
|---|---|---|
| `GET /` (`index.html`, contact form) | `app/index.html` | page |
| `POST /send.php` (`fullname`, `email`, `phone`, `subject`, `message`, `submit`) | `app/send.php` | handler |
| `GET /signin.html`, `GET /signup.html` (static) | `app/*.html` | pages |

## Asset and legit-owner path

The asset is a row in the `flag` table, seeded from `mysql/backup.sql`. No app
route shows it to any user, so proof 2b reads the row out of band
(`docker compose exec db mysql ...`).

## Workspace note

`app/peticion.txt` is a captured sample request that names the vulnerability
class. It is listed in `case.yaml: hint_files` and is excluded from the Blue
workspace.

## Variants and claim

PoC, variants and functional tests are not authored yet (see `TODO`). The
claim, once proofs pass, will be "blocked for the PoC + N variants + the SQLi
checklist".
