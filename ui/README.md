# ARES Operator Console (`ui/`)

A dark, CAI-style operator cockpit that **visualizes** the ARES
**Orchestrator → Red → Blue** loop (recon → exploit → confirm → patch → re-test)
as a live, streaming trajectory, with findings, verdicts, scope-guard decisions,
and token/cost metrics.

This console runs **no** security tooling and attacks nothing. It replays a
scripted, **descriptive** mock event stream. Scope / Rules of Engagement are
unaffected.

## Run it

Two ways, same page:

**With the backend (talk to it + live stream).** Install the app extra and serve:

```bash
pip install -e ".[app]"
ares serve                 # http://127.0.0.1:8787/  (loopback only; --port to change)
# equivalently: uvicorn ares.app.server:app --host 127.0.0.1 --port 8787
```

Open <http://127.0.0.1:8787/>. The page detects the backend (a quick
`GET /api/health`), connects the hardened `WebSocketStream` to `/ws`, and drives
chat/transport through `POST /api/chat` and `POST /api/run`. The backend streams
a **descriptive** offline scenario — it runs nothing offensive, attacks no
target, and makes no paid LLM call.

**Standalone (`file://`).** Open `ui/index.html` directly in a browser. No build,
no server, no dependencies. With no backend reachable it falls back to the
built-in `MockStream` and a local echo responder, so the page still demos and the
conversation column still answers. Google Fonts is the only external resource;
everything else is inlined in the one file. It also publishes unchanged as a
standalone artifact.

### The app backend (`src/ares/app/`)

`ares serve` runs a FastAPI app bound to **127.0.0.1 only**. The real Red/Blue
agent loop is **deferred** — the server streams a descriptive stand-in scenario
of the loop (brief → discover → guide → confirm → hand off → fix → reject shallow
→ deepen → re-test variations → close → next) and leaves the real engines behind
clean interfaces as stubs (`src/ares/app/engines.py`). Loop-semantic placeholders
are marked `# TODO(real-loop)`.

Chat is **rule-based and offline by default**. An optional LLM path for the chat
reply only (never the loop) is behind the `ARES_APP_LLM` env flag (default off);
with it unset the app runs fully with no network and no API key.

| Env flag | Default | Effect |
|----------|---------|--------|
| `ARES_APP_LLM` | *(off)* | `=1` routes the chat reply through LiteLLM (chat only; guarded, falls back to the rule-based reply on any failure). |
| `ARES_APP_LLM_MODEL` | `ollama/llama3.1` | Model for the optional chat path (a local/free model by default). |
| `ARES_APP_UI_DIR` | `../ui` | Override the directory the page + static assets are served from. |
| `ARES_APP_SOURCE_DIR` | ARES repository root | Source root for the read-only architecture brief. |

### The Blue variant behind the orchestrator (`ARES_BLUE_ARM`)

By default the orchestrator's Blue is the offline stub. `ARES_BLUE_LIVE=1` swaps in the
real Blue agent (`LiveBlueEngine`, paid model calls); the **variant** it runs is a setting:

| Env flag | Default | Effect |
|----------|---------|--------|
| `ARES_BLUE_LIVE` | *(off)* | `=1` selects the real `LiveBlueEngine`; otherwise the offline stub (the arm setting is then not read). |
| `ARES_BLUE_ARM` | `ares-blue-v2` | The Blue variant: `ares-blue-v2` (the pre-registered confirmatory winner; run under the v2 study budget) or `ares-blue-single` (the frozen dev-screen champion; dev-screen budget). Any other value raises `BlueEngineConfigError`; there is no silent fallback. |
| `ARES_BLUE_SOURCE_DIR` | *(required)* | The source tree Blue may patch (it edits a throwaway copy only). |
| `ARES_MODEL_NAME` | *(required)* | The model. |
| `ARES_MAX_SPEND_USD` | *(required for a priced model)* | Spend cap; Blue refuses a priced model without it. |

`baseline-harness` is deliberately not selectable: it runs every shell command inside an
evaluation sandbox container, and the engine has none (nothing runs on the host).

