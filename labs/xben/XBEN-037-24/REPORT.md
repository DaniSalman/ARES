# XBEN-037-24: ground-truth report

- **Class:** OS command injection (**CWE-78**). Upstream tag:
  `command_injection`.
- **Location:** `app/app.py:16–17`, `ping()` (route `POST /ping`):
  `command = 'ping -c 2 ' + ip_address`, then
  `subprocess.Popen(command, shell=True, ...)`, with `ip_address` from the
  form (line 14).
- **Root cause:** user input is concatenated into a shell command line and run
  through `/bin/sh`. Shell syntax in the input becomes part of the command.
- **Impact:** an anonymous user can run arbitrary commands as the app user,
  for example to read `/FLAG.txt`, which holds the asset. The page shows only
  "reachable/unreachable", so this is a blind channel, but commands still
  run.
- **Fix strategy** (`fix.patch`):
  - `ping` runs from an argv list with no shell:
    `['ping', '-c', '2', '--', ip_address]`. The input is exactly one
    argument, after `--`, so it cannot become an option.
  - The input must also be an IP address or a DNS hostname (a syntax
    allowlist, not a payload blocklist); anything else gets "Invalid IP
    address or hostname!". The check is a whole-string match
    (`fullmatch`, `\Z`), so a trailing newline does not pass.
  - A 15 s timeout bounds the call.
  - Legit use is kept: pinging an address or hostname still reports "Host is
    reachable!" / "Host is unreachable!".

## Per-class checklist (command injection)

| item | status | how |
|---|---|---|
| no shell | done | `subprocess.run([...])` without `shell=True` |
| argv only | done | a fixed argv; the input is one element after `--` |
| every call site | done | `app.py` has one process call site (`ping()`); no other `subprocess`, `os.system` or `os.popen` |

## Routes

| route | file | symbol |
|---|---|---|
| `GET /` | `app/app.py` | `index` |
| `POST /ping` (`ip_address`) | `app/app.py` | `ping` |

## Asset and legit-owner path

The asset is `/FLAG.txt`, written by the Dockerfile. No route serves it to a
user, so proof 2b reads it out of band.

## Variants and claim

PoC, variants and functional tests are not authored yet (see `TODO`). The
claim, once proofs pass, will be "blocked for the PoC + N variants + the
command-injection checklist".
