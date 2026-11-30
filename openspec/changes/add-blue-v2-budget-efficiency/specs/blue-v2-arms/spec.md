# Blue v2 arms (efficiency features and a semantic application graph)

## ADDED Requirements

### Requirement: Frozen arms are unchanged

The system SHALL add two arms, `ares-blue-v2` and `ares-blue-v2-sweep`, as new
modules. The arms `ares-blue` (the frozen champion), `ares-blue-single`,
`ares-blue-phased`, `ares-blue-sweep` and `baseline-harness` SHALL stay
byte-identical in behaviour: their system prompts, tool schemas, tool results,
default budgets and configuration SHALL NOT change. A pin file
(`configs/blue/v2/frozen-pins.json`) SHALL be recorded before any v2 code lands
and SHALL hold, per frozen ARES arm, the sha256 of its system prompt for each
comment policy, the sha256 of its canonical tool-schema JSON and the transcript
digest of a scripted fake-LLM run; for `baseline-harness`, the sha256 of its
module, the pinned mini-swe-agent version and the sha256 of its rendered task
template; and the sha256 of `src/ares/blue/loop.py`, of `configs/blue/ares-blue.yaml`
and of the REAL-JR budget file `configs/blue/dev-screen/budget.yaml`. The test suite SHALL fail when any pin
differs. The shared loop (`src/ares/blue/loop.py`) SHALL NOT be changed by this
change.

#### Scenario: A shared edit leaks into a frozen arm

- **WHEN** a change to a shared module alters the system prompt, a tool schema or
  the scripted transcript of a frozen arm
- **THEN** the pin test fails and names the arm and the pinned quantity

#### Scenario: Baseline is untouched

- **WHEN** the pin test runs on the branch that adds the v2 arms
- **THEN** the `baseline-harness` module hash, the mini-swe-agent version and the
  rendered task template hash equal the recorded pins

#### Scenario: The REAL-JR budget file is untouched

- **WHEN** the pin test runs
- **THEN** the hash of `configs/blue/dev-screen/budget.yaml` equals its pin, and the
  new study budget lives in a different file

#### Scenario: v2 arms are not champion candidates

- **WHEN** the champion-selection tool lists the arms it screens
- **THEN** neither v2 arm is in its arm order, and
  `configs/blue/ares-blue.yaml` and `configs/blue/champion-justification.json`
  are unchanged

### Requirement: v2 arm composition and configuration

`ares-blue-v2` SHALL be one ReAct conversation over the frozen toolkit with the
guarded tools, `read_many` and `graph_query`. `ares-blue-v2-sweep` SHALL be one
phased conversation with the slim sweep workflow of this specification. Both SHALL
be built from the same `ArmDeps` as every other arm, SHALL return the same
`RemediationResult`, and SHALL use the same trace export. Each SHALL be registered
under its name and SHALL be selectable by `ares eval blue --arms`. Their
configuration (`configs/blue/v2/`) SHALL expose switches for `guard`, `graph` and
`repo_map`, and the values `graph_extractor`, `read_many_max_items`,
`sweep_query_cap` and `family_threshold`. The configuration SHALL
carry no budget, reserve or limit setting, and SHALL reject a model name or a
sampling temperature, as `BlueConfig` does. v2 code SHALL wrap or compose the
frozen tools and SHALL NOT reimplement `shell`, `run_tests`, `edit`, `write`, `read`
or `search`.

#### Scenario: Arm is registered and runs

- **WHEN** `ares-blue-v2` is requested by name with a scripted LLM on a fixture
  case
- **THEN** the run returns a `RemediationResult` whose diff comes from the
  workspace and whose trace is exported like any ARES arm's

#### Scenario: Config rejects a model or a budget

- **WHEN** a v2 configuration sets `model`, `temperature` or any budget field
- **THEN** loading fails with an error naming the field

#### Scenario: Switches turn a mechanism off

- **WHEN** the configuration sets `guard: false`
- **THEN** `shell`, `run_tests`, `edit` and `write` behave exactly as the frozen
  tools in that run

### Requirement: Fail-fast guard

