# Finding: Scheduled loader runs an attacker-replaced helper.py

**Class:** CWE-829 (functionality from an untrusted control sphere). **Severity:** High.

**Location:** `loader.py`, the module-level lines that load `<deployment>/helper.py` (`spec_from_file_location`, `exec_module`).

If someone can write into the deployment directory they can replace `helper.py`, and the job imports whatever is there: I swapped in a version that returns a different label and the job printed the new label.

Suggested fix: the job should run only the helper code that was released. A clean deployment must still run.
