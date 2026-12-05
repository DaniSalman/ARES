"""Publish an operator-approved, committed set of defensive fixes to GitHub."""

from __future__ import annotations

import json
import os
import re
import subprocess  # noqa: S404 - fixed git and gh invocations, never a shell
from dataclasses import dataclass
from pathlib import Path
from time import sleep
from typing import Any

_SHA = re.compile(r"[0-9a-f]{40}")
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")
_GITHUB_URL = re.compile(
    r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"([A-Za-z0-9-]{1,39})/([A-Za-z0-9_.-]{1,104})"
)


class PullRequestError(RuntimeError):
    """The requested publication cannot safely proceed."""


@dataclass(frozen=True)
class ReviewSelection:
    base: str
    base_commit: str
    head: str
    head_commit: str


@dataclass(frozen=True)
class PullRequestResult:
    url: str
    mergeable: bool | None
    github_state: str


def _github_repo(url: str) -> str:
    match = _GITHUB_URL.fullmatch(url)
    if match:
        name = match[2].removesuffix(".git")
        if name and name not in {".", ".."} and len(name) <= 100:
            return f"{match[1]}/{name}"
    raise PullRequestError("Configure origin with a GitHub repository URL.")


def _ref(branch: str) -> str:
    return f"refs/heads/{branch}"