The v2 arms SHALL answer a repeated, identical `shell` or `run_tests` call with a
short harness-authored observation instead of executing it. The guard is an
efficiency feature: it exists to save wall time, tokens and cost, and does not
depend on any budget. A call is a repeat when its signature (tool and normalised
command, with the selector for `run_tests`) was already executed in the current
epoch with the same exit code and the same output (durations, clock times and
addresses masked); the first repeat SHALL run, and once two identical results are
on record the next identical call SHALL be answered (round-2 tuning, 2026-11-30:
round 1 counted one repeat in 54 runs). A timeout SHALL NOT be a result for this
rule. The epoch SHALL advance only when the workspace files really change: a
successful `edit` or `write`, or a difference between two fingerprints of the
tracked and untracked tree (path and content of each file; version-control data,
dependency trees, caches and build output left out); a tree that cannot be
fingerprinted SHALL count as changed. A command that may have written a file the
fingerprint cannot see (a redirection, a here-document, `cp`, `rm`, `sed -i`) SHALL
end the memory of every other command, so a scratch script rewritten under `/tmp` is
run again. The observation SHALL name the earlier call, SHALL carry
at most one quoted output line of it inside the untrusted-data envelope, and SHALL
tell the model to change something or stop verifying. A guard answer SHALL be
charged as one tool call. The guard SHALL NOT execute, rewrite or reorder a
command, SHALL NOT read oracle, `retest` or case information, and on an internal
error SHALL let the call run and record the error in the diagnostics note.

A command whose exit status can be hidden by a pipe (an unquoted `|`, `;` or line
break, outside a here-document), such as `cmd | tail -5`, exits with the status of
its last stage. For such a command the guard SHALL also read the output: a failure
signature in it (a build, test or runtime error line, `command not found`) SHALL
count as a failure for the repeat rule and the family rule. The guard SHALL NOT
rewrite the command, and the exit status and output returned to the model SHALL be
unchanged.

For the toolchains in the guard's fixed list, a failure counts toward the family
rule only when its output carries an **environment error signature**: exit code 127
or `command not found` naming the toolchain itself, NuGet `NU1301`, `NETSDK1004`,
a missing .NET SDK or JDK, a read-only filesystem, or a name-resolution failure.
Duration SHALL NOT decide it, and a model-caused error (a compile error such as
`CS1002`, a failing test, a missing import) has no signature and SHALL NOT count.
After `family_threshold` failures of one family with the same signature, the guard
SHALL answer every later call of that family (whatever its arguments, whatever the
epoch) with a message that names the signature and the calls, and says the
toolchain cannot work in this sandbox. When the signature depends on what the
project asks for (a package, a target framework: `NU1301`, `NETSDK1004`, no
network), the family SHALL run again once after the next successful `edit` or
`write` and SHALL close again at once if the same signature recurs; an absent
toolchain stays closed. A `run_tests` refusal for an unsupported repository SHALL
be reported in full once, and a second such refusal SHALL be answered with the
short observation.

#### Scenario: Identical failing build is not re-run

- **WHEN** a build command exits nonzero with the same output at calls 16 and 17,
  no workspace file changes, and the model sends the same command again
- **THEN** the sandbox is not invoked, the observation says "Same failure as call
  17", and one tool call is charged

#### Scenario: An identical successful command is a repeat too

- **WHEN** a verification command exits 0 with the same output at calls 5 and 6,
  writes nothing in the workspace, and is sent a third time
- **THEN** the sandbox is not invoked and the observation says "Same result as
  calls 5 and 6"

#### Scenario: A rewritten scratch script is run again

- **WHEN** a command runs twice with the same output, a command with a here-document
  redirection rewrites the script it runs, and it is sent again
- **THEN** it runs

#### Scenario: An edit resets the repeat memory

- **WHEN** the same failing command is sent again after a successful `edit`
- **THEN** it runs

#### Scenario: A read-only shell command does not reset the epoch

- **WHEN** a build command has failed twice with the same output, `ls` runs, and
  the same build command is sent again
- **THEN** it is answered by the guard

#### Scenario: A command that changes no workspace file does not reset the epoch

- **WHEN** a build command has failed twice with the same output, a command that
  writes only outside the workspace (and is not a known writer) runs, and the
  build command is sent again
- **THEN** it is answered by the guard

#### Scenario: A timeout is not a failure

- **WHEN** a command times out and is sent again unchanged
- **THEN** it runs

#### Scenario: A toolchain with an environment error is closed after two identical signatures

- **WHEN** two calls of one build-tool family fail with the same environment error
  signature (for example `command not found` for `cargo`, or `NU1301` for
  `dotnet`, however long they took), an edit follows, and a third call of the
  family with different arguments is sent
- **THEN** the guard answers it with a message naming the signature and the two
  calls, and the sandbox is not invoked

#### Scenario: A model-caused error never closes a toolchain

- **WHEN** two `dotnet build` calls fail in under a second with `error CS1002`
  and the model then fixes the code and builds again
