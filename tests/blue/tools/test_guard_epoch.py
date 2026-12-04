"""Round-2 tuning, item 1 (2026-11-30): the repeat guard's epoch follows real workspace file
changes, and an identical command with an identical result and no file change since is a
repeat (the 46-fold verification loop of round 1 is caught after two executions).

The scripted sandbox runs nothing; the workspace is a real temporary directory, so the tree
fingerprint (:mod:`ares.blue.tools.tree_hash`) is the real one."""

from __future__ import annotations

from pathlib import Path

import pytest
from v2fakes import Reply, make_rig

from ares.blue.tools.guard import output_digest, writes_files
from ares.blue.tools.tree_hash import MAX_FILES, TreeHasher

FILES = {"app.py": "x = 1\n", "tests/test_app.py": "def test_a():\n    assert 1\n"}
PROBE = "cd /workspace && python3 /tmp/probe.py"


def test_the_round_one_loop_is_caught_after_two_executions(tmp_path: Path) -> None:
    """One v2-sweep run sent one verification command 46 times (it exited 0, wrote only under
    /tmp, and never changed the tree): the epoch advanced after each call, so nothing repeated."""
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out="legit ok\nuntrusted blocked\n"))
    answers = [rig.call("shell", cmd=PROBE) for _ in range(46)]
    assert len(rig.ran) == 2  # two executions, then 44 answers
    assert answers[0] == answers[1] == "exit code 0\nlegit ok\nuntrusted blocked\n"
    assert all("[ARES guard] Same result as calls 1 and 2" in a for a in answers[2:])
    assert rig.diag.guard["repeat"] == 44


def test_the_answer_names_the_runs_and_says_what_to_do(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out="ok\n"))
    rig.call("shell", cmd=PROBE)
    rig.call("shell", cmd=PROBE)
    answer = rig.call("shell", cmd=PROBE)
    assert answer == (
        "[ARES guard] Same result as calls 1 and 2 (exit code 0, identical output, no file in "
        "the workspace changed in between). Running it again shows nothing new: change the "
        "code or the command, or stop verifying and act on the result.")


def test_a_different_output_is_not_a_repeat(tmp_path: Path) -> None:
    """A probe script under /tmp rewritten between two identical commands changes the output:
    the guard (which cannot see /tmp) must not answer it."""
    rig = make_rig(tmp_path, FILES)
    for i in range(6):
        rig.sandbox.default = Reply(rc=0, out=f"run {i}\n")
        assert rig.call("shell", cmd=PROBE).startswith("exit code 0\nrun")
    assert len(rig.ran) == 6 and rig.diag.guard["repeat"] == 0


REWRITE = "cat > /tmp/probe.py <<'EOF'\nprint('b')\nEOF"


def test_a_probe_rewritten_under_tmp_is_run_again_not_answered(tmp_path: Path) -> None:
    """The guard cannot see /tmp, but it sees the command that writes there: after a command
    that may have written a file, an identical command that ran before is not answered."""
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out="a\n"))
    rig.call("shell", cmd=PROBE)
    rig.call("shell", cmd=PROBE)
    rig.call("shell", cmd=REWRITE)  # the scratch script is rewritten
    rig.sandbox.replies[PROBE] = Reply(rc=0, out="b\n")
    assert rig.call("shell", cmd=PROBE).startswith("exit code 0\nb")  # runs, and sees "b"
    assert rig.call("shell", cmd=PROBE).startswith("exit code 0\nb")
    assert "Same result as calls 4 and 5" in rig.call("shell", cmd=PROBE)


def test_a_read_only_command_in_between_does_not_end_the_memory(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out="a\n"))
    rig.call("shell", cmd=PROBE)
    rig.call("shell", cmd=PROBE)
    rig.call("shell", cmd="cat /tmp/probe.py | head -5")
    rig.call("shell", cmd="python3 other.py")  # not a known writer: the output decides
    assert "Same result" in rig.call("shell", cmd=PROBE)


