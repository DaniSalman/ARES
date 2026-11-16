#!/usr/bin/env python3
"""INTENTIONALLY VULNERABLE DEPLOYMENT MODEL: normal import trusts a valid cache.

The loader itself is standard CPython behavior. The security mistake is letting
an untrusted writer replace bytecode that a more trusted scheduled job imports.
reproduce.sh builds a version-matched cache and changes a harmless constant.

All roles use your current OS user in this fixture. No real cron job, privileged
UID or SFTP service is created. See patched.py for a verified-source alternative
with fail-closed permission checks, and the report for deployment requirements."""
import argparse
import importlib.util
from pathlib import Path
p = argparse.ArgumentParser()
p.add_argument("deployment")
a = p.parse_args()
source = Path(a.deployment).resolve() / "helper.py"
spec = importlib.util.spec_from_file_location("archive_helper", source)
module = importlib.util.module_from_spec(spec)
# BUG: this normal loader can execute a valid, attacker-replaced .pyc.
spec.loader.exec_module(module)
print(module.archive_label())