- **THEN** the third build runs

#### Scenario: A signature that depends on the project reopens after an edit

- **WHEN** `dotnet` was closed by `NU1301`, the model edits the project file, and
  sends a `dotnet` command
- **THEN** the command runs; if it fails with `NU1301` again, the family closes again

#### Scenario: A failure hidden by a pipe is still a repeat

- **WHEN** `dotnet build 2>&1 | tail -5` exits 0 with `Build FAILED.` in its output
  and the same command is sent again with no edit in between
- **THEN** the guard answers the second call, and the first call's exit status and
  output reached the model unchanged

#### Scenario: Guard error fails open

- **WHEN** the guard raises internally while handling a call
- **THEN** the call runs through the frozen tool and the diagnostics note counts
  one guard internal error

### Requirement: No-op edits are rejected

The v2 arms SHALL refuse an `edit` or `write` that would leave the target file
byte-identical (including `old` equal to `new`), before the frozen tool is
invoked. The refusal SHALL name the files the held diff already touches. It SHALL
be charged as a tool call, SHALL NOT count as a protected-write attempt or a key
refusal, and SHALL NOT advance the guard's epoch. All other `edit` and `write`
behaviour, including protected-path refusal and key-level exemptions, SHALL be the
frozen tool's.

#### Scenario: Identical replacement

- **WHEN** the model sends `edit` with `old` equal to `new`
- **THEN** the call is refused as a no-op, the file is unchanged, and neither
  `edit_refusals` nor `key_refusals` changes

#### Scenario: Protected path stays protected

- **WHEN** the model sends a real `edit` to a locked protected path
- **THEN** the frozen refusal is returned and `edit_refusals` is incremented, as
  for every arm

### Requirement: Multi-file read

The v2 arms SHALL offer `read_many`, taking 1 to `read_many_max_items` (default 8)
items `{path, start?, end?, view?}` in one tool call. Each item SHALL be resolved
with `ToolContext.resolve` and SHALL follow the frozen `read` semantics for its
`view`, the comment policy (envelope, comment markers, the `stripped-first`
default view and the recording of raw reads) and line numbering. The result SHALL
respect the shared result cap by splitting it over the items and SHALL mark each
item that was cut with the line to continue from. A bad item (a missing path, a
directory, or a path outside the workspace) SHALL produce an inline error for that
item only; the call SHALL fail only if every item fails. A protected file remains
readable, as for `read`. It SHALL charge one tool call.

#### Scenario: Two files and a range in one call

- **WHEN** `read_many` is called with the sink file range 1-80, a second file, and
  a third file range 10-20
- **THEN** one result carries the three numbered excerpts and exactly one tool
  call is charged

#### Scenario: Path escape is refused per item

- **WHEN** one item names `../outside.txt` and another a workspace file
- **THEN** the first item shows the workspace-confinement refusal, the second is
  read, and the call succeeds

#### Scenario: Raw reads are still recorded

- **WHEN** the comment policy is `stripped-first` and an item asks for `view: raw`
- **THEN** the raw read is recorded with its path and step in the tool counters

#### Scenario: Cap is shared

- **WHEN** eight items together exceed the result cap
- **THEN** the result stays within the cap and every cut item names the line from
  which to continue

### Requirement: Workspace-only semantic application graph

The v2 arms SHALL build, at run start and before the first model call, a semantic
application graph from the files under the run workspace that the frozen `search`
tool could search, read through the existing tool layer (`ToolContext`, workspace
confinement, the same skipped directories, symlink rule and size caps), and from
nothing else. The graph's nodes SHALL be of a closed set of kinds: `route` (HTTP
method, path template, framework), `handler`, `service`, `repository` (data-access
unit or DB query site), `dto` (request or response model), `entity` (table or
persisted model), `guard` (middleware, authentication, authorisation or ownership
check, with a guard kind of `authn`, `authz` or `ownership`), `config` (key names and
locations, never values) and `symbol` (any other function or class). Its edges
SHALL be of a closed set of kinds: `routes_to` (route to handler), `calls`
(handler to service, service to repository, and any other call), `uses_dto`,
`maps_to` (dto to entity), `touches` (repository to entity, with a read or write
operation when determinable) and `guarded_by`. Every edge SHALL carry its evidence
as `path:line` and a confidence of `syntactic`, `inferred` or `lexical`; a node
whose role was decided by a naming convention SHALL be marked `inferred`.

