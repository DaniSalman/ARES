# How ARES makes design decisions

> **The rule.** No pull request is merged and no design choice is treated as
> settled until its decision points have been written down, every realistic
> alternative has been evaluated, and the decision has been recorded in this
> vault. When the options differ on something we can measure, we build the
> alternatives and benchmark them first. A recommendation is not a decision.

This applies to humans and AI agents alike. An agent may draft decision records,
propose options and run benchmarks, but it never ratifies, votes or merges on a
teammate's behalf.

## The steps

1. **Name the decision point.** Phrase it as a question with more than one
   answer ("Where is HTTP scope enforced?"), not as a solution.
2. **List the alternatives.** Every realistic option, including "do nothing" and
   "defer", each with how it works, pros and cons. One-option records are a smell.
3. **Choose the criteria.** What "better" means here, in priority order (for
   ARES, usually: scope safety → correctness of confirmation → what the grader
   can inspect → effort before the deadline → speed/cost).
4. **Gather evidence.** Check facts against primary sources and cite them. If
   the options differ on something measurable, write a benchmark plan in
   [`benchmarks/`](benchmarks/README.md), build the alternatives as spikes, run it,
   and record the raw numbers.
5. **Decide.** The owner of the area decides; decisions that cross areas need
   the affected owners. Fill in *Decision* with who, when and why, and set
   `status: accepted`.
6. **Then implement / merge.** The PR links the decision record. A PR whose
   decision record is not `accepted` stays in draft.

## When is a benchmark required?

| Situation | Benchmark? |
|---|---|
| Options differ on safety (can something escape scope?) | **Yes** — an adversarial test suite |
| Options differ on agent quality, cost or speed | **Yes** — same targets, same model, several runs |
| Options differ on effort only, and the choice is cheap to reverse | No — record the reasoning |
| Pure convention (naming, folder layout) | No — record it briefly |

## Statuses

`proposed` → `evaluating` (benchmark or spike in progress) → `accepted` or
`rejected` → later possibly `superseded` (link the replacement both ways).

## Where things go

| What | Where |
|---|---|
| The list of every decision and its status | [`DECISIONS.md`](DECISIONS.md) |
| One decision per file | [`decisions/`](decisions/) — `NNNN-short-slug.md`, from [`templates/decision.md`](templates/decision.md) |
| Benchmark plans and results | [`benchmarks/`](benchmarks/README.md), from [`templates/benchmark.md`](templates/benchmark.md) |
| One note per system component, linking the decisions that shape it | [`components/`](components/), from [`templates/component.md`](templates/component.md) |

## Using the vault in Obsidian

1. In Obsidian: **Open folder as vault** → choose the repo's `docs/` folder.
2. Settings → Core plugins → turn on **Templates** (the folder is already set to
   `templates`). Graph view, Backlinks and Properties are on by default.
3. New decision: create a note in `decisions/`, run *Templates: Insert template*
   → `decision`, then add a row to [`DECISIONS.md`](DECISIONS.md).
4. Open **Graph view**: decisions, benchmarks and components are colour-grouped.
   A decision with no links to a component is a smell.

**Link format:** the vault uses ordinary relative Markdown links
(`[text](../components/x.md)`), not `[[wikilinks]]`, so every note also renders
and links correctly on GitHub. Code is referenced by repo path in the note's
properties (`code:`), because `src/` is outside the vault.
