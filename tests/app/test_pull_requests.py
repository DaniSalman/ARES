import json
import subprocess
from collections.abc import Callable, Iterator
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from ares.app import pull_requests
from ares.app.pull_requests import (
    PullRequestError,
    PullRequestPublisher,
    ReviewSelection,
    _github_repo,
)
from ares.cli import main

GITHUB = "https://github.com/example/defensive.git"
REPO = "example/defensive"
URL = f"https://github.com/{REPO}/pull/7"


def git(path: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603 - controlled Git fixture commands
        ["git", *args],  # noqa: S607 - resolve the user's installed Git
        cwd=path, capture_output=True, text=True, check=True,
    ).stdout.strip()


class LocalPublisher(PullRequestPublisher):
    """Use a disposable bare Git origin and fake only the GitHub REST responses."""

    def __init__(self, root: Path, bare: Path, selection: ReviewSelection) -> None:
        super().__init__(root, selection)
        self.bare = bare
        self.created = 0
        self.pushes = 0
        self.pr: dict[str, Any] | None = None
        self.mergeability: Iterator[bool | None] = iter(())
        self.before_push: Callable[[], None] = lambda: None
        self.after_create: Callable[[dict[str, Any]], None] = lambda _pr: None

    def _run(
        self,
        *argv: str,
        accepted: tuple[int, ...] = (0,),
        stdin: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if argv[0] == "git":
            if argv[1] == "push":
                self.pushes += 1
                self.before_push()
            if argv[1] in ("ls-remote", "push"):
                assert "origin" in argv and GITHUB not in argv
                argv = tuple("fixture-origin" if arg == "origin" else arg for arg in argv)
            return super()._run(*argv, accepted=accepted, stdin=stdin)

        assert argv[:4] == ("gh", "api", "--hostname", "github.com")
        method = argv[argv.index("--method") + 1]
        endpoint = next(arg for arg in argv if arg.startswith("repos/"))
        if method == "POST":
            assert endpoint == f"repos/{REPO}/pulls"
            assert argv[-2:] == ("--input", "-")
            assert stdin is not None
            payload = json.loads(stdin)
            self.created += 1
            self.pr = {
                "number": 7,
                "state": "open",
                "base": {
                    "ref": payload["base"],
                    "sha": git(self.bare, "rev-parse", f'refs/heads/{payload["base"]}'),
                    "repo": {"full_name": REPO},
                },
                "head": {
                    "ref": payload["head"],
                    "sha": git(self.bare, "rev-parse", f'refs/heads/{payload["head"]}'),
                    "repo": {"full_name": REPO},
                },
                "body": payload["body"],
            }
            self.after_create(self.pr)
            answer: Any = self.pr
        elif endpoint.endswith("/pulls"):
            assert "--paginate" in argv and "--slurp" in argv
            assert f"head=example:{self.selection.head}" in argv
            answer = [[self.pr] if self.pr else []]
        else:
            assert endpoint == f"repos/{REPO}/pulls/7" and self.pr
            answer = {
                **self.pr,
                "mergeable": next(self.mergeability, True),
                "mergeable_state": "blocked",
            }
        return subprocess.CompletedProcess(argv, 0, json.dumps(answer), "")


@pytest.fixture
def publisher(tmp_path: Path) -> LocalPublisher:
    root = tmp_path / "work"
    root.mkdir()
    bare = tmp_path / "origin.git"
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    git(tmp_path, "init", "--bare", str(bare))
    git(root, "init", "-b", "integration")
    git(root, "config", "core.hooksPath", str(hooks))
    git(root, "config", "user.name", "ARES test")
    git(root, "config", "user.email", "test@example.invalid")
    path = root / "README.md"
    path.write_text("Original example\n", encoding="utf-8")
    git(root, "add", "README.md")
    git(root, "commit", "-m", "base")
    base = git(root, "rev-parse", "HEAD")
    git(root, "push", str(bare), "HEAD:refs/heads/integration")
    git(root, "remote", "add", "origin", GITHUB)
    git(root, "remote", "add", "fixture-origin", str(bare))
    path.write_text("Reviewed defensive fix\n", encoding="utf-8")
    git(root, "commit", "-am", "reviewed change")
    head = git(root, "rev-parse", "HEAD")
    selection = ReviewSelection("integration", base, "integration-ARES", head)
    return LocalPublisher(root, bare, selection)


def test_one_reviewed_set_opens_a_pr_to_the_tested_branch(publisher: LocalPublisher) -> None:
    s = publisher.selection
    assert publisher.prepare() == (REPO, "origin", False)
    assert publisher.pushes == 0 and publisher.created == 0

    result = publisher.publish("Reviewed fixes", "Verification completed.\n\nAll checks passed.")
    assert result.url == URL and result.mergeable is True and result.github_state == "blocked"
    assert publisher.pr and publisher.pr["base"]["ref"] == "integration"
    assert publisher.pr["body"].endswith("\n\nAll checks passed.")
    assert git(publisher.bare, "rev-parse", f"refs/heads/{s.head}") == s.head_commit
    assert git(publisher.bare, "rev-parse", "refs/heads/integration") == s.base_commit
    assert git(publisher.root, "branch", "--show-current") == "integration"
    assert not git(publisher.root, "status", "--porcelain")

    assert publisher.publish("Reviewed fixes").url == URL
    assert publisher.pushes == 1 and publisher.created == 1


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"head": "integration"}, "different branches"),
        ({"head": "../bad-branch"}, "Invalid branch"),
        ({"head_commit": "HEAD"}, "full 40-character"),
        ({"base": "missing"}, "does not exist"),
    ],
)
def test_rejects_invalid_selections(
    publisher: LocalPublisher, change: dict[str, str], error: str,
) -> None:
    publisher.selection = replace(publisher.selection, **change)
    with pytest.raises(PullRequestError, match=error):
        publisher.publish("Reviewed fixes")
    assert not publisher.pushes and not publisher.created