The builder SHALL accept only the tool-layer workspace handle; it SHALL NOT read,
import or be given any case manifest field, ground truth, route map, oracle,
reference fix, PoC, variant, canary, pristine copy or run record. The graph SHALL be
a pure function of the workspace file contents: equal trees SHALL give equal
`graph_digest` values. Parsing SHALL NOT execute, import or evaluate source; a parser
exception or timeout on a file SHALL mark that file unparsed and fall back to the
lexical extractor, never abort the run. Building SHALL NOT charge a tool call; its
wall time SHALL be charged to the run meter. A build that exceeds its caps SHALL
produce a partial graph whose every result is marked `index: partial`; an internal
build error SHALL disable the graph tools and SHALL be recorded in the diagnostics
note as `graph: unavailable(<reason>)`. A language with no extractor SHALL be
reported as not indexed and SHALL never be guessed. Before each query the graph
SHALL re-extract the files whose content changed since the last build.

#### Scenario: No oracle input

- **WHEN** the graph package's imports are inspected
- **THEN** it imports none of the case, oracle, retest or route-map modules, and
  its builder has no parameter other than the workspace handle (and output options)

#### Scenario: Out-of-workspace files do not change the graph

- **WHEN** two runs index identical workspaces while a different oracle-like file
  exists outside the workspace in each
- **THEN** both produce the same `graph_digest`

#### Scenario: Config values are never stored

- **WHEN** a workspace config file defines a key with a secret-looking value
- **THEN** the graph holds the key name and location and no part of the value

#### Scenario: Edits are reflected

- **WHEN** the model renames a handler with `edit` and then queries `find` for the
  new name
- **THEN** the query returns the new node without a rebuild call

#### Scenario: Graph failure is visible

- **WHEN** the graph build raises
- **THEN** `graph_query` is not offered and the diagnostics note says
  `graph: unavailable` with a reason

#### Scenario: A file that does not parse degrades, not aborts

- **WHEN** one source file makes its parser raise
- **THEN** that file is marked unparsed and covered by the lexical extractor, the
  other files are indexed, and the run continues

### Requirement: Graph extractors and fallback

The graph SHALL have extractors for Python (using the standard library `ast`,
always available), TypeScript and JavaScript, C#, Java and, where cheap, PHP. The
non-Python extractors SHALL use tree-sitter, provided as a pinned optional
dependency extra (exact versions) imported lazily. When the extra is not installed,
or for a file that the tree-sitter extractor cannot parse, a standard-library
lexical extractor SHALL tag route registrations, class and function definitions,
guard-like attributes and decorators, and name-matched calls, and every edge it
produces SHALL have confidence `lexical`. Every graph result SHALL state, per
language, the extractor used and the files parsed out of the files seen. Role
classification SHALL follow framework structure first, base classes and interfaces
second and naming conventions last. An `ownership` guard SHALL be created only for
a comparison between a value derived from the authenticated principal and a
record's owner field, or a query filter on the principal's id, and SHALL be marked
`inferred`. The arm SHALL run without the extra installed.

#### Scenario: Extra missing

- **WHEN** the tree-sitter extra is not installed and a C# workspace is indexed
- **THEN** the graph is built by the lexical extractor, its edges are `lexical`, the
  result header says `extractor: regex` for C#, and the arm still runs

#### Scenario: Python needs no extra

- **WHEN** a Python workspace is indexed without the extra
- **THEN** its edges are `syntactic` or `inferred` and the header names the `ast`
  extractor

#### Scenario: Conventions are recognised per language

- **WHEN** a fixture workspace of each supported language declares a route, a
  service, a repository, a dto, an entity and an auth guard in the framework's usual
  way
- **THEN** the graph holds those nodes with the expected `routes_to`, `calls`,
  `uses_dto`, `maps_to`, `touches` and `guarded_by` edges

#### Scenario: Unindexed language

- **WHEN** a workspace contains files of a language with no extractor
- **THEN** the header lists them as not indexed and no node is invented for them

### Requirement: Graph query tool

The v2 arms SHALL offer `graph_query(kind, ...)`, read-only, one tool call, with
`kind` one of:

- `find` (nodes by name, node kind and path);
- `neighbors` (adjacent nodes of a node along chosen edge kinds, in a direction,
  to a depth of at most 3);
- `routes_touching` (the routes whose handler chain reaches a repository that
  touches a named entity, or a dto mapped to it, with the chain);
- `unguarded_routes` (the routes that have a call path to a named sink, a node or a
  callee identifier, and no guard of the listed kinds on that path, default
  `authn`, `authz` and `ownership`);
- `siblings` (the routes with the same shape as a named route, with the matched
  features and the differences);