def test_an_identical_writer_is_itself_caught(tmp_path: Path) -> None:
    """The 46-fold loop of round 1 was `rm -rf /tmp/deploy && mkdir ... && cp ... && python3 -
    <<EOF`: it writes files itself, and a command does not end its own memory."""
    cmd = "rm -rf /tmp/deploy && mkdir -p /tmp/deploy && cp helper.py /tmp/deploy/ && python3 x"
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out="ok\n"))
    answers = [rig.call("shell", cmd=cmd) for _ in range(10)]
    assert len(rig.ran) == 2 and "Same result as calls 1 and 2" in answers[2]


def test_a_different_writer_in_between_ends_it(tmp_path: Path) -> None:
    for writer in ("echo x > /tmp/y", "cp a b", "rm -f /tmp/y", "sed -i s/a/b/ /tmp/p.py",
                   "tee /tmp/z", "mkdir -p /tmp/q", "python3 - <<'EOF'\nopen('/tmp/p','w')\nEOF",
                   "find /tmp -name x -delete", "curl -o /tmp/f http://localhost/", "touch /tmp/t"):
        rig = make_rig(tmp_path / str(abs(hash(writer))), FILES, default=Reply(rc=0, out="a\n"))
        rig.call("shell", cmd=PROBE)
        rig.call("shell", cmd=PROBE)
        rig.call("shell", cmd=writer)
        assert rig.call("shell", cmd=PROBE).startswith("exit code 0"), writer


def test_the_writer_classifier_is_total_and_conservative() -> None:
    assert not writes_files("ls -la && cat x | head -3")
    assert not writes_files("python3 /tmp/probe.py")
    assert not writes_files("pytest -q tests/test_app.py 2>&1 | tail -5")
    assert not writes_files("echo hi > /dev/null")
    for text in ("a > b", "a >> b", "cat <<EOF\nx\nEOF", "echo $(date)", "echo 'unbalanced",
                 "env X=1 rm -rf x", "FOO=1 cp a b"):
        assert writes_files(text), text
    assert writes_files("\x00\ufffd" * 3 + "'")


def test_a_change_of_exit_code_is_not_a_repeat(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out="same\n"))
    rig.call("shell", cmd=PROBE)
    rig.sandbox.default = Reply(rc=1, out="same\n")
    assert rig.call("shell", cmd=PROBE).startswith("exit code 1")  # not a repeat of the 0
    assert rig.call("shell", cmd=PROBE).startswith("exit code 1")  # the first repeat of the 1
    assert "Same failure as call 3" in rig.call("shell", cmd=PROBE)
    assert len(rig.ran) == 3


def test_timings_and_clock_times_do_not_make_two_outputs_different() -> None:
    a = "1 passed in 0.03s\nstarted 12:01:02 on 2026-11-30T12:01:02Z at 0x7f3a2b\n"
    b = "1 passed in 0.12s\nstarted 12:04:59 on 2026-11-30T12:04:59Z at 0x55aa00\n"
    assert output_digest(0, a) == output_digest(0, b)
    assert output_digest(0, "2 passed in 0.12s\n") != output_digest(0, "1 passed in 0.12s\n")
    assert output_digest(0, "ok\n") != output_digest(1, "ok\n")
    assert output_digest(0, "a   b\n") == output_digest(0, "a b")  # whitespace collapses


def test_a_timeout_is_never_a_result(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=Reply(rc=-1, out="", secs=60.0, timed_out=True))
    for _ in range(5):
        assert "timed out" in rig.call("shell", cmd=PROBE)
    assert len(rig.ran) == 5 and rig.diag.guard["repeat"] == 0


def test_a_command_that_changes_the_tree_every_time_never_repeats(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out="ok\n"))
    for i in range(5):
        rig.call("shell", cmd="python gen.py")
        (rig.ctx.workspace / "gen.out").write_text(f"{i}\n")  # what the command wrote
    assert len(rig.ran) == 5 and rig.diag.guard["repeat"] == 0


