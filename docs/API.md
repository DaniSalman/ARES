# ARES API

The operator console talks to one FastAPI app (`src/ares/app/server.py`, built by
`create_app`). It serves on loopback only. The live launcher binds `127.0.0.1:8799`
(`docs/DEMO-adversarial-loop.md`). There's no user authentication: the server is
reachable only from the operator's machine, and WebSocket connections from another
origin are rejected.

The server runs in one of two modes, reported by `/api/health` and on every `run_state` event:

- **simulated:** a scripted scenario (default `ares serve`, no campaign wired).
- **live:** a real review-first campaign (`ares.live.launcher:create_live_app`).

## HTTP endpoints

| Method and path | Body | Success | Errors |
|---|---|---|---|
| `GET /api/health` | — | `{"status":"ok","clients":n,"running":bool,"mode":"live"\|"simulated","llm_chat":bool}` | — |
| `POST /api/chat` | `{"message": str}` | `{"reply": str}` | 422 on a malformed body (FastAPI validation) |
| `GET /api/review` | — | The review queue (`ReviewQueue`) | — |
| `GET /api/review/architecture` | — | The source architecture brief (`ArchitectureBrief`) | — |
| `GET /api/candidates/{candidate_id}/diff` | — | The candidate's diff and metadata; `Cache-Control: no-store` | 404 `no live candidate` or `candidate not found`; 409 `diff unavailable for safe inspection` (a secret was found or the diff is too large) |
| `POST /api/run` | `{"action": str, "speed": number?}` | `{"ok":true,"action":…,"running":bool,"state":…}` | 400 unknown action or bad speed; 409 `no campaign is wired to run` (live mode with no driver) |

`/api/run` actions:
- **Live mode:** `start` \| `run` \| `resume`, `pause`, `stop` \| `restart` \| `reset`. A pause is
  *requested* at once and *acknowledged* only when the driver reaches its next checkpoint.
- **Simulated mode:** `start`, `pause`/`stop`, `restart`/`reset`, `replay`, and `speed`
  (one of 0.5, 1, 2, 4).

Tests: `tests/app/test_server.py`, `tests/app/test_campaign_server.py`.

## WebSocket `/ws`

- Rejects a cross-origin connection with close code **1008**.
- On connect in live mode, it **replays the journal-derived history**, then streams new events.
  A refresh or reconnect restores state and never restarts the run.
- Every message is one JSON event with a `type` and a time `t`. Keys whose value is `null` are dropped.

| `type` | Fields | Meaning |
|---|---|---|
| `run_state` | `state` (`idle`, `running`, `verifying`, `patching`, `paused`, `done`), `engagement`, `target`, `model`, `mode`, `red_backend` | Run lifecycle; `mode` is never hidden, so a recording can't pass as live |
| `agent_status` | `agent` (`orchestrator`, `red`, `blue`), `status` (`idle`, `thinking`, `tool`, `waiting`, `done`), `activity` | What each agent is doing |
| `handoff` | `from`, `to`, `reason`, `directive` | One agent hands work to another; `directive` is descriptive prose, never a payload |
| `step` | `agent`, `index`, `thought`, `action`, `observation` | One reasoning or tool step |
| `scope_decision` | `agent`, `target`, `decision` (`allow`, `deny`), `rule` | The scope guard's verdict for a target |
| `finding` | the `Finding` schema (`src/ares/findings.py`), plus `type` | A finding; the verdict stays `needs_validation` without executed proof |
| `loop_state` | `finding_id`, `phase` (`exploit`, `patch`, `retest`, `closed`), `note` | Where a finding is in the exploit → patch → re-test loop |
| `candidate` | `id`, plus candidate metadata | A Blue patch candidate and its status |
| `usage` | `tokens_in`, `tokens_out`, `cost_usd`, `elapsed_s`, `steps` | Running usage; token and dollar figures are kept apart and never inferred |
| `log` | `level` (`info`, `warn`, `error`), `text`, `agent` | Operator-visible messages, including recoverable errors |

Contract tests: `tests/app/test_events.py` (event shapes; it failed when a new event type was
added without updating it, commit `79acc3f`), and `tests/app/console.test.cjs` (how the
console renders them).

## Internal contracts (not HTTP)

- **Status axes:** `src/ares/game/contracts.py`. Native verdict, planner review, executed
  evidence and independent verification are separate, and can't be collapsed into one another.
- **ARTEX transport:** the `ArtexTransport` protocol in `src/ares/game/artex_adapter.py`.
- **Blue:** `BlueSystem.remediate` in `src/ares/eval/blue/protocol.py`, wrapped losslessly by
  `src/ares/game/blue_adapter.py`.
- **Journal:** `src/ares/game/journal.py`. It is the single state writer; each intent is
  recorded before its action, and results are immutable references.