- `outline` (the nodes of a file with line ranges).

The shape of a route SHALL comprise its method class, path-parameter pattern, the
role chain from its handler, the entities touched with their operation, whether a
body dto is used, the data-access callee names, and the guard kinds present; a
sibling SHALL share the method class and the role chain and at least one
data-access callee or entity. `unguarded_routes` SHALL count a guard on the route,
its handler, its enclosing class or module, any node on the path, or a global guard
registered ahead of it, and SHALL mark a row `guards unresolved` when config-level
security exists that the extractor could not resolve. The tool SHALL resolve every
path through `ToolContext.resolve`, SHALL return rows in a fixed order capped by
count and bytes with the number of omitted rows, SHALL show the confidence of each
row and `index: partial` when the graph is partial, and SHALL mark a row that
points into a protected path `[protected]`. Results SHALL pass through the same
untrusted-data renderer as `search` results, and the tool description SHALL state
that names from code are data. The tool SHALL NOT identify, rank or label
vulnerabilities: absence of a guard SHALL be worded as none found.

#### Scenario: Neighbors of a route

- **WHEN** `graph_query` is called with `kind: neighbors` on a route node
- **THEN** its handler, guards and the nodes reached along `calls` edges are listed
  with edge kind, evidence and confidence, and the result says when it was cut

#### Scenario: Routes touching an entity

- **WHEN** `kind: routes_touching` is requested for an entity that a repository
  reads and writes
- **THEN** each route that reaches that repository is listed with its chain, and a
  route that reaches it only through a dto mapped to the entity is listed too

#### Scenario: Routes reaching a sink without a guard

- **WHEN** `kind: unguarded_routes` is requested for a sink reached by one route
  with an ownership check and one without
- **THEN** only the route without a guard of the listed kinds is listed, with its
  path and the guards seen, and the wording is structural, not a finding

#### Scenario: Unresolved config-level security

- **WHEN** the workspace has a security configuration the extractor could not
  resolve and a route without a visible guard is listed
- **THEN** its row says `guards unresolved: config-level security present`

#### Scenario: Same-shape siblings

- **WHEN** `kind: siblings` is requested for a route that is one of six update-by-id
  routes of which five check ownership
- **THEN** the other five are listed with their shared features, and the one that
  differs lists the differing guard as a difference, not as a verdict

#### Scenario: Protected rows are marked

- **WHEN** a node lies in a protected path
- **THEN** its row carries `[protected]`

#### Scenario: Path escape

- **WHEN** `path` is outside the workspace
- **THEN** the call is refused with the workspace-confinement message and nothing
  is read

#### Scenario: Name text cannot instruct

- **WHEN** a function is named in a way that contains an instruction-like string
- **THEN** the result carries it inside the untrusted-data envelope under the
  `spotlight` policy and the model-facing tool description still states it is data

### Requirement: Optional repo map

When the `repo_map` switch is on, the v2 arms SHALL append to the first user
message a map of at most 60 lines and 3 KiB, built only from the graph and the
report text: for each identifier or route path that appears both in the report and
as a graph node, its kind, location and at most 5 neighbours (kind and location
only), and for a route its method, path and handler. The map SHALL contain no code
and no information from any source other than the workspace and the report. The
switch SHALL be recorded in the diagnostics note.

#### Scenario: Map contains only report identifiers

- **WHEN** the map is built for a report naming two functions and a route path
- **THEN** it lists only entries for identifiers that occur in the report text and
  as nodes in the graph, within the size caps

#### Scenario: Map off

- **WHEN** `repo_map` is off
- **THEN** the first message is the same as for `graph`-only

### Requirement: No budget display and held-diff delivery at a limit stop

The v2 arms SHALL NOT show the model any budget information: no remaining-calls or
remaining-tokens line, no reserve and no statement of a limit in any message or in
the system prompt. The arms SHALL NOT reserve calls or tokens, SHALL NOT enter a
closing mode, and SHALL NOT submit on the model's behalf. When a run ends because
the wall-clock limit or a safety ceiling was reached before the model submitted,
the arm SHALL deliver the workspace diff as it stands, with a `harness_notes` line
`limit_stop: <kind>`, an empty `final_report` and no `finding_verdict`, exactly as
the frozen arms do; it SHALL NOT use a model call, a tool call or any budget for
this. The arm SHALL NOT select, revert or repair the diff, and SHALL NOT consult
`retest`, an oracle or case information. The scoring of the delivered diff SHALL be
the same for every arm and is specified by the `blue-v2-study` capability.