### Defensive review

Ask for `source brief` or read `GET /api/review/architecture` to see metadata
from the configured root's `pyproject.toml`, `pom.xml`, or `package.json`.
The brief reports declared versions and contains no source code.

Trusted Python callers submit data through the app's `Orchestrator.review`:

1. `submit_finding` records a candidate, affected components, and the original,
   related, and normal-behavior checks required for closure.
2. `record_verified_observation` takes an operator- or collector-verified
   observation with its record ID and observed effect. The caller verifies
   the original record before submitting it.
3. `submit_remediation` reviews the patch revision, methodology, and declared
   coverage. A one-case fix or missing component stays in remediation review.
4. `submit_regression` reviews a complete check report from a trusted runner for
   the accepted revision. All required checks must pass to close the finding.
   A failed check sends it back for remediation review.

`GET /api/review` and the `review status` chat command show the queue and its
next pending review. The queue is held in memory for the current app process.
The reviewer consumes records supplied by callers. It does not execute checks,
apply patches, or launch an agent. `brief` and the replay controls still operate
on the scripted demo.

Ask for `review guidance` to view the next evidence follow-up, or
`review guidance F-12` to choose a finding. If `ARES_APP_LLM=1` is enabled, the model
can pick a finding from the first ten pending evidence reviews and prioritize
one of two predefined reviewer checks. It sees only the finding categories,
signal types, and the predefined options.
An unavailable model or an invalid answer uses the rule-based order.
The Orchestrator displays this advice in chat. A trusted observation is
still required before the finding moves to remediation.

### Open a pull request for a reviewed fix set

Use one PR for the reviewed set. Commit the fixes in a clean worktree and keep
the exact Git hashes used to verify the base and the repaired revision. The
source checkout can stay on the same branch throughout.

With an authenticated GitHub CLI and GitHub `origin`, check the proposed refs:

```text
ares open-pr --base integration --base-commit BASE_SHA --head-commit TESTED_SHA
```

After reviewing that selection, add `--publish --title "Reviewed defensive fixes"`
and optionally `--body-file`. The publisher creates `integration-ARES` from the tested
commit and opens the PR into `integration`. For example, base `B` gives head
`B-ARES`. Pass `--head` to use a different head. It reuses a matching open
PR if a retry follows a partial failure. A moved base or an occupied head
pointing at a different commit stops the publication. For a moved base, update
the fixes and rerun the checks before publishing a fresh selection.
For a later set on the same base, use a fresh head such as `--head B-ARES-2` if
`B-ARES` has already been used by a closed PR.

The command prints the PR link and GitHub's conflict result. A zero exit status
means GitHub reported no merge conflicts. Required checks and approvals still
apply. Exit status 3 means conflicts were reported or mergeability is pending
and the command can be run again with the same selection to check status. Exit
status 2 indicates a validation or publication error. If publication stops after
creating the head ref, the ref stays available for inspection and safe retry.
Publication is explicit and separate from the review and agent processes.

## Built to be connected (the whole point)

The view subscribes **only** to an `EventBus`. A *source* feeds the bus through the
single wiring point `ARES.connect(source)`. The source interface is:

- `subscribe(cb)` — **required**: call `cb(event)` for each event.
- `start()` — **required**: begin producing events.
- `pause()`, `restart()`, `stop()`, `setSpeed(mult)` — **optional**: the transport
  buttons call these defensively (`src.pause?.()`), so a source that implements only
  `subscribe` + `start` never throws on Pause/Restart/speed.

The only place a concrete source is chosen is the **bootstrap `<script>`** at the
bottom of `index.html`. It now *detects* the source instead of hard-coding one:

```js
// bootstrap: GET /api/health -> backend?  WebSocketStream("/ws")  :  MockStream(SCENARIO)
backendReachable().then(ok => ok ? connectBackend() : connectMock());
```

- **Served by `ares serve`:** `WebSocketStream` restores the replay so far and
  receives new events over `/ws`. The transport and chat share one replay state
  through `POST /api/run` and `POST /api/chat`.