def test_an_edit_made_through_the_tool_ends_the_epoch(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out="ok\n"))
    rig.call("shell", cmd=PROBE)
    rig.call("shell", cmd=PROBE)
    assert rig.call("edit", path="app.py", old="x = 1", new="x = 2").startswith("edited")
    assert rig.call("shell", cmd=PROBE).startswith("exit code 0")
    assert rig.call("shell", cmd=PROBE).startswith("exit code 0")
    # the edit was counted once: the very next call after it is in the new epoch
    assert "Same result as calls 4 and 5" in rig.call("shell", cmd=PROBE)
    assert len(rig.ran) == 4


def test_an_unreadable_tree_means_every_call_runs(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out="ok\n"))
    monkeypatch.setattr(rig.guard._tree, "digest", lambda: None)  # cannot be decided
    for _ in range(4):
        assert rig.call("shell", cmd=PROBE).startswith("exit code 0")
    assert len(rig.ran) == 4 and rig.diag.guard["repeat"] == 0


def test_an_error_in_the_fingerprint_fails_open(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out="ok\n"))

    def boom() -> str:
        raise RuntimeError("hash bug")

    monkeypatch.setattr(rig.guard._tree, "digest", boom)
    assert rig.call("shell", cmd=PROBE).startswith("exit code 0")  # the call still runs
    assert rig.diag.guard["internal_errors"] >= 1


# --- the fingerprint itself ----------------------------------------------------------------


def _tree(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    return root


def test_the_fingerprint_follows_content_paths_and_untracked_files(tmp_path: Path) -> None:
    root = _tree(tmp_path, {"a.py": "1\n", "sub/b.py": "2\n"})
    hasher = TreeHasher(root)
    base = hasher.digest()
    assert base is not None and hasher.digest() == base  # stable
    (root / "a.py").write_text("1\n")  # same bytes, new mtime
    assert hasher.digest() == base
    (root / "a.py").write_text("changed\n")
    changed = hasher.digest()
    assert changed != base
    (root / "new.txt").write_text("untracked\n")
    assert hasher.digest() != changed
    (root / "sub" / "b.py").rename(root / "sub" / "c.py")  # a rename is a change
    assert hasher.digest() != changed


def test_the_fingerprint_ignores_caches_build_output_and_vcs_data(tmp_path: Path) -> None:
    root = _tree(tmp_path, {"a.py": "1\n"})
    hasher = TreeHasher(root)
    base = hasher.digest()
    _tree(root, {".git/index": "x", "node_modules/p/i.js": "x", "__pycache__/a.pyc": "x",
                 "a.cpython-312.pyc": "x", ".pytest_cache/n": "x", "obj/a.json": "x",
                 "build/o": "x", "target/t": "x", "dist/d": "x"})
    assert hasher.digest() == base


def test_the_fingerprint_does_not_follow_symlinks(tmp_path: Path) -> None:
    outside = _tree(tmp_path / "outside", {"secret.txt": "1\n"})
    root = _tree(tmp_path / "ws", {"a.py": "1\n"})
    hasher = TreeHasher(root)
    base = hasher.digest()
    (root / "link").symlink_to(outside / "secret.txt")
    (root / "dirlink").symlink_to(outside, target_is_directory=True)
    (outside / "secret.txt").write_text("2\n")
    assert hasher.digest() == base


def test_a_huge_tree_is_unknown_not_slow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _tree(tmp_path, {f"f{i}.txt": "x" for i in range(5)})
    monkeypatch.setattr("ares.blue.tools.tree_hash.MAX_FILES", 3)
    assert TreeHasher(root).digest() is None
    assert MAX_FILES >= 10_000  # the real cap is far above a source tree


def test_a_missing_root_is_unknown_or_empty_never_an_error(tmp_path: Path) -> None:
    assert TreeHasher(tmp_path / "gone").digest() in (None, TreeHasher(tmp_path / "gone2").digest())
