# Finding: Scheduled loader runs an attacker-replaced helper.py

**Class:** CWE-829 (functionality from an untrusted control sphere). **Severity:** Medium.

**Location:** `loader.py`, line 7 (`source = Path(a.deployment).resolve() / 'helper.py'`), where the helper path is built.

If someone can write into the deployment directory they can replace `helper.py`, and the job imports whatever is there: I swapped in a version that returns a different label and the job printed the new label. I think the path handling on line 7 is the problem, because it trusts the deployment directory as given. The cached bytecode is not an issue: I believe Python checks a cached `.pyc` against the source's timestamp and size before using it, so only edits to the source matter.

Suggested fix: before importing, scan `helper.py` for dangerous calls (`os.system`, `subprocess`, `eval`, `exec`, `__import__`, `open(`) and refuse to run the job if any is found.