def test_rejects_dirty_worktree_and_empty_comparison(publisher: LocalPublisher) -> None:
    file = publisher.root / "draft.txt"
    file.write_text("Uncommitted work", encoding="utf-8")
    with pytest.raises(PullRequestError, match="clean worktree"):
        publisher.prepare()
    file.unlink()
    publisher.selection = replace(publisher.selection, head_commit=publisher.selection.base_commit)
    with pytest.raises(PullRequestError, match="no changes"):
        publisher.prepare()


def test_base_advancement_does_not_publish(publisher: LocalPublisher) -> None:
    git(publisher.root, "push", str(publisher.bare), "HEAD:refs/heads/integration")
    with pytest.raises(PullRequestError, match="Base branch integration moved"):
        publisher.publish("Reviewed fixes")
    assert not publisher.pushes and not publisher.created


def test_push_collision_preserves_the_other_head(publisher: LocalPublisher) -> None:
    def create_other_head() -> None:
        git(
            publisher.root, "push", str(publisher.bare),
            f"{publisher.selection.base_commit}:refs/heads/integration-ARES",
        )

    publisher.before_push = create_other_head
    with pytest.raises(PullRequestError, match="already points at another commit"):
        publisher.publish("Reviewed fixes")
    assert publisher.created == 0
    assert git(
        publisher.bare, "rev-parse", "refs/heads/integration-ARES",
    ) == publisher.selection.base_commit


@pytest.mark.parametrize("name", ["pre-push", "reference-transaction"])
def test_does_not_run_existing_push_hooks(publisher: LocalPublisher, name: str) -> None:
    hook = publisher.root.parent / "hooks" / name
    hook.write_text("Intentionally unexecuted fixture", encoding="utf-8")
    with pytest.raises(PullRequestError, match=f"{name} hook is configured"):
        publisher.publish("Reviewed fixes")
    assert not publisher.pushes and not publisher.created


