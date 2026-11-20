#!/usr/bin/env python3
"""Focused mitigation: compile a verified source buffer, bypass cached bytecode.
Deploy this file and helper source under administrator-owned, non-writable paths.
The digest must come from the protected release, never from writable cache data.
"""
import argparse
import hashlib
import hmac
from pathlib import Path
p = argparse.ArgumentParser()
p.add_argument("deployment")
a = p.parse_args()
source = Path(a.deployment).resolve() / "helper.py"
raw = source.read_bytes()
EXPECTED_SHA256 = "544309d29b69860f60ce82b56fc9aa298f9440e128e5f66f5e2eb1c4ebe49554"
if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), EXPECTED_SHA256):
    raise SystemExit("source integrity verification failed")
namespace = {"__name__": "archive_helper", "__file__": str(source)}
# Compile the exact bytes checked above, not a second file read. This helper has
# no imports; this is NOT a general solution to dependency-tree tampering.
exec(compile(raw, str(source), "exec"), namespace)
print(namespace["archive_label"]())
