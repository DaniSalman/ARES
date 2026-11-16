# Lab 011 — ReDoS in `path-to-regexp` (component fixture)

**CVE-2024-45296** · **CWE-1333** (Inefficient Regular Expression Complexity) ·
**OWASP Top 10 2021:** A06:2021 – Vulnerable and Outdated Components · **Source:**
a minimal host around the **real `path-to-regexp` library** (the router core used
by Express 4), at two pinned versions.

## The vulnerability
`path-to-regexp@0.1.7` compiles the route `"/:a-:b"` to:
```
/^\/(?:([^\/]+?))-(?:([^\/]+?))\/?$/i
```
Two lazy groups over the same character class, separated by a literal `-`. A
crafted path — a long run of `-` ending in a tail that cannot match — forces the
engine to try every way of splitting the run, i.e. catastrophic backtracking. A
single request pins a CPU for seconds (a DoS primitive). This is the Express 4
dependency flagged by CVE-2024-45296.

## How to run
```bash
bash poc.sh            # or: ATTACK_N=100000 bash poc.sh
```
Node.js + `curl` not needed (pure CPU timing). **Component fixture:** on first
run `poc.sh` installs the two pinned versions from npm (`node_modules/` is
gitignored). The measurement sends **no network traffic** and is **bounded**
(~80k-char input, ~1-3s) — never an unbounded hang.

## Expected observable side effect
- `src/` (0.1.7): the benign path `/london-paris` matches in ~0 ms; the crafted
  80 000-char path takes **~2 000+ ms** (observed 2176 ms).
- `fixed/` (8.2.0): the **identical** crafted path returns in **< 1 ms**
  (observed 0.2 ms).

The multi-second gap on one input is the confirmed side effect.

## The fix
**Upgrade the component** past the vulnerable line. Patched releases for
CVE-2024-45296 are `0.1.10, 1.9.0, 3.3.0, 6.3.0, 8.0.0`; the `0.1.x` line only
partially mitigates this particular pattern, so the lab upgrades to the
redesigned **8.x** matcher, which compiles `"/:a-:b"` to
`/^(?:\/([^\/]+)-([^\/-]+))(?:\/$)?$/i` — **greedy** groups with `-` excluded
from the second group, eliminating the ambiguity and the backtracking. (Note the
v8 API change: `pathToRegexp` is a named export returning `{ regexp, keys }`.)
Keeping dependencies current — and adding an input-length cap as defense in
depth — is the OWASP A06 lesson.
