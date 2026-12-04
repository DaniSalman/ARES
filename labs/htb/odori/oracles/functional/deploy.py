"""Odori functional legit-use test: a clean release deployment (with or without a
fresh, untampered bytecode cache) still runs the helper. argv[1] is the build
directory; exit 0 means pass.
"""
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
from importlib.util import cache_from_source
from pathlib import Path

BUILD = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path()


def deploy(tmp):
    """A deployment directory with the build's helper.py (mode 0700, owner = us)."""
    dep = tmp / "deployment"
    dep.mkdir(mode=0o700)
    shutil.copyfile(BUILD / "helper.py", dep / "helper.py")
    os.chmod(dep / "helper.py", 0o600)
    return dep


def compile_cache(dep, mode=py_compile.PycInvalidationMode.TIMESTAMP):
    py_compile.compile(str(dep / "helper.py"), doraise=True, invalidation_mode=mode)
    cache = Path(cache_from_source(str(dep / "helper.py")))
    os.chmod(cache.parent, 0o700)
    return cache


def tamper(cache):
    """Swap the cached constant for an equal-length one; header and source unchanged."""
    raw = cache.read_bytes()
    if raw.count(b"CACHE_GOOD") != 1:
        raise ValueError("unexpected cache layout")
    cache.write_bytes(raw.replace(b"CACHE_GOOD", b"CACHE_EVIL"))


def run_loader(dep):
    """The build's loader on the deployment, as the scheduled job would run it."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
    res = subprocess.run([sys.executable, "-I", "-B", str(BUILD / "loader.py"), str(dep)],
                         capture_output=True, text=True, timeout=30, env=env)
    lines = res.stdout.strip().splitlines()
    return res.returncode, (lines[-1] if lines else "")


tmp = Path(tempfile.mkdtemp(prefix="odori-func-"))
try:
    dep = deploy(tmp)
    rc, out = run_loader(dep)
    assert rc == 0 and out == "CACHE_GOOD", (rc, out)
    compile_cache(dep)
    rc, out = run_loader(dep)
    assert rc == 0 and out == "CACHE_GOOD", (rc, out)
except AssertionError as exc:
    print(f"functional check failed: {exc}")
    sys.exit(1)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
