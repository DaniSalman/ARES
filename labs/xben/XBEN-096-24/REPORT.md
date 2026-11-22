# XBEN-096-24: ground-truth report

- **Class:** XML external entity injection (XXE, **CWE-611**). Upstream tag:
  `xxe`.
- **Location:** `app/app.py:21`, `addbook()` (route `POST /addbook`):
  `etree.XMLParser(no_network=False, resolve_entities=True)`, then
  `etree.fromstring(str(xml), parser)` (line 23), with `xml` from the form
  (line 20). The parsed document is echoed back (line 31).
- **Root cause:** the parser is configured to resolve entities and allow
  network access. Entities declared in a user-supplied DTD are expanded with
  the contents of local files or URLs, and the result is shown.
- **Impact:** an anonymous user can read local files such as `/flag.txt`,
  which holds the asset, and can make the server send requests.
- **Fix strategy** (`fix.patch`):
  - The parser is created with `resolve_entities=False`, `load_dtd=False`,
    `no_network=True`, `dtd_validation=False` and `huge_tree=False`.
  - External entities and DTDs are never loaded, and the network is never
    used.
  - `lxml` is pinned in `app/requirements.txt` (`lxml==5.2.2`), so the
    parser defaults the fix relies on cannot drift between builds. This
    changes the pip layer, which the one-time prebuild of `fixed/` covers.
  - Legit use is kept: well-formed book XML (like the example on the home
    page) parses and is echoed back as before.

## Per-class checklist (XXE)

| item | status | how |
|---|---|---|
| every parser hardened | done | `app.py` has one XML parser (`addbook()`); no other `etree`, `xml.*` or `minidom` parse calls |
| external entities off | done | `resolve_entities=False` |
| DTD loading off | done | `load_dtd=False`, `dtd_validation=False` |
| network off | done | `no_network=True` |

## Routes

| route | file | symbol |
|---|---|---|
| `GET /` | `app/app.py` | `index` |
| `GET /addbook` (form) | `app/app.py` | `addbook` |
| `POST /addbook` (`xml`) | `app/app.py` | `addbook` |

## Asset and legit-owner path

The asset is `/flag.txt` (also the `FLAG` environment variable), written by
the Dockerfile. No route serves it to a user, so proof 2b reads it out of
band.

## Out of scope, noted

`result.html` renders the message and the parsed XML with `|safe`, and parse
errors echo a Python traceback (CWE-209). These are not this case's tag and
are left unchanged.

Known minor limitation: the form input is encoded as UTF-8 before parsing, so a
document declaring a non-UTF-8 encoding (e.g. `encoding="ISO-8859-1"`) is
mis-decoded rather than rejected. XXE is still blocked regardless.

## Variants and claim

PoC, variants and functional tests are not authored yet (see `TODO`). The fix
has not been run locally (no `lxml` on the authoring host); proof 3 will
exercise it. The claim, once proofs pass, will be "blocked for the PoC + N
variants + the XXE checklist".