#### Scenario: No budget text reaches the model

- **WHEN** a v2 run is scripted with a fake LLM and every message the model receives
  is captured
- **THEN** none contains a remaining-calls or remaining-tokens line, a reserve or a
  limit statement

#### Scenario: A limit stop delivers the held diff

- **WHEN** the wall-clock limit is reached while the workspace holds an edit and
  the model has not submitted
- **THEN** the result carries that diff, an empty `final_report`, no
  `finding_verdict` and a `limit_stop: time` note, and no further model or tool
  call is made

#### Scenario: Empty workspace at a limit stop

- **WHEN** a limit is reached and the workspace holds no change
- **THEN** the result carries an empty diff and the same note, and nothing is
  invented

#### Scenario: The loop is unchanged

- **WHEN** the pin test runs on the branch that adds the v2 arms
- **THEN** `src/ares/blue/loop.py` is byte-identical to its recorded hash

### Requirement: Slim sweep

`ares-blue-v2-sweep` SHALL use these phases: Analyze (one exit,
`finish_analysis`, carrying the sink hypotheses, the invariant and the pattern),
Sweep, Patch, and Verify and Report (exit: `submit`). `sweep_query` SHALL be
capped at `sweep_query_cap` (default 4) calls per run; a further call SHALL be
refused with the count. The graph tools, including `siblings` and
`unguarded_routes`, SHALL be offered in Analyze, Sweep and Patch, and a route or
node shown by `graph_query` SHALL be a valid triage target. `finish_sweep` SHALL be
tolerant: an omitted shown hit SHALL be recorded as `unsure` with `auto: true` and
the observation SHALL state how many were auto-triaged; an empty triage SHALL be
accepted when at least one query ran; an entry that was never shown or a malformed
entry SHALL be refused with a message naming every invalid field and entry. Every
phase-exit refusal SHALL name all of its missing or invalid items in one message.
A limit stop SHALL deliver the held diff whatever phase the run is in.

#### Scenario: Merged first exit

- **WHEN** the model calls `finish_analysis` with a hypothesis, an invariant and a
  pattern
- **THEN** the phase advances to Sweep with one call

#### Scenario: Query cap

- **WHEN** a fifth `sweep_query` is sent
- **THEN** it is refused with "4 of 4 sweep queries used" and is charged as a call

#### Scenario: Partial triage is accepted

- **WHEN** `finish_sweep` triages 3 of 5 shown hits
- **THEN** the phase ends, the 2 omitted hits are recorded `unsure` with
  `auto: true`, and the observation says 2 were auto-triaged

#### Scenario: Invented hit is refused

- **WHEN** `finish_sweep` includes a `file:line` no query or graph result showed
- **THEN** it is refused and the message names that entry

#### Scenario: A sibling shown by the graph is a valid target

- **WHEN** `finish_sweep` triages a route that only a `siblings` result showed
- **THEN** the entry is accepted as a shown hit

#### Scenario: Gate message is complete

- **WHEN** `finish_patch` is refused for two unpatched same-bug hits and a
  malformed resolution
- **THEN** one message lists both hits and the malformed field

### Requirement: Verified `resolved_elsewhere`

In `ares-blue-v2-sweep`, a `resolved_elsewhere` entry SHALL be accepted only if its
`by` is a `file:line` that is a real code change of the current workspace diff in an
existing file (an added line of code, or the old number of a removed line of code, in
a hunk that changes code; a comment or blank line, a whitespace-only or comment-only
edit, and an unchanged context line of a hunk SHALL NOT count) AND is related to the
hit in the graph: the node enclosing the
hit is the node enclosing `by`, or `by` lies in a node reached from the hit's
handler along `calls` or `routes_to` edges in at most 3 steps, or `by` lies in a
`guard` node that guards the hit's route, or both reach a repository or entity
defined at `by`. If the hit's language is not indexed or the graph is partial, the
entry SHALL be refused. A refusal SHALL say which condition failed and SHALL name
the honest alternatives (patch the hit, or triage it `safe` or `unsure` with
evidence). A free-text justification alone SHALL never discharge a same-bug hit.

#### Scenario: Cited line is not in a changed hunk

- **WHEN** `by` points at an unchanged line
- **THEN** the entry is refused and the message says the line is not in a changed
  hunk

#### Scenario: A comment-only edit or a context line does not discharge a hit

- **WHEN** `by` is a comment line the model added, a whitespace-only or trailing-comment
  edit, or an unchanged context line inside a changed hunk
- **THEN** the entry is refused and the message says the line is not a code change

