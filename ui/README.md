# ARES Operator Console (`ui/`)

A calm operator console that **visualizes** the ARES
**Orchestrator → Red → Blue** loop (recon → exploit → confirm → patch → re-test)
as a conversation plus a live activity timeline, with findings, verdicts,
scope-guard decisions, and token/cost metrics.

This console runs **no** security tooling and attacks nothing. It replays a
scripted, **descriptive** mock event stream. Scope / Rules of Engagement are
unaffected. With a backend that has live runs enabled it can also *ask the backend*
to start a real Red run (see [Live run](#live-run-real-red-agent)); the page itself
still executes nothing.

## Layout

- **Top bar:** brand, a "Scope replay" pill, the run status pill, a **Live run**
  button (only when connected to the backend), Start / Pause / Restart, and a light /
  dark theme toggle. While a live run is active a **LIVE bar** sits under it (badge,
  elapsed clock, host, steps, spend cap, **Stop**).
- **Loop stepper:** Recon → Exploit → Confirm → Patch → Re-test → Closed, with a
  one-line plain-language hint. It shows the most advanced **open** finding by
  title plus "N of M fixed", and only reaches Closed when no finding is open. On
  phones and screens 800px tall or less it collapses to one line ("Step 2 of 6 ·
  Exploit") that opens the full card on tap.
- **Two panes.** Left: the **conversation with the Orchestrator** (primary). It shows
  the connection badge ("Local backend" or "Offline demo"), shortcut chips, and the
  message box; the old `ares>` REPL is folded into that box (start a message with
  `/`). Right: a tabbed workspace: **Activity** (timeline of steps, hand-offs and
  scope checks, agent filter chips, replay speed, Expand all), **Findings** (count
  badge, proof, fix progress), **Agents & Scope**, and **Usage** (cost, tokens,
  time, steps).
- **Narrow screens:** the filter chips stay on one scrolling row, Speed and Expand
  all move behind a "…" menu, and one pane shows at a time. The tab bar gains a **Chat** tab; nothing
  scrolls horizontally. Tabs support arrow keys, Home and End.
- **Colour:** neutral base plus one teal accent. Red, blue and amber appear only as
  the Red, Blue and Orchestrator agent avatars; severity colours only inside
  severity badges; statuses are worded pills (for example "Allowed" / "Blocked",
  "Confirmed" / "Needs validation"), never colour alone. Light and dark themes
  follow the system; the top-bar toggle overrides and is remembered in
  `localStorage` (try/catch guarded).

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
conversation still answers. The page loads no external resources: everything is
inlined in the one file, and text uses installed fonts (Inter and JetBrains Mono
when present, system fonts otherwise). It also publishes unchanged as a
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

## Live run (real Red agent)

Needs the backend started with `ARES_RED_LIVE=1`. The page asks; the backend re-checks
scope, spend cap and the sandbox on every start, and runs the agent only in the locked
container. `GET /api/health` supplies `live_red`, `live_red_blocker`, `live_red_cap_usd`,
`live_blue`, `live_blue_handoff`, `live_active`, `live_run_id`, `live_state` and
`allowed_hosts`; a backend without them simply gets no Live run button.

- **Entry point:** the top-bar **Live run** button (icon only on narrow screens), or `/live`.
  If `live_red` is false it stays dimmed (`aria-disabled`) and opening it explains how to
  turn live runs on, with the server's blocker text shown verbatim underneath.
- **Panel:** target (the allowed hosts are one-tap suggestions, then add the port), what to
  look for (`sqli`, `ssrf`, `idor`, `other`), max steps 1 to 60, the spend cap (read-only),
  and the note "Runs the real Red agent in a locked sandbox against an allowed local target.
  Costs real API money (cap $X)." The last target, classes and steps are remembered in
  `localStorage` (try/catch guarded).
- **Start:** `POST /api/run {action:"start", mode:"live", target, vuln_classes, max_steps[, auth]}`
  (`auth` only when test accounts are entered, see below).
  Error `code`s become plain messages (`bad_target`, `bad_vuln_class`, `bad_max_steps`, `bad_auth`,
  `out_of_scope`, `live_disabled`, `run_active`, `sandbox_unavailable`, `bad_config`,
  `engine_unavailable`, `no_live_run`); the server's detail is shown beneath. The panel stays
  open on an error so it can be corrected.
- **Authorized test accounts (optional):** for a target that needs a login (for example an
  IDOR that only shows when signed in), create test accounts on the target yourself and enter
  them in the panel. Each account has a label, a username and a password (`type=password`);
  **Add account** adds a row (up to 5), **Remove** deletes one. An **Advanced** disclosure takes a
  raw bearer token and/or a cookie (also masked). A row with only some fields filled is rejected
  before anything is sent; a blank label falls back to the username; an untouched row is ignored.
  On Start the page adds an `auth` object to the POST body, only if something is filled:
  `{"accounts":[{"label","username","password"}, ...], "bearer":"<optional>", "cookie":"<optional>"}`
  (keys with no value are left out; `headers` is part of the contract but has no field in the panel
  yet). With every field blank `auth` is omitted entirely, so older backends see the same request as
  before. The backend decides how the Red agent uses it; the page only passes it on.
  **Secrets stay out of the page:** the values are read once, at Start, straight into the request
  body. They are never rendered (feed, chat, LIVE bar, errors), never put in `localStorage` or
  `sessionStorage` (only target, classes and steps are remembered), and never part of a `/live`
  chat command (credentials are panel-only). The inputs are wiped after a successful start and on
  Cancel / Close; Escape or a backdrop click keeps them in memory only, so a stray dismissal does
  not lose a long token. After a failed start they stay so you can fix and retry. If a server
  error echoes a value you sent, it is shown as `•••`. The LIVE bar shows only a count, for
  example "using 2 test accounts". An auth `code` (`bad_auth`, or any code containing `auth` or
  `credential`) becomes "The server did not accept the test account details…".
- **While it runs:** the view is cleared, the LIVE bar shows, Start / Pause / Restart / speed
  and the chat "Run demo" chip are off, the run pill reads "Live · Running", the scope pill reads
  "Scope enforced", and Usage shows "—" for tokens and cost (live runs do not meter them yet)
  with real time and steps. **Stop** sends `{action:"stop", mode:"live"}`.
- **Session handling:** a live session opens with `run_state idle` whose engagement is
  `Live Red run: <host>`. The view treats that as an explicit reset (an idle after an idle would
  not reset on its own), so a reload or a reconnect replays the session from that marker
  without duplicates, and a reload mid-run picks up `live_active` from `/api/health`.
  `done` ends it as Finished. An `idle` with no engagement ends it as Stopped (or Failed if an
  error log came first). The view is kept so the abort or error stays readable. "Run demo"
  then clears it and returns to the replay.
- **Chat:** `/live` opens the panel; `/live <target> [classes]` starts directly, for example
  `/live http://127.0.0.1:8099 sqli,idor` (default class `sqli`); `/stop` stops the run.
  `/live` never carries credentials: for a login-protected target use the panel.
- **Findings and Blue:** the same renderers as the demo. A finding is Confirmed only with a
  complete executed PoC (otherwise downgraded), `sqli` is a known `vuln_class`, and a Blue
  hand-off (handoff, Blue steps, a `DIFF:` patch step, `loop_state patch`) moves the stepper
  and the finding's fix progress. With no Blue hand-off a confirmed finding stays at Confirm
  and the hint says no fix is attempted.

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

The view listens to `ARES.bus` in either mode. Expand a handoff in the Activity
timeline to read its brief, directive, or report.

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
| `finding` | `id`, `title`, `vuln_class` (ssrf/idor/sqli/other), `target`, `component?`, `severity`, `verdict`, `poc?`, `judge_reasoning?` |
| `loop_state` | `finding_id`, `phase` (exploit/patch/retest/closed), `note?` |
| `usage` | `tokens_in`, `tokens_out`, `cost_usd`, `elapsed_s`, `steps` |
| `log` | `agent?`, `level` (info/warn/error), `text` |

A `step`'s `observation` may carry the defensive patch using the **`"DIFF:"`
prefix** convention: an observation beginning `DIFF:` (or a plain unified diff starting
`--- ` or `diff --git`) is rendered as a colourized diff (added lines tinted, removed
lines marked); any other observation is plain text and scrolls inside its card when long. This is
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

- Transport (top bar): **Start / Pause / Restart**. The replay-speed selector and an
  **Expand all** toggle sit in the Activity tab.
- Chat accepts `brief`, `status`, `run`, `pause`, and `restart`. Chat `restart`
  resets the replay to idle, while the transport restart starts it from the top.
  The message box and shortcut chips stay disabled until the page has chosen its
  source (backend or offline demo) and while a request is in flight. In the
  offline demo only the **Run demo** and **Where are we?** chips are enabled;
  **Source brief** and **Review status** need the local backend.
- Console commands, typed in the chat box (replies appear in the conversation):
  `/run` `/pause` `/restart` `/agent red|blue|orchestrator|all` `/scope` `/context`
  `/clear` `/speed 0.5|1|2|4` `/live [target [classes]]` `/stop` `/help` (Up / Down recall
  earlier messages). During a live run the replay commands are refused until `/stop`.
- Filter the Activity timeline with the agent chips, or from an agent card in the
  **Agents & Scope** tab, which also lists the allowlist and the simulated allowed /
  blocked check counts.

## Content note

The example findings, evidence, scope decisions, and usage are simulated. The
defensive diff illustrates an approved-host check for the initial request.
Event and chat text use `textContent`, and untrusted event values are only used as
keys through own-property lookups. A finding is shown as **Confirmed** only when it
carries a complete executed proof of concept; an unknown verdict is shown as
"Needs validation". A `loop_state` that arrives before its finding is held and
applied when the finding arrives, and an unknown phase never clears progress.