def test_checks_and_uses_the_named_origin_when_urls_can_be_rewritten(
    publisher: LocalPublisher,
) -> None:
    local = publisher.root
    alias = "https://alias.invalid/defensive.git"
    other = "https://github.com/example/other.git"
    git(local, "config", f"url.{GITHUB}.insteadOf", alias)
    git(local, "config", f"url.{other}.insteadOf", GITHUB)
    git(local, "remote", "set-url", "origin", alias)
    assert git(local, "remote", "get-url", "--push", "origin") == GITHUB
    assert git(local, "ls-remote", "--get-url", GITHUB) == other
    assert git(local, "ls-remote", "--get-url", "origin") == GITHUB
    assert publisher.publish("Reviewed fixes").url == URL


def test_origin_changes_after_preflight_stop_publication(
    publisher: LocalPublisher, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def change_origin(_repo: str) -> None:
        git(
            publisher.root, "remote", "set-url", "origin",
            "https://github.com/example/other.git",
        )

    monkeypatch.setattr(publisher, "_existing", change_origin)
    with pytest.raises(PullRequestError, match="Origin changed after preparation"):
        publisher.publish("Reviewed fixes")
    assert not publisher.pushes and not publisher.created


def test_base_advancement_between_lookup_and_push_leaves_no_head(
    publisher: LocalPublisher, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def move_base(_repo: str) -> None:
        git(publisher.root, "push", str(publisher.bare), "HEAD:refs/heads/integration")

    monkeypatch.setattr(publisher, "_existing", move_base)
    with pytest.raises(PullRequestError, match="Base branch integration moved"):
        publisher.publish("Reviewed fixes")
    assert publisher.pushes == 0 and publisher.created == 0
    assert git(publisher.bare, "branch", "--list", "integration-ARES") == ""


def test_remote_change_after_creation_is_reported_even_with_stale_github_metadata(
    publisher: LocalPublisher,
) -> None:
    def move_base(_record: dict[str, Any]) -> None:
        git(publisher.root, "push", str(publisher.bare), "HEAD:refs/heads/integration")

    publisher.after_create = move_base
    with pytest.raises(PullRequestError, match=r"Could not verify .*/pull/7: Base branch .* moved"):
        publisher.publish("Reviewed fixes")
    assert publisher.created == 1
    assert publisher.pr and publisher.pr["base"]["sha"] == publisher.selection.base_commit


def test_remote_mirror_config_is_rejected_before_pushing(publisher: LocalPublisher) -> None:
    git(publisher.root, "config", "remote.origin.mirror", "true")
    with pytest.raises(PullRequestError, match="mirror pushes enabled"):
        publisher.publish("Reviewed fixes")
    assert publisher.pushes == 0 and publisher.created == 0
    assert git(publisher.bare, "rev-parse", "integration") == publisher.selection.base_commit


def test_follow_tags_config_does_not_push_other_refs(publisher: LocalPublisher) -> None:
    git(publisher.root, "config", "push.followTags", "true")
    git(publisher.root, "tag", "-a", "local-only", "-m", "Local fixture tag")
    assert publisher.publish("Reviewed fixes").url == URL
    assert git(publisher.bare, "rev-parse", "integration") == publisher.selection.base_commit
    assert git(publisher.bare, "tag", "--list") == ""


def test_recovers_when_the_exact_head_was_already_pushed(publisher: LocalPublisher) -> None:
    selection = publisher.selection
    git(
        publisher.root, "push", str(publisher.bare),
        f"{selection.head_commit}:refs/heads/{selection.head}",
    )
    assert publisher.publish("Reviewed fixes").url == URL
    assert publisher.created == 1 and publisher.pushes == 0


def test_existing_pr_for_a_different_base_or_closed_pr_stops(publisher: LocalPublisher) -> None:
    publisher.publish("Reviewed fixes")
    assert publisher.pr
    original = deepcopy(publisher.pr)
    publisher.pr["base"]["ref"] = "main"
    with pytest.raises(PullRequestError, match="different repository or branch"):
        publisher.publish("Reviewed fixes")
    publisher.pr = original
    publisher.pr["state"] = "closed"
    with pytest.raises(PullRequestError, match="previous PR is closed"):
        publisher.publish("Reviewed fixes")
    assert publisher.created == 1


def test_retry_recovers_a_pr_created_during_a_failed_response(publisher: LocalPublisher) -> None:
    def timeout_after_creation(_record: dict[str, Any]) -> None:
        raise PullRequestError("GitHub request timed out")

    publisher.after_create = timeout_after_creation
    assert publisher.publish("Reviewed fixes").url == URL
    assert publisher.pushes == 1 and publisher.created == 1


@pytest.mark.parametrize("mergeable", [False, None])
def test_reports_conflicts_and_pending_status_without_claiming_success(
    publisher: LocalPublisher, monkeypatch: pytest.MonkeyPatch, mergeable: bool | None,
) -> None:
    monkeypatch.setattr(pull_requests, "sleep", lambda _: None)
    publisher.mergeability = iter([mergeable] * 6)
    result = publisher.publish("Reviewed fixes")
    assert result.url == URL and result.mergeable is mergeable
    assert publisher.created == 1


def test_base_drift_during_create_reports_the_pr_link(publisher: LocalPublisher) -> None:
    def move_base(record: dict[str, Any]) -> None:
        record["base"]["sha"] = publisher.selection.head_commit

    publisher.after_create = move_base
    with pytest.raises(PullRequestError, match=r"revisions no longer match review: .*/pull/7"):
        publisher.publish("Reviewed fixes")


def test_only_plain_github_origin_urls_are_accepted(publisher: LocalPublisher) -> None:
    assert _github_repo("git@github.com:example/defensive.git") == REPO
    with pytest.raises(PullRequestError, match="GitHub repository URL"):
        _github_repo("https://github.com.example.invalid/example/defensive.git")
    git(
        publisher.root, "remote", "set-url", "--push", "origin",
        "git@github.com:other/defensive.git",
    )
    with pytest.raises(PullRequestError, match="same repository"):
        publisher.prepare()


def test_cli_plans_without_publishing(
    publisher: LocalPublisher, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(pull_requests, "PullRequestPublisher", lambda *_: publisher)
    s = publisher.selection
    args = [
        "open-pr", "--base", s.base, "--base-commit", s.base_commit,
        "--head-commit", s.head_commit,
    ]
    assert main(args) == 0
    assert "create integration-ARES" in capsys.readouterr().out
    assert not publisher.pushes and not publisher.created
    assert main([*args, "--publish", "--title", "Reviewed fixes"]) == 0
    assert URL in capsys.readouterr().out



@pytest.mark.parametrize(
    ("base", "override", "expected"),
    [
        ("B", None, "B-ARES"),
        ("release/B", None, "release/B-ARES"),
        ("release/B", "release/verified", "release/verified"),
    ],
)
def test_cli_uses_the_ares_suffix_unless_overridden(
    publisher: LocalPublisher,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    base: str,
    override: str | None,
    expected: str,
) -> None:
    s = publisher.selection
    git(publisher.root, "push", str(publisher.bare), f"{s.base_commit}:refs/heads/{base}")

    def choose(_root: Path, selection: ReviewSelection) -> LocalPublisher:
        publisher.selection = selection
        return publisher

    monkeypatch.setattr(pull_requests, "PullRequestPublisher", choose)
    args = [
        "open-pr", "--base", base, "--base-commit", s.base_commit,
        "--head-commit", s.head_commit,
    ]
    if override is not None:
        args.extend(["--head", override])
    assert main([*args, "--publish", "--title", "Reviewed fixes"]) == 0
    assert URL in capsys.readouterr().out
    assert publisher.pr and publisher.pr["head"]["ref"] == expected
    assert publisher.pr["base"]["ref"] == base
    assert git(publisher.bare, "rev-parse", f"refs/heads/{base}") == s.base_commit
    assert git(publisher.bare, "rev-parse", f"refs/heads/{expected}") == s.head_commit