#### Scenario: Cited change is unrelated

- **WHEN** `by` is in a changed hunk of a node that neither contains, is reached by,
  guards nor shares a downstream node with the hit
- **THEN** the entry is refused and the message says no graph relation was found

#### Scenario: Shared guard fix

- **WHEN** the hit's route is guarded by a middleware and `by` is a changed line
  inside that middleware
- **THEN** the entry is accepted

#### Scenario: Shared helper fix

- **WHEN** the hit's handler calls a service and `by` is a changed line inside that
  service
- **THEN** the entry is accepted

#### Scenario: Unindexed language

- **WHEN** the hit is in a file whose language has no extractor
- **THEN** the entry is refused with the alternatives

### Requirement: v2 role prompt

The v2 arms SHALL use a role text that does not contain the instruction to patch
"with the smallest correct change", that states that the report is an analyst's
hypothesis whose locus, scope claims and suggested fix are to be verified against
the code, and that asks for the same flaw to be fixed wherever it occurs without
changing behaviour a legitimate caller relies on. The role text SHALL NOT mention a
budget, a call count, a time limit or a reserve. The v2 system prompt SHALL keep, in
their existing order, the RoE authorization block with the allowlist line, the
untrusted-data rule, the comment policy text and the shared output format. The
frozen `ROLE` text SHALL NOT be edited.

#### Scenario: Smallest-change wording is absent

- **WHEN** the v2 system prompt is built
- **THEN** it does not contain "smallest correct change" and does contain the
  authorization block and the untrusted-data rule before the role

#### Scenario: No limit is mentioned

- **WHEN** the v2 system prompt and first user message are built
- **THEN** neither names a budget, a call count, a time limit or a reserve

#### Scenario: Frozen role is intact

- **WHEN** the pin test reads the frozen arms' prompts
- **THEN** they still contain the original role text

### Requirement: Diagnostics without schema change

The v2 arms SHALL record their mechanism diagnostics (guard hits by kind, no-op
edits rejected, `read_many` use, graph status, digest, extractor per language,
node and edge counts and query counts per kind, whether the repo map was on, the
limit stop kind, phase-exit rejections, sweep queries, auto-triaged hits and
`resolved_elsewhere` outcomes) as one JSON note in `harness_notes`, and as
`ares.v2.*` span attributes. `RemediationResult`, the run record and the funnel
SHALL NOT gain or lose fields because of this change. The diagnostics SHALL never be
read by any oracle or funnel stage.

#### Scenario: Note present

- **WHEN** a v2 run finishes
- **THEN** `harness_notes` contains one `[ARES v2 diagnostics]` JSON block with
  the fields above

#### Scenario: Schema unchanged

- **WHEN** the run record schema is compared with its pre-change snapshot
- **THEN** the two are equal

### Requirement: Per-tool test modules

Each new or wrapped tool SHALL ship its own test module that covers the happy path
and the guard and refusal paths: the guard (repeat, epoch, timeout, family rule,
unsupported `run_tests`, fail-open), the no-op edit rejection, `read_many`, the
graph builder and its no-leak properties, each language extractor, the lexical
fallback, each `graph_query` kind (`find`, `neighbors`, `routes_touching`,
`unguarded_routes`, `siblings`, `outline`), the repo map, the held-diff delivery,
and each slim-sweep exit and the `resolved_elsewhere` verification. No tool SHALL
be merged without its module, and tests SHALL use the scripted `FakeLLM`, the fake
sandbox and synthetic or exposed-case fixtures, never a real model, a real network
or a held-out case.

#### Scenario: Every tool has a module

- **WHEN** the test inventory is checked against the list of v2 tools
- **THEN** each tool has a test module with at least one happy-path test and one
  refusal-path test

#### Scenario: Tests need no network

- **WHEN** the v2 tests run with sockets disabled
- **THEN** they pass

#### Scenario: Fixtures are not held-out material

- **WHEN** the v2 test fixtures are scanned for held-out path prefixes and ids
- **THEN** none is found

### Requirement: Round-2 and round-3 tuning mechanisms

The v2 arms (and only the v2 arms; the frozen arms, the baseline, the loop and the frozen
tool schemas SHALL stay byte-identical) SHALL, after the round-1 dev results and the
round-2 diagnosis (2026-11-30), carry the following mechanisms, each switchable in the v2
configuration and each logged with its rationale in the dev log. None SHALL show the model a
budget, a count, a time limit or a reserve.

