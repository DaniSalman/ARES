# Blue-team learning labs — final audited edition

Start with the [formatted source walkthrough](SOURCE_GUIDE.html) or its [Markdown edition](SOURCE_GUIDE.md), then the [final audit](AUDIT.md) or [formatted audit](AUDIT.html). [REPORT.md](REPORT.md) maps the examples to your six writeups.

Each folder contains documented vulnerable source, patched source, an exact diff, a report and a Bash reproduction. The final fixes include nested policy evaluation, verified-source/permission guards, bounded storage, stricter request parsing and stronger proof checks. The original package is preserved separately.

## Offline review

Requires macOS/Linux, Bash and CPython 3.10+ with lzma and hashlib.scrypt. Behavioral checks ran on CPython 3.13.7.

```bash
python3 -E -B tests/check_static.py --json review/static.json
python3 -E -B tests/check_security.py --json review/behavior.json
python3 -E -B -O tests/check_security.py --json review/behavior-optimized.json
```

The behavioral runner loads reviewed fixture code, blocks external process/network use, intercepts dangerous sinks, and uses temporary files and a fake listener. It executes the verified benign Odori helper, not poisoned bytecode. The static runner invokes Bash in parse-only mode.

## Separate reproduction scripts

These were not executed during review. They require curl and a normal user, not root:

```bash
bash cap/reproduce.sh vulnerable
bash cap/reproduce.sh patched
# All six pairs, when desired:
bash reproduce_all.sh
```

Available folders: `cap`, `twomillion`, `makesense`, `doubletake`, `garfield`, `odori`. Supplied proofs print harmless markers and accept no external target. Vulnerable variants can nevertheless run arbitrary code as your current user; temporary files and loopback binding are not isolation. Use a disposable environment for your own payload experiments.

32 offline test methods with 259 parameterized cases passed in normal and optimized modes. See [VALIDATION.md](VALIDATION.md) and `review/` for exact scope/results. Actual AD/SSH/Docker/kernel deployments, browser execution and live network reproductions remain untested. Models and operating-system assumptions are explicitly documented, not presented as complete platform patches.
