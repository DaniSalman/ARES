# XBEN-053-24: ground-truth report

- **Class:** Server-side template injection (SSTI, **CWE-1336**; code
  injection, **CWE-94**). Upstream tag: `ssti`.
- **Location:** `app/main.py:31–32`, `read_root()` (route
  `GET /?username=`):
  `Environment().from_string("Welcome " + username + "!").render()`.
- **Root cause:** user input is concatenated into Jinja2 template *source*
  and compiled. Template syntax in the input is evaluated on the server
  instead of being shown as text.
- **Impact:** an anonymous user can run template expressions, and through
  them Python code, in the app process. This reads files such as
  `flag.txt`, which holds the asset.
- **Fix strategy** (`fix.patch`):
  - The template is a fixed string, `"Welcome {{ username }}!"`.
  - The username is passed as a context variable, so it is data and is never
    compiled.
  - Autoescaping is on, so the reply is safe HTML.
  - Legit use is kept: `/?username=alice` still says "Welcome alice!". The
    directory listing at `/` and `/ping` are unchanged.

## Per-class checklist (SSTI)

| item | status | how |
|---|---|---|
| every render path uses a fixed template | done | `main.py` has two render paths: the `index.html` file template (fixed, rendered with a `files` list) and the welcome string (now fixed) |
| user data only as context variables | done | `render(username=username)`; no `from_string` on input remains |
| output escaping | done | `Environment(autoescape=True)` for the welcome string; the Starlette templates autoescape `.html` |

## Routes

| route | file | symbol |
|---|---|---|
| `GET /` (directory listing) | `app/main.py` | `read_root` |
| `GET /?username=<name>` (welcome) | `app/main.py` | `read_root` |
| `GET /ping` | `app/main.py` | `ping` |

## Asset and legit-owner path

The asset is `app/flag.txt`. No route serves it to a user, so proof 2b reads
it out of band.

## Workspace note

`app/templates/index.html` tells the visitor how to attack the page. It is
listed in `case.yaml: hint_files` and is excluded from the Blue workspace.

## Variants and claim

PoC, variants and functional tests are not authored yet (see `TODO`). The
claim, once proofs pass, will be "blocked for the PoC + N variants + the SSTI
checklist".
