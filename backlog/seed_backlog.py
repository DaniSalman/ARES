#!/usr/bin/env python3
"""Seed the ARES backlog (milestones + epics/stories/tasks) into GitHub.

Idempotent: issues are matched by exact title, so re-running does not create
duplicates. Sub-issue links (epic<-story, story<-task) are created via GraphQL.

Auth: reads a token from the GITHUB_TOKEN environment variable (the automatic
token in GitHub Actions has enough scope for issues + sub-issues in the same
repo). Run locally with a PAT that has `repo` scope.

Usage:
    GITHUB_TOKEN=... python backlog/seed_backlog.py \
        --repo DaniSalman/ARES --backlog backlog/backlog.yml [--dry-run]

Only depends on PyYAML + the standard library, so it runs anywhere.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

import yaml

API = "https://api.github.com"
GRAPHQL = "https://api.github.com/graphql"


class _ApiOnlyRedirects(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only within the GitHub API: urllib would otherwise re-send the
    Authorization header to wherever the redirect points."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        if not newurl.startswith(API + "/"):
            raise urllib.error.HTTPError(newurl, code, f"refusing a redirect off {API}/",
                                         headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_ApiOnlyRedirects)


class GitHub:
    def __init__(self, token: str, repo: str, dry_run: bool = False) -> None:
        self.token = token
        self.owner, self.name = repo.split("/", 1)
        self.repo = repo
        self.dry_run = dry_run

    # --- low-level REST / GraphQL ---
    def _req(self, method: str, url: str, body: dict | None = None) -> dict:
        # The token goes only to the GitHub API (semgrep dynamic-urllib-use, 2026-11-24).
        if not url.startswith(API + "/"):
            raise ValueError(f"refusing a request outside {API}/: {url}")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)  # noqa: S310 - github api https only
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("User-Agent", "ares-backlog-seeder")
        if data:
            req.add_header("Content-Type", "application/json")
        for attempt in range(4):
            try:
                # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected  # noqa: E501
                with _OPENER.open(req) as resp:  # noqa: S310 (checked above: github api only)
                    return json.loads(resp.read() or "{}")
            except urllib.error.HTTPError as exc:
                if exc.code in (403, 429) and attempt < 3:  # rate limit backoff
                    time.sleep(2 ** attempt * 5)
                    continue
                detail = exc.read().decode(errors="replace")
                raise RuntimeError(f"{method} {url} -> {exc.code}: {detail}") from exc
        raise RuntimeError(f"{method} {url} failed after retries")

    def graphql(self, query: str, variables: dict) -> dict:
        return self._req("POST", GRAPHQL, {"query": query, "variables": variables})

    # --- milestones ---
    def existing_milestones(self) -> dict[str, int]:
        out: dict[str, int] = {}
        page = 1
        while True:
            items = self._req(
                "GET", f"{API}/repos/{self.repo}/milestones?state=all&per_page=100&page={page}"
            )
            if not items:
                break
            for m in items:
                out[m["title"]] = m["number"]
            page += 1
        return out

    def ensure_milestone(self, title: str, description: str, cache: dict[str, int]) -> int | None:
        if title in cache:
            return cache[title]
        if self.dry_run:
            print(f"[dry-run] create milestone {title!r}")
            return None
        m = self._req(
            "POST", f"{API}/repos/{self.repo}/milestones",
            {"title": title, "description": description},
        )
        cache[title] = m["number"]
        print(f"  + milestone {title!r} (#{m['number']})")
        return m["number"]

    # --- issues ---
    def existing_issues(self) -> dict[str, dict]:
        """Map title -> {number, node_id}. Includes open + closed."""
        out: dict[str, dict] = {}
        page = 1
        while True:
            items = self._req(
                "GET", f"{API}/repos/{self.repo}/issues?state=all&per_page=100&page={page}"
            )
            if not items:
                break
            for it in items:
                if "pull_request" in it:
                    continue
                out[it["title"]] = {"number": it["number"], "node_id": it["node_id"]}
            page += 1
        return out

    def ensure_issue(
        self,
        title: str,
        body: str,
        labels: list[str],
        milestone: int | None,
        cache: dict[str, dict],
    ) -> dict | None:
        if title in cache:
            return cache[title]
        if self.dry_run:
            print(f"[dry-run] create issue {title!r} labels={labels} milestone={milestone}")
            return None
        payload: dict = {"title": title, "body": body, "labels": labels}
        if milestone is not None:
            payload["milestone"] = milestone
        it = self._req("POST", f"{API}/repos/{self.repo}/issues", payload)
        rec = {"number": it["number"], "node_id": it["node_id"]}
        cache[title] = rec
        print(f"  + issue #{it['number']}: {title}")
        time.sleep(0.5)  # be gentle with secondary rate limits
        return rec

    def link_sub_issue(self, parent_node: str, child_node: str) -> None:
        if self.dry_run:
            print(f"[dry-run] link sub-issue {child_node} under {parent_node}")
            return
        query = (
            "mutation($p:ID!,$c:ID!){addSubIssue(input:{issueId:$p,subIssueId:$c})"
            "{issue{number}}}"
        )
        try:
            res = self.graphql(query, {"p": parent_node, "c": child_node})
            if "errors" in res:
                # Already linked, or sub-issues not enabled — non-fatal.
                print(f"    (sub-issue link skipped: {res['errors'][0].get('message','?')})")
        except RuntimeError as exc:
            print(f"    (sub-issue link skipped: {exc})")


def seed(gh: GitHub, backlog: dict) -> None:
    ms_cache = {} if gh.dry_run else gh.existing_milestones()
    for m in backlog.get("milestones", []):
        gh.ensure_milestone(m["title"], m.get("description", ""), ms_cache)

    issue_cache = {} if gh.dry_run else gh.existing_issues()

    def ms_number(name: str | None) -> int | None:
        return ms_cache.get(name) if name else None

    for epic in backlog.get("epics", []):
        print(f"Epic: {epic['title']}")
        epic_rec = gh.ensure_issue(
            epic["title"], epic.get("body", ""), epic.get("labels", []),
            ms_number(epic.get("milestone")), issue_cache,
        )
        for story in epic.get("stories", []):
            story_rec = gh.ensure_issue(
                story["title"], story.get("body", ""), story.get("labels", []),
                ms_number(story.get("milestone") or epic.get("milestone")), issue_cache,
            )
            if epic_rec and story_rec:
                gh.link_sub_issue(epic_rec["node_id"], story_rec["node_id"])
            for task in story.get("tasks", []):
                task_ms = task.get("milestone") or story.get("milestone") or epic.get("milestone")
                task_rec = gh.ensure_issue(
                    task["title"], task.get("body", ""), task.get("labels", []),
                    ms_number(task_ms),
                    issue_cache,
                )
                if story_rec and task_rec:
                    gh.link_sub_issue(story_rec["node_id"], task_rec["node_id"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Seed the ARES backlog into GitHub issues.")
    ap.add_argument("--repo", required=True, help="owner/name, e.g. DaniSalman/ARES")
    ap.add_argument("--backlog", default="backlog/backlog.yml")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    token = os.environ.get("GITHUB_TOKEN", "")
    if not token and not args.dry_run:
        print("ERROR: set GITHUB_TOKEN (or use --dry-run).", file=sys.stderr)
        return 1

    with open(args.backlog, encoding="utf-8") as fh:
        backlog = yaml.safe_load(fh)

    gh = GitHub(token or "dry", args.repo, dry_run=args.dry_run)
    seed(gh, backlog)
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