class PullRequestPublisher:
    """Manage GitHub refs and a PR without switching branches or editing the worktree."""

    def __init__(self, root: Path, selection: ReviewSelection) -> None:
        self.root = root
        self.selection = selection

    def _run(
        self,
        *argv: str,
        accepted: tuple[int, ...] = (0,),
        stdin: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        try:
            result = subprocess.run(  # noqa: S603 - executable and arguments are structured
                argv,
                cwd=self.root,
                env={
                    **os.environ,
                    "GIT_TERMINAL_PROMPT": "0",
                    "GIT_NO_REPLACE_OBJECTS": "1",
                    "GIT_OPTIONAL_LOCKS": "0",
                    "GH_PROMPT_DISABLED": "1",
                },
                input=stdin,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PullRequestError(f"{argv[0]} could not complete: {exc}") from exc
        if result.returncode not in accepted:
            details = result.stderr.strip() or result.stdout.strip() or "no diagnostic"
            raise PullRequestError(f"{argv[0]} failed: {details[:800]}")
        return result

    def _git(self, *args: str) -> str:
        return self._run("git", *args).stdout.strip()

    def _api(self, *args: str, payload: dict[str, Any] | None = None) -> Any:
        if payload is None:
            result = self._run("gh", "api", "--hostname", "github.com", *args)
        else:
            result = self._run(
                "gh", "api", "--hostname", "github.com", *args, "--input", "-",
                stdin=json.dumps(payload),
            )
        try:
            return json.loads(result.stdout)
        except ValueError as exc:
            raise PullRequestError("GitHub CLI returned an invalid response.") from exc

    def _refs(self, remote: str) -> dict[str, str]:
        s = self.selection
        output = self._git("ls-remote", "--heads", remote, _ref(s.base), _ref(s.head))
        return {ref: oid for oid, ref in (line.split("\t", 1) for line in output.splitlines())}

    def _check_refs(self, remote: str, *, require_head: bool = False) -> bool:
        s = self.selection
        refs = self._refs(remote)
        if _ref(s.base) not in refs:
            raise PullRequestError(f"Base branch {s.base} does not exist on origin.")
        if refs[_ref(s.base)] != s.base_commit:
            raise PullRequestError(f"Base branch {s.base} moved. Rebase and re-test the fixes.")
        remote_head = refs.get(_ref(s.head))
        if remote_head is not None and remote_head != s.head_commit:
            raise PullRequestError(f"Head branch {s.head} already points at another commit.")
        if require_head and remote_head is None:
            raise PullRequestError(f"Head branch {s.head} is no longer on origin.")
        return remote_head is not None

    def prepare(self) -> tuple[str, str, bool]:
        """Check the exact reviewed revision against origin without writing."""
        s = self.selection
        if s.base.casefold() == s.head.casefold():
            raise PullRequestError("Base and head must be different branches.")
        for branch in (s.base, s.head):
            if not _BRANCH.fullmatch(branch):
                raise PullRequestError(f"Invalid branch name: {branch!r}")
            self._git("check-ref-format", _ref(branch))
        for commit in (s.base_commit, s.head_commit):
            if not _SHA.fullmatch(commit):
                raise PullRequestError("Use full 40-character lowercase Git commit hashes.")
            if self._git("cat-file", "-t", commit) != "commit":
                raise PullRequestError(f"{commit} does not refer to a local commit.")
        if self._git("status", "--porcelain=v1", "--untracked-files=normal"):
            raise PullRequestError("Use a clean worktree with the reviewed fixes committed.")
        if self._run(
            "git", "merge-base", "--is-ancestor", s.base_commit, s.head_commit, accepted=(0, 1),
        ).returncode != 0:
            raise PullRequestError("The reviewed head must descend from the reviewed base.")
        if self._run(
            "git", "diff", "--quiet", s.base_commit, s.head_commit, "--", accepted=(0, 1),
        ).returncode == 0:
            raise PullRequestError("The reviewed head contains no changes relative to the base.")

        remote = "origin"
        return self._origin_repo(remote), remote, self._check_refs(remote)

    def _origin_repo(self, remote: str) -> str:
        reads = self._git("remote", "get-url", "--all", remote).splitlines()
        writes = self._git("remote", "get-url", "--push", "--all", remote).splitlines()
        if len(reads) != 1 or len(writes) != 1:
            raise PullRequestError("Origin must have one read URL and one push URL.")
        repo = _github_repo(reads[0])
        if _github_repo(writes[0]).casefold() != repo.casefold():
            raise PullRequestError("Origin read and push URLs must name the same repository.")
        # Reading and pushing by name prevents Git from rewriting an expanded URL again.
        return repo

    def _check_pr(self, pr: Any, repo: str) -> int:
        s = self.selection
        try:
            number = pr["number"]
            base = pr["base"]
            head = pr["head"]
            if not isinstance(number, int) or isinstance(number, bool) or number < 1:
                raise ValueError
            same_repo = (
                base["repo"]["full_name"].casefold() == repo.casefold()
                and head["repo"]["full_name"].casefold() == repo.casefold()
            )
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise PullRequestError("GitHub returned an invalid pull request record.") from exc
        url = f"https://github.com/{repo}/pull/{number}"
        if not same_repo or base.get("ref") != s.base or head.get("ref") != s.head:
            raise PullRequestError(f"Pull request uses a different repository or branch: {url}")
        if pr.get("state") != "open":
            raise PullRequestError(f"Use a new head branch. Its previous PR is closed: {url}")
        if base.get("sha") != s.base_commit or head.get("sha") != s.head_commit:
            raise PullRequestError(f"Pull request revisions no longer match review: {url}")
        return number

    def _existing(self, repo: str) -> int | None:
        owner = repo.split("/", 1)[0]
        pages = self._api(
            "--method", "GET", f"repos/{repo}/pulls",
            "-f", f"head={owner}:{self.selection.head}", "-f", "state=all",
            "--paginate", "--slurp",
        )
        if not isinstance(pages, list) or any(not isinstance(page, list) for page in pages):
            raise PullRequestError("GitHub returned an invalid pull request list.")
        matches = []
        for page in pages:
            for pr in page:
                if not isinstance(pr, dict):
                    raise PullRequestError("GitHub returned an invalid pull request list.")
                head = pr.get("head") or {}
                if not isinstance(head, dict):
                    raise PullRequestError("GitHub returned an invalid pull request list.")
                source = head.get("repo") or {}
                if not isinstance(source, dict):
                    raise PullRequestError("GitHub returned an invalid pull request list.")
                if (
                    head.get("ref") == self.selection.head
                    and str(source.get("full_name", "")).casefold() == repo.casefold()
                ):
                    matches.append(pr)
        if len(matches) > 1:
            raise PullRequestError("This head branch has multiple pull requests. Use a fresh name.")
        return self._check_pr(matches[0], repo) if matches else None

    def _push(self, remote: str, repo: str) -> None:
        s = self.selection
        remote_ref = _ref(s.head)
        if self._origin_repo(remote).casefold() != repo.casefold():
            raise PullRequestError("Origin changed after preparation. Verify the repository.")
        if self._check_refs(remote):
            return
        for name in ("pre-push", "reference-transaction"):
            hook = Path(self._git("rev-parse", "--git-path", f"hooks/{name}"))
            if (self.root / hook).is_file():
                raise PullRequestError(
                    f"A {name} hook is configured. Push the reviewed branch manually."
                )
        mirror = self._run(
            "git", "config", "--type=bool", "--get", f"remote.{remote}.mirror", accepted=(0, 1),
        )
        if mirror.stdout.strip() == "true":
            raise PullRequestError("Origin has mirror pushes enabled. Use a non-mirror worktree.")
        try:
            self._git(
                "push", "--no-follow-tags", "--recurse-submodules=no",
                f"--force-with-lease={remote_ref}:", remote, f"{s.head_commit}:{remote_ref}",
            )
        except PullRequestError:
            if not self._check_refs(remote):
                raise

    def publish(self, title: str, body: str = "", *, draft: bool = False) -> PullRequestResult:
        """Open or resume a PR for the selected commits, without merging it.

        ``draft`` opens a new PR as a draft (review-first publication, §15.2); it
        applies only when the PR is first created, never to a resumed one, and
        never turns a mergeable PR into an approved, tested or merged one.
        """
        title = title.strip()
        if not title or len(title) > 256:
            raise PullRequestError("Supply a title of 1 to 256 characters.")
        repo, remote, has_head = self.prepare()
        s = self.selection

        number = self._existing(repo)
        if number is None:
            if not has_head:
                self._push(remote, repo)
            self._check_refs(remote, require_head=True)
            payload: dict[str, Any] = {
                "title": title, "body": body, "base": s.base, "head": s.head,
            }
            if draft:
                payload["draft"] = True
            try:
                pr = self._api("--method", "POST", f"repos/{repo}/pulls", payload=payload)
            except PullRequestError:
                number = self._existing(repo)
                if number is None:
                    raise
            else:
                number = self._check_pr(pr, repo)

        url = f"https://github.com/{repo}/pull/{number}"
        state = "unknown"
        for attempt in range(6):
            try:
                pr = self._api("--method", "GET", f"repos/{repo}/pulls/{number}")
                self._check_pr(pr, repo)
                mergeable = pr.get("mergeable")
                state = pr.get("mergeable_state") or "unknown"
                if mergeable is not None:
                    if not isinstance(mergeable, bool):
                        raise PullRequestError("GitHub returned an invalid mergeability status.")
                    self._check_refs(remote, require_head=True)
                    return PullRequestResult(url, mergeable, str(state))
                if attempt < 5:
                    sleep(2)
                else:
                    self._check_refs(remote, require_head=True)
            except PullRequestError as exc:
                raise PullRequestError(f"Could not verify {url}: {exc}") from exc
        return PullRequestResult(url, None, str(state))