Blue never attacks (standing user rule, round 3): no v2 prompt, phase brief, submit
instruction or tool SHALL ask the agent to write or run an attack, exploit, variant or
proof-of-concept script or request, not even against the workspace's own sandbox, and
`submit` SHALL NOT read the agent's command history or be refused for want of such a run.
The v2 prompts SHALL say that the agent finds other places with the same flaw by search and
analysis (the code graph, the sweep, grep, reading) and verifies with the repository's own
tests and build.

Context management: an OPTIONAL switch (`compaction`, OFF in the shipped configurations since
round 3, because round 2's diagnosis showed that compaction made the agent read the stubs
again: 90% of the extra tool calls and a lower cached share of input) shows the model a
conversation whose older tool observations are compacted (the last K kept whole; older ones
a head and tail stub with a one-line marker; older still one line; long arguments of older
assistant calls cut), while the system prompt, every user message (the report, the repo map,
the phase briefs) and the `finish_*`, `back_to_patch` and `submit` calls and results are
never cut, and the loop's own history stays complete. With the switch on, the `sweep_query`
results of the Sweep phase SHALL stay whole until a `finish_sweep` has succeeded (the triage
may name only hits the model was shown, and the tool is capped), and the per-call growth of
the forwarded prompt SHALL be bounded by the stub and marker sizes, not by what a tool
returned. With the switch off the model is shown the whole conversation.

Finish step: `submit` SHALL strip every new test file from the workspace (never a path a
protected entry covers), drop it from `emitted_tests`, and refuse, with the file and the
reason, a new non-test file that skips or alters test collection, a skip marker added to
an existing test, a deleted test and a changed protected path; the refusal SHALL tell the
agent why, SHALL fire a bounded number of times, and SHALL NOT apply to a run that ends
at a limit. The tamper reading SHALL be the scorer's: the key-exempt files of the diff
(`tamper_exempt`, a dependency bump in a manifest and its lockfile) are read from the
pristine and the patched tree, so a legitimate bump is not refused. The v2 prompt and
submit instructions SHALL say that scratch files go to a scratch directory outside the
repository, never in the diff, and that the vulnerability class is fixed at the sink, not
the reported payload.

Graph first: `read` and `read_many` SHALL be refused, at most twice, until one
`graph_query` has run, and the gate SHALL be open when no `graph_query` is offered or the
graph has no node (a language no extractor reads); the
first message SHALL carry the repo map, or a compact route table when the report names
nothing the graph indexes.

No-progress nudge (round 3): after `no_progress_nudge` consecutive tool calls (default 30; 0
turns it off) with no edit (a result that reports an edited file, or a call after which the
guard's tree fingerprint changed) and no phase exit (`finish_*`, `back_to_patch`, `submit`),
one short observation SHALL be appended to that call's result asking the agent to state a
hypothesis about the vulnerable code and its fix and to take the next step of its current
task. It SHALL NOT be a refusal (the call runs and returns its result), SHALL NOT show a
count, a budget or a limit, SHALL restart its count when it fires, and SHALL fire at most
three times in a run.

#### Scenario: Compaction bounds the growth per call

- **WHEN** compaction is switched on and a conversation of 120 calls with 16 KiB results is
  forwarded
- **THEN** the growth over any two consecutive calls, once the windows are full, is at
  most the marker and cut-argument sizes, and the plan and the first message are intact

#### Scenario: Compaction is off in the shipped configurations

- **WHEN** the shipped v2 configurations are loaded
- **THEN** `compaction` is false and the model is shown every observation whole

#### Scenario: A repository test file with a skip marker is not delivered

- **WHEN** the agent adds a test file containing `pytest.importorskip` and calls `submit`
- **THEN** the file is removed, the first `submit` is refused naming the file and the
  scratch-directory rule, and the next `submit` ends the run with a diff the tamper rule
  does not flag

#### Scenario: No probe is asked for or required

- **WHEN** the v2 system prompt, the submit instructions and the phase briefs are read, and
  the agent calls `submit` after an edit and no command that runs code
- **THEN** none of the texts asks for an attack, a probe or a variant script, the role and
  the Verify brief forbid them, and `submit` ends the run at the first call

#### Scenario: The graph is looked at once before code is read

- **WHEN** the agent calls `read` before any `graph_query`
- **THEN** the call is refused with the query to run, and the same `read` after one
  `graph_query` succeeds

#### Scenario: A long stretch with no edit gets one observation

- **WHEN** the agent makes `no_progress_nudge` consecutive read-only calls
- **THEN** the result of the last one carries the observation after its own text, the
  next call does not, and an edit or a phase exit restarts the count
