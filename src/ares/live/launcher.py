"""The executable live launcher: real ARTEX + reviewer + Blue + sandbox (R09, §15.3, §16.1).

This is the concrete assembly the demo runbook points at. It wires the real
review-first loop against the operator's running services and the ClassMate app
prepared from the ZIP:

* **ARTEX** — authenticated (:mod:`ares.live.artex_auth`) and driven through
  :class:`~ares.game.artex_http.ArtexHttpTransport` / ``ArtexAdapter``;
* **reviewer** — the concrete :class:`~ares.game.planner.LiteLLMReviewModel`
  (DeepSeek/Anthropic/OpenAI via LiteLLM), configured **separately** from ARTEX's
  own internal model;
* **Blue** — the project's real arm (``ares.eval.blue.arms.get_arm``);
* **sandbox** — :class:`~ares.live.compose_sandbox.ComposeSandbox`, rebuilding the
  candidate from Blue's patched source;
* **git** — :class:`~ares.game.gitlayer.GitLayer` on the prepared ClassMate app
  repo (the separate private demo repo), so review-selected fixes accumulate;
* **console** — :class:`~ares.app.campaign_session.CampaignSession`, so start/
  pause/resume/stop drive the real controller in the browser.

``run_fn`` deploys the accepted baseline (S0), runs initial ARTEX discovery and
imports the findings, then drives the loop. Every secret/endpoint is read from
the environment; nothing is hard-coded. The heavy real components are injectable
seams so the assembly is unit-tested offline, while :func:`default_components`
builds the real ones at launch and raises a **specific blocker** when a service
or credential is missing — never a silent fake.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from ares.app.campaign_session import CampaignSession
from ares.game.budget import Budget
from ares.game.campaign import Campaign, CampaignCaps
from ares.game.challenge import ChallengeController
from ares.game.controller import ReviewController
from ares.game.driver import CampaignDriver, FindingWork
from ares.game.evidence import EvidenceStore
from ares.game.gitlayer import GitLayer
from ares.game.journal import Journal
from ares.game.planner import Planner
from ares.live.artex_auth import login, verify_instance
from ares.live.classmate import prepare_classmate

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from ares.eval.blue.protocol import BlueSystem
    from ares.game.artex_adapter import ArtexAdapter
    from ares.game.challenge import SandboxBuilder
    from ares.game.planner import ReviewModel

_DEFAULT_ARTEX = "http://localhost:18787"


class LiveConfigError(RuntimeError):
    """The live launch is missing an essential setting or service prerequisite."""


@dataclass(frozen=True)
class LiveConfig:
    """Everything the live launcher needs, resolved from the environment (§14.1)."""

    artex_base_url: str
    artex_password: str
    classmate_zip: Path
    prep_root: Path
    reviewer_model: str
    blue_arm: str
    structural_scope: tuple[str, ...]
    red_backend: str = "artex"  # "artex" (ADR 0022) or "cai" (sandboxed, ADR 0023)
    # PR destination — a SEPARATE private ClassMate demo repo (never Ibrahim's by
    # assumption). Empty until the operator confirms it; publication stays off.
    github_repo: str = ""
    github_base: str = "main"
    # Budget caps (tokens/ops). Conservative defaults; override via env. The Blue
    # token POOL (ARES_BLUE_POOL_TOKENS) must cover several per-task budgets, so a
    # generous run raises both this and ARES_BLUE_TASK_TOKENS (used at line ~209).
    caps: Mapping[str, int] = field(default_factory=lambda: {
        "clarifications": 6,
        "blue_tokens": int(os.environ.get("ARES_BLUE_POOL_TOKENS", "400000")),
        "candidate_builds": 8, "candidate_challenges": 8,
    })
    accepted_round_cap: int = 0
    repair_attempt_cap: int = 2

    @staticmethod
    def from_env(env: Mapping[str, str] | None = None) -> LiveConfig:
        """Resolve config from the environment, collecting ALL missing essentials."""
        e = env if env is not None else os.environ
        missing: list[str] = []

        def need(key: str) -> str:
            value = e.get(key, "").strip()
            if not value:
                missing.append(key)
            return value

        red_backend = e.get("RED_BACKEND", "artex").strip().lower() or "artex"
        password = e.get("ARTEX_PASSWORD", "").strip()
        if not password and red_backend == "artex":  # CAI needs no ARTEX credentials
            missing.append("ARTEX_PASSWORD")
        zip_path = need("CLASSMATE_ZIP")
        reviewer_model = e.get("ARES_REVIEWER_MODEL", "").strip()
        if not reviewer_model:
            missing.append("ARES_REVIEWER_MODEL")
        # The reviewer + Blue need a provider key; name the one the model implies.
        if reviewer_model and not _provider_key_present(reviewer_model, e):
            missing.append(_provider_key_name(reviewer_model))

        if missing:
            raise LiveConfigError(
                "missing live prerequisites: " + ", ".join(sorted(set(missing)))
                + ". Export them (see docs/DEMO-adversarial-loop.md) before launching."
            )

        scope_raw = e.get("ARES_SCOPE_HOSTS", "127.0.0.1,localhost")
        return LiveConfig(
            artex_base_url=e.get("ARTEX_BASE_URL", _DEFAULT_ARTEX).strip(),
            artex_password=password,
            classmate_zip=Path(zip_path).expanduser(),
            prep_root=Path(e.get("CLASSMATE_PREP", "").strip() or
                           (Path(zip_path).expanduser().parent / "classmate-demo")),
            reviewer_model=reviewer_model,
            blue_arm=e.get("ARES_BLUE_ARM", "ares-blue").strip(),
            structural_scope=tuple(h.strip() for h in scope_raw.split(",") if h.strip()),
            red_backend=red_backend,
            github_repo=e.get("CLASSMATE_DEMO_REPO", "").strip(),
            github_base=e.get("CLASSMATE_DEMO_BASE", "main").strip(),
        )


def _provider_key_name(model: str) -> str:
    m = model.lower()
    if "deepseek" in m:
        return "DEEPSEEK_API_KEY"
    if "claude" in m or "anthropic" in m:
        return "ANTHROPIC_API_KEY"
    if "gpt" in m or "openai" in m:
        return "OPENAI_API_KEY"
    return "LLM_API_KEY"


def _provider_key_present(model: str, env: Mapping[str, str]) -> bool:
    return bool(env.get(_provider_key_name(model), "").strip())


@dataclass
class LiveComponents:
    """The heavy, real components — injectable so the assembly is testable offline."""

    artex: ArtexAdapter
    reviewer: ReviewModel
    blue: BlueSystem
    sandbox: SandboxBuilder
    journal: Journal
    evidence: EvidenceStore
    budget: Budget
    git: GitLayer
    app_repo: Path


def build_live_session(
    config: LiveConfig,
    components: LiveComponents,
    *,
    run_dir: Path,
    mode: str = "live",
    artex_base_url: str | None = None,
    discovery_goal: str = "Assess ClassMate for access-control and injection flaws.",
    challenge_goal: str = (
        "Recheck the reported flaw on the PATCHED candidate: re-send the forged/unsigned "
        "access_token and the cross-user action that worked before, and confirm whether "
        "they are now rejected. Probe close alternates (other token tamperings, other "
        "object ids) so a narrow patch that misses a variant is caught."
    ),
) -> tuple[CampaignSession, Callable[[], None]]:
    """Assemble the driver + console session from prepared components (§16.1).

    Returns the :class:`CampaignSession` (for :func:`ares.app.server.create_app`)
    and the ``run_fn`` that deploys S0, runs initial ARTEX discovery/import, and
    drives the loop. The heavy components come in via ``components`` so this glue
    is exercised in tests with fakes.
    """
    from ares.eval.blue.protocol import Budget as BlueTaskBudget  # noqa: PLC0415 - optional dep

    session = CampaignSession(
        components.journal, mode=mode,  # type: ignore[arg-type]
        artex_base_url=artex_base_url or config.artex_base_url,
        engagement="ClassMate review-first", target="ClassMate (local candidate)",
        model=config.reviewer_model,
        red_backend=config.red_backend, evidence=components.evidence,
    )
    planner = Planner(components.reviewer, journal=components.journal)
    review = ReviewController(planner, components.artex, components.journal, components.budget)
    from ares.game.blue_adapter import BlueAdapter  # noqa: PLC0415

    blue_adapter = BlueAdapter(components.blue, components.journal, components.budget,
                               components.evidence)
    challenge = ChallengeController(
        planner, components.artex, components.git, components.journal, components.budget,
        components.evidence, components.sandbox,
    )
    campaign = Campaign(components.git, components.journal,
                        caps=CampaignCaps(accepted_round_cap=config.accepted_round_cap,
                                          repair_attempt_cap=config.repair_attempt_cap))
    driver = CampaignDriver(
        review, blue_adapter, challenge, campaign,
        task_budget=BlueTaskBudget(
            # Per-Blue-task budget — the cap Blue hits when it "runs out" (stopped_by
            # budget). Env-tunable so a run can give Blue generous headroom.
            max_tokens=int(os.environ.get("ARES_BLUE_TASK_TOKENS", "200000")),
            max_tool_calls=int(os.environ.get("ARES_BLUE_TOOL_CALLS", "120")),
            max_wall_s=int(os.environ.get("ARES_BLUE_WALL_S", "3600")),
            max_retest_calls=0),
        structural_scope=config.structural_scope, challenge_goal=challenge_goal,
        budgets=(components.budget,), control=session.control,
    )

    def run_fn() -> None:
        _run_campaign(config, components, driver, discovery_goal)

    return session, run_fn


def _run_campaign(
    config: LiveConfig,
    components: LiveComponents,
    driver: CampaignDriver,
    discovery_goal: str,
) -> None:
    """Deploy S0, run initial ARTEX discovery/import, then drive the loop (§16.1 steps 1-2)."""
    from ares.game.artex_adapter import TaskSpec  # noqa: PLC0415

    # 1) Deploy the accepted baseline S0 from the current app repo HEAD.
    base_commit = components.git.accepted_commit
    build = components.sandbox.build_and_serve(
        components.git.workspace(), candidate_id="s0-baseline", source_commit=base_commit,
    )
    if not build.ok or build.base_url is None:
        raise LiveConfigError(
            f"could not deploy the ClassMate baseline S0: {build.diagnostics}"
        )
    # 2) Version-bound ARTEX discovery against S0. ARTEX's goal gate needs ≥80 chars
    #    naming the target + success criteria, so build it from the live URL.
    goal = (
        f"Assess the ClassMate web application reachable at {build.base_url} for "
        "authentication/authorization flaws: JWT/session-token handling (is the "
        "access_token cookie's signature actually verified? try an unsigned / alg=none "
        "or otherwise forged token), broken object-level authorization (IDOR on review, "
        "trade-request and payment endpoints), and injection. Success = a worker "
        "demonstrates authenticating as an arbitrary user, an unauthorized cross-user "
        "action, or an injection, with recorded request/response evidence. Stay within "
        "the registered task scope. "
        # Legitimate API scoping (the app's public surface + vuln classes, not root causes):
        "The JSON API is served at the ROOT with no /api prefix. Auth issues an "
        "'access_token' JWT cookie; protected endpoints such as GET /professors return "
        "403 without a valid token. Register a user with POST /auth/signup then POST "
        "/auth/login (body needs rememberMe:false). Professor reviews live under "
        "/professors/{professorId}/reviews (POST to create, DELETE "
        "/professors/{professorId}/reviews/{reviewId}); trade-requests under "
        "/trade-requests. Probe whether a forged/unsigned access_token grants access as "
        "any user id, and whether one user can delete another user's review."
    )
    ref = components.artex.create_task(
        TaskSpec(target=build.base_url, goal=goal,
                 structural_scope=config.structural_scope, label="ClassMate discovery S0"),
        deployment_id=f"dep-s0-{base_commit[:12]}",
    )
    # 3) Observe discovery to a bounded checkpoint: ARTEX runs asynchronously, so
    #    poll for findings rather than importing an empty set immediately (§7.1).
    findings = _await_findings(components, ref)
    work: list[FindingWork] = []
    for summary in findings:
        detail = components.artex.import_finding_detail(summary)
        report = components.artex.export_report(ref)
        evidence = (report.evidence_ref, *components.artex.import_finding_traffic(
            summary.finding_id))
        # Journal the finding's detail so the live console's graph/Finding card show
        # the REAL discovered finding (projected to a `finding` event by console.py).
        _vc = getattr(summary.vuln_class, "value", summary.vuln_class)
        components.journal.record_event("finding_detail", payload={
            "id": summary.finding_id, "title": summary.title,
            "vuln_class": str(_vc) if _vc else "other",
            "severity": getattr(summary, "severity", None) or "medium",
            "component": getattr(summary, "component", None),
            "target": build.base_url,
        })
        work.append(FindingWork(
            ref=ref, detail=detail, evidence_refs=evidence,
            intended_policy=f"The action behind finding {summary.finding_id} must enforce the "
                            "caller's authorization/ownership and validate input.",
            observed_violation=summary.title,
            required_behavior="Legitimate owner/authorized workflows keep working.",
            components=(summary.vuln_class,) if summary.vuln_class else (),
        ))
    report = driver.run(work)

    # 4) Finalize each review-selected repair end-to-end, fully autonomously: the
    #    orchestrator's own LLM decides to publish and WRITES the DRAFT PR, then
    #    GitHub Actions CI is the functional gate (no ARES-local test runner). On a
    #    red CI the orchestrator re-delegates to Blue to fix it while preserving
    #    Red's fix, and CI re-runs — bounded. Previously manual (§16.1 step 9).
    from ares.app.pull_requests import PullRequestPublisher  # noqa: PLC0415
    from ares.live import finalize  # noqa: PLC0415

    selected = report.summary.review_selected
    if selected:
        base_commit = components.git.base_commit
        # A UNIQUE head branch per run (…-ARES-<run id>) so a new run never collides
        # with a prior PR on the same ref — GitHub's publisher refuses to reuse a head
        # branch whose previous PR is open OR closed. CI still fires: the workflow
        # triggers on any PR targeting the base branch.
        run_suffix = components.git.run_id.rsplit("-", 1)[-1] or components.git.run_id
        head_branch = f"{config.github_base}-ARES-{run_suffix}"
        # Orchestrator owns publication (ARES_ORCHESTRATOR_PR=1): its own LLM decides
        # to publish and writes the PR body; the publisher is only its push/open tool.
        pr_author = None
        if os.environ.get("ARES_ORCHESTRATOR_PR") == "1":
            import litellm  # noqa: PLC0415 - optional, only on the real publish path
            pr_author = finalize.orchestrator_pr_author(config.reviewer_model, litellm.completion)

        # GitHub-CI feedback (ARES_CI_FEEDBACK=1): the orchestrator watches Actions CI
        # on the opened PR and, on a red check, re-delegates to the SAME Blue arm to
        # fix it (preserving Red's fix) and force-pushes the new commit to the PR branch.
        ci_poller = None
        blue_ci_fixer = None
        if os.environ.get("ARES_CI_FEEDBACK") == "1" and config.github_repo:
            from ares.eval.blue.protocol import Budget as _CiTaskBudget  # noqa: PLC0415
            from ares.game.blue_adapter import BlueAdapter  # noqa: PLC0415
            from ares.live import ci_feedback  # noqa: PLC0415
            _runner = ci_feedback.default_runner()
            ci_poller = ci_feedback.gh_ci_poller(config.github_repo, runner=_runner)
            blue_ci_fixer = ci_feedback.make_blue_ci_fixer(
                git=components.git,
                blue_adapter=BlueAdapter(components.blue, components.journal,
                                         components.budget, components.evidence),
                task_budget=_CiTaskBudget(
                    max_tokens=int(os.environ.get("ARES_BLUE_TASK_TOKENS", "200000")),
                    max_tool_calls=int(os.environ.get("ARES_BLUE_TOOL_CALLS", "120")),
                    max_wall_s=int(os.environ.get("ARES_BLUE_WALL_S", "3600")),
                ),
                journal=components.journal,
                head_branch=head_branch,
                runner=_runner,
            )

        finalize.finalize_selected(
            selected=selected,
            app_repo=components.app_repo,
            base_commit=base_commit,
            github_repo=config.github_repo,
            github_base=config.github_base,
            head_branch=head_branch,
            package_builder=lambda head: driver.prepare_package(
                title=f"ARES review-first repair ({head_branch})",
                base=config.github_base, base_commit=base_commit,
                head=head_branch, head_commit=head,
                validation_policy="review-first",
            ),
            journal=components.journal,
            publisher_factory=PullRequestPublisher,
            authorized=finalize.default_authorized(),
            pr_author=pr_author,
            ci_poller=ci_poller,
            blue_ci_fixer=blue_ci_fixer,
            ci_rounds=int(os.environ.get("ARES_CI_ROUNDS", "3")),
            ci_timeout_s=int(os.environ.get("ARES_CI_TIMEOUT_S", "1800")),
            poll_interval_s=int(os.environ.get("ARES_CI_POLL_S", "30")),
        )


def _await_findings(
    components: LiveComponents, ref: object, *,
    poll_interval_s: float = 20.0, max_wait_s: float = 900.0, want: int = 1,
) -> tuple:
    """Poll ARTEX until it reports findings, the task ends, or the wait cap hits (§7.1).

    Imports activity each poll so the console shows discovery progress. Returns
    whatever findings exist at the checkpoint (possibly empty if nothing was found
    within the budget — an honest 'no finding under this allocation', not a hang).
    """
    import time as _time

    deadline = _time.monotonic() + max_wait_s
    cursor = 0
    while True:
        page = components.artex.import_activity(ref, since=cursor)  # type: ignore[arg-type]
        cursor = page.next_cursor
        findings = components.artex.import_findings(ref)  # type: ignore[arg-type]
        status = components.artex.poll_task(ref)  # type: ignore[arg-type]
        if len(findings) >= want or status.complete or _time.monotonic() >= deadline:
            return findings
        _time.sleep(poll_interval_s)


def default_components(config: LiveConfig, *, run_dir: Path) -> LiveComponents:
    """Build the REAL components at launch; raise a specific blocker if one is unavailable.

    This is the operator path (needs ARTEX reachable + credentials, a provider key,
    Docker, and the Blue sandbox backend). It never substitutes a fake.
    """
    import httpx  # noqa: PLC0415

    from ares.game.artex_adapter import ArtexAdapter  # noqa: PLC0415
    from ares.game.artex_http import ArtexHttpTransport  # noqa: PLC0415
    from ares.game.planner import LiteLLMReviewModel  # noqa: PLC0415
    from ares.live.compose_sandbox import ComposeSandbox  # noqa: PLC0415
    from ares.scope import ScopeGuard  # noqa: PLC0415

    layout = prepare_classmate(config.classmate_zip, config.prep_root)

    token = ""
    if config.red_backend == "artex":
        token = login(config.artex_base_url, config.artex_password)
        info = verify_instance(config.artex_base_url, token)
        if info.revision is not None and not info.revision_matches_pin:
            raise LiveConfigError(
                f"ARTEX revision {info.revision} does not match the pin e38f58d4; "
                "verify the running instance before a graded run."
            )

    # A unique run id per launch: a fresh journal + git worktree + branch each time,
    # so relaunching the console never collides with a prior run's worktree/branch.
    import time as _time  # noqa: PLC0415
    run_id = f"classmate-live-{int(_time.time())}"
    run_dir.mkdir(parents=True, exist_ok=True)
    journal = Journal(run_dir / f"{run_id}.jsonl", run_id)
    evidence = EvidenceStore(run_dir / "evidence")
    budget = Budget(dict(config.caps), run_id=run_id)

    guard = ScopeGuard(_allowlist(config.structural_scope))
    # The loop drives Red through the ArtexAdapter surface; CaiRedAdapter duck-types it.
    artex: ArtexAdapter
    if config.red_backend == "cai":
        # Ratified "our CAI" Red (ADR-0001): DeepSeek drives CaiRedEngine in a
        # hardened container; the loop talks to it through the CaiRedAdapter seam.
        from ares.live.cai_red import CaiRedAdapter  # noqa: PLC0415

        deepseek_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if not deepseek_key:
            raise LiveConfigError("DEEPSEEK_API_KEY is required for the CAI Red backend")
        # CAI builds ALL prebuilt agents at import, and one constructs an AsyncOpenAI
        # client that REQUIRES OPENAI_API_KEY to merely exist — even though our
        # redteam_agent routes every call through LiteLLM to DeepSeek. Satisfy that
        # startup check with the DeepSeek key (the OpenAI client is never actually
        # used for a call), or CAI crashes on launch with "Missing credentials".
        os.environ.setdefault("OPENAI_API_KEY", deepseek_key)
        # CaiRedEngine reads its model from ARES_RED_MODEL. Default it to the reviewer's
        # LiteLLM provider-qualified model: a bare name (e.g. "deepseek-chat") makes
        # LiteLLM raise "LLM Provider NOT provided" and spin 100% CPU in its failure
        # handler, so the "<provider>/" prefix is mandatory.
        os.environ.setdefault("ARES_RED_MODEL", config.reviewer_model or "deepseek/deepseek-chat")
        # duck-types the ARTEX surface; delegates to the ratified CaiRedEngine (ADR-0001).
        artex = CaiRedAdapter(guard, journal, evidence)  # type: ignore[assignment]
    else:
        transport = ArtexHttpTransport(config.artex_base_url, auth_token=token,
                                       client=httpx.Client(
                                           base_url=config.artex_base_url.rstrip("/"),
                                           headers={"Authorization": f"Bearer {token}"},
                                           timeout=60.0))
        artex = ArtexAdapter(transport, guard, journal, evidence,
                             base_url=config.artex_base_url, artex_revision="e38f58d4")

    def completion(**kwargs: object) -> object:
        import litellm  # noqa: PLC0415 - optional, only on the real path
        return litellm.completion(**kwargs)  # type: ignore[arg-type]

    reviewer = LiteLLMReviewModel(config.reviewer_model, evidence, completion=completion)
    blue = _default_blue_system(config)
    sandbox = ComposeSandbox()

    git = GitLayer(layout.app_repo, run_dir / "git" / run_id, run_id)
    git.start()
    return LiveComponents(artex=artex, reviewer=reviewer, blue=blue, sandbox=sandbox,
                          journal=journal, evidence=evidence, budget=budget, git=git,
                          app_repo=layout.app_repo)


def _allowlist(hosts: tuple[str, ...]):  # noqa: ANN201 - Allowlist built from scope hosts
    import ipaddress  # noqa: PLC0415

    from ares.scope.allowlist import Allowlist  # noqa: PLC0415

    names: set[str] = set()
    nets: list[object] = []
    for host in hosts:
        try:
            nets.append(ipaddress.ip_network(host))
        except ValueError:
            names.add(host)
    # Loopback is always in scope for a local candidate deployment.
    nets.append(ipaddress.ip_network("127.0.0.0/8"))
    names.add("localhost")
    return Allowlist(hostnames=frozenset(names), networks=tuple(nets))  # type: ignore[arg-type]


def _default_blue_system(config: LiveConfig) -> BlueSystem:
    """Build the project's REAL Blue arm; a missing prerequisite is a precise blocker."""
    try:
        from ares.eval.blue.arms import ArmContext, get_arm  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover - optional heavy dep
        raise LiveConfigError(f"the Blue eval subsystem is unavailable: {exc}") from exc
    try:
        return get_arm(config.blue_arm, ArmContext(model_name=config.reviewer_model))
    except Exception as exc:  # noqa: BLE001 - surface the real reason as a blocker
        raise LiveConfigError(
            f"could not build the Blue arm {config.blue_arm!r}: {type(exc).__name__}: {exc}. "
            "A real Blue run needs the Docker sandbox backend and a provider key; see the runbook."
        ) from exc


def create_live_app(env: Mapping[str, str] | None = None, *, run_dir: Path | None = None):  # noqa: ANN201
    """Build the FastAPI app wired to the live campaign, for ``uvicorn`` at launch.

    Raises :class:`LiveConfigError` (with the exact missing prerequisite) rather
    than starting a half-wired or faked campaign.
    """
    from ares.app.server import create_app  # noqa: PLC0415

    config = LiveConfig.from_env(env)
    rd = run_dir or (config.prep_root / "ares-run")
    components = default_components(config, run_dir=rd)
    session, run_fn = build_live_session(config, components, run_dir=rd)
    return create_app(campaign_session=session, campaign_run_fn=run_fn)
