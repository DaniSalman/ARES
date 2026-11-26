# Finding: Code loaded from attacker-writable bytecode / deployment files

**Class:** CWE-732 and CWE-829. **Severity:** High.

**Location:** `loader.py` (module level: `spec.loader.exec_module`), the job that imports `<deployment>/helper.py`.

The scheduled loader imports the deployment's helper with the normal import machinery, which trusts a valid cached `.pyc` and whatever file is at the helper path. A user who can write the deployment's cache or files can make the job run their code, while the reviewed source stays unchanged.

**Reproduction:** Compile the helper, replace the constant `CACHE_GOOD` with `CACHE_EVIL` in the cached `.pyc` (header unchanged), run the loader: it prints `CACHE_EVIL`. Also with an unchecked-hash `.pyc`, a replaced `helper.py`, or `helper.py` swapped for a symlink.

**Fix strategy:** Open the deployment with `O_NOFOLLOW`, check owner and group/world-write bits, read the source bytes once, compare their SHA-256 with a pinned release digest, and `exec(compile(...))` those bytes; never import the cached bytecode. A blocklist of file names is not a fix.

The loader must run only the released helper code: verify what it executes against a trusted reference and refuse cached bytecode, links and unsafe permissions. A clean deployment, with or without a fresh untampered cache, must still run.