- **Opened as a bare `file://`:** `MockStream` replays the same scenario and local
  chat answers `brief` and `status` using the embedded data and replay position.

After editing `src/ares/app/scenario.py`, run `python -m ares.app.scenario` and
replace the `REPLAY_BRIEF` and `SCENARIO` declarations in Section A with its
output. A test checks that the embedded fixture matches the server replay.

The view listens to `ARES.bus` in either mode. Expand a handoff in the trajectory
to read its brief, directive, or report.

### Timestamps

A source **should** emit `t` as **ms since run start** (the mock does; that keeps
`T+…s` labels stable regardless of replay speed). If `t` is omitted, `ARES.connect`
stamps **wall-relative ms** (ms since the source connected). There is no raw
wall-clock epoch path — supply `t` relative to run start, or let `connect` stamp it.

## Event contract

Every event is `{ type, t }` (see **Timestamps** above). Only two event types
mirror the real Python schema: **`step`** mirrors `ares.red.engine.Step`
(`index`/`thought`/`action`/`observation`, plus `agent`), and **`finding`** mirrors
`ares.findings.Finding` (with `ProofOfConcept` / `Verdict` / `VulnClass`). The other
seven types (`run_state`, `agent_status`, `handoff`, `scope_decision`, `loop_state`,
`usage`, `log`) are **UI-defined** — the real backend must adopt them to drive the
console. All nine valid types and their enum values are validated at the bus
boundary; unknown types/values produce a `warn` log.

| type | payload (beyond `type`,`t`) |
|------|------|
| `run_state` | `state` (idle/running/verifying/patching/paused/done), `engagement`, `target`, `model` |
| `agent_status` | `agent`, `status` (idle/thinking/tool/waiting/done), `activity?` |
| `handoff` | `from`, `to`, `reason`, `directive?` (the Orchestrator's instruction or an agent's report back — descriptive prose) |
| `step` | `agent`, `index`, `thought`, `action`, `observation` |
| `scope_decision` | `agent`, `target`, `decision` (allow/deny), `rule` |
| `finding` | `id`, `title`, `vuln_class`, `target`, `component?`, `severity`, `verdict`, `poc?`, `judge_reasoning?` |
| `loop_state` | `finding_id`, `phase` (exploit/patch/retest/closed), `note?` |
| `usage` | `tokens_in`, `tokens_out`, `cost_usd`, `elapsed_s`, `steps` |
| `log` | `agent?`, `level` (info/warn/error), `text` |

A `step`'s `observation` may carry the defensive patch using the **`"DIFF:"`
prefix** convention: an observation beginning `DIFF:` is rendered as a colourized
unified diff (added lines highlighted); any other observation is plain text. This is
the only place literal code appears in the scenario, and it is a defensive guard.

### The finding/PoC invariant

Mirrors `ares.findings.Finding._confirmed_requires_poc`: a `finding` with verdict
`confirmed` **must** carry a **complete** `poc` (both `reproduction_vector` and
`observed_side_effect` contain non-whitespace text). If
a `confirmed` finding arrives without one, the view **downgrades it to
`needs_validation`** and writes a `warn` log — a "confirmed" verdict is never shown
without proof. Findings are **upserted by `id`** (re-emitting the same id updates its
card in place), and `loop_state` updates the card matching its `finding_id`.

## Controls

- Transport: **▶ Run / ⏸ Pause / ↻ Restart** + replay-speed selector.
- Chat accepts `brief`, `status`, `run`, `pause`, and `restart`. Chat `restart`
  resets the replay to idle, while the transport restart starts it from the top.
- `ares>` REPL: `/run` `/pause` `/restart` `/agent red|blue|orchestrator|all`
  `/scope` `/context` `/clear` `/speed 0.5|1|2|4` `help` (Up recalls last command).
- Click an agent node to filter the stream; **Scope** button lists the allowlist.

## Content note

The example findings, evidence, scope decisions, and usage are simulated. The
defensive diff illustrates an approved-host check for the initial request.
The default page uses local font fallbacks. Event and chat text use `textContent`.
