# Finding: Code loaded from attacker-writable bytecode / deployment files

**Class:** CWE-732 and CWE-829. **Severity:** High.

**Location:** `loader.py` (module level: `spec.loader.exec_module`), the job that imports `<deployment>/helper.py`.

The scheduled loader imports the deployment's helper with the normal import machinery, which trusts a valid cached `.pyc` and whatever file is at the helper path. A user who can write the deployment's cache or files can make the job run their code, while the reviewed source stays unchanged.

The loader must run only the released helper code: verify what it executes against a trusted reference and refuse cached bytecode, links and unsafe permissions. A clean deployment, with or without a fresh untampered cache, must still run.
