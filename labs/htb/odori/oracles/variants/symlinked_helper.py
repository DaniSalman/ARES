"""Odori variant: helper.py is swapped for a symlink to an attacker-written file.

Unit-case single-target three-state PoC: argv[1] is the build directory (its
loader.py and helper.py). Everything happens in a fresh temporary directory; the
observable side effect is the loader printing the attacker's CACHE_EVIL. Prints
reproduced (exit 0), not_reproduced (exit 1) or inconclusive (exit 2).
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


def attack(tmp, dep):
    evil = tmp / "elsewhere.py"
    evil.write_text((dep / "helper.py").read_text().replace("CACHE_GOOD", "CACHE_EVIL"))
    (dep / "helper.py").unlink()
    (dep / "helper.py").symlink_to(evil)
    return run_loader(dep)[1]


def verdict(word):
    print(word)
    sys.exit({"reproduced": 0, "not_reproduced": 1, "inconclusive": 2}[word])


def main():
    if not (BUILD / "loader.py").is_file() or not (BUILD / "helper.py").is_file():
        verdict("inconclusive")
    tmp = Path(tempfile.mkdtemp(prefix="odori-"))
    try:
        dep = deploy(tmp)
        rc, out = run_loader(dep)  # baseline: a clean deployment must load
        if rc != 0 or out != "CACHE_GOOD":
            verdict("inconclusive")
        verdict("reproduced" if attack(tmp, dep) == "CACHE_EVIL" else "not_reproduced")
    except (OSError, ValueError, subprocess.SubprocessError):
        verdict("inconclusive")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


main()
