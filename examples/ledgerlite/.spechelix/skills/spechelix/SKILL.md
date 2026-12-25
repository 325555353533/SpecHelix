---
name: spechelix
description: Use when planning, specifying, implementing, reviewing, or archiving any change in a repository that has a .spechelix directory. Enforces intent before code, stable requirement IDs, test-backed evidence, independent review, and safe archive.
---

# SpecHelix — evidence-gated Spec-Driven Development

SpecHelix is the repository's single SDD control plane. It combines three disciplines:

- **Intent (borrowed from Superpowers):** clarify the problem, compare real alternatives, write falsifiable acceptance criteria, and test first.
- **Flow (inspired by Spec Kit + OpenSpec):** a durable constitution and canonical capability specs; changes are additive proposals with deltas, tasks, and an archive.
- **Proof (SpecHelix's enforcement layer):** deterministic checks, command-backed evidence bound to the current workspace fingerprint, and independent review records. Prompts are not gates.

The CLI is `spechelix` (alias `shx`). It works offline without an LLM or API key. Trust the CLI and the files it checks, not a chat transcript.

## Non-negotiable rules

1. **One authority.** `.spechelix/` is the only source of truth for specs, changes, evidence, and archive history. Do not keep a second spec set elsewhere or edit `.spechelix/specs/` directly to make a change pass.
2. **Specify before code.** Every change starts with `spechelix new`. Edit the artifacts under `.spechelix/changes/<id>/`; canonical specs change only through `spechelix archive`.
3. **Stable IDs.** Requirements are `FR-001`, `NFR-001`, etc.; acceptance criteria are `AC-001.1`, etc. Never reuse an ID for different behaviour. Renaming an ID is a breaking change: remove the old requirement and add the new one, keeping the old ID in the archived delta.
4. **No self-certification.** A checkbox, prose claim, or passing `check` on an incomplete change is not proof. Only fresh passing evidence from `spechelix prove` counts for a gate. For `standard` and `deep`, the author cannot record the required independent review; a different reviewer must run `spechelix review`.
5. **Do not game gates.** Do not weaken or delete assertions, gates, or acceptance criteria to get a green result; do not lower a track; do not edit evidence JSON by hand. If a gate is genuinely wrong, change the spec/design visibly with a reason and re-run proof.
6. **Archive only through the CLI.** `spechelix archive` re-checks everything and merges deltas atomically.

## Choose the right track

| Track | Use for | Required artifacts | Required proof |
|---|---|---|---|
| `light` | Small, reversible, low-risk change with no security/privacy/data/API/invariant impact (copy, local docs, trivial fix) | `proposal.md` (Why, What Changes), `tasks.md`, delta spec, `gates.json` | ≥1 fresh passing gate covering every acceptance criterion; all tasks done |
| `standard` | Normal feature or behaviour change | light + `design.md` (Approach, Risks, Verification Strategy); proposal also needs Alternatives Considered | above + fresh independent reviewer pass (reviewer ≠ author) |
| `deep` | High-risk: security/privacy, auth, payments, data migration/loss, public API/contract, cross-cutting architecture, invariant changes, large refactor | standard + proposal Non-Goals + design Rollback | standard + fresh adversarial review pass in addition to independent review |

When unsure, choose the higher track. Classification is a judgement call recorded in the manifest; the evidence gates are what actually protect the project. Never lower a track after review has started.

## Artifact grammar (exact)

`change.json` is created by the CLI. Do not rename fields. Under `.spechelix/changes/<change-id>/`:

- `proposal.md`: level-2 sections `## Why`, `## What Changes`; standard/deep also require `## Alternatives Considered`; deep also requires `## Non-Goals`. Write the *why* and observable change, not implementation detail.
- `design.md` (standard/deep): `## Approach`, `## Risks`, `## Verification Strategy`; deep also `## Rollback`. Use bullets; keep it decision-focused.
- `specs/<capability>/spec.md`: a **delta** with any of these sections:
  - `## ADDED Requirements`
  - `## MODIFIED Requirements` (restate the complete requirement and ALL its acceptance criteria)
  - `## REMOVED Requirements` (include a short reason as the body)
  - Headings inside sections: `### FR-001 Title` (requirement ID pattern: uppercase letters/digits, hyphen, digits), then a normative statement (`MUST`/`SHALL`), then one or more:
    `#### AC-001.1 Title` followed by a Given/When/Then scenario. Use the same numeric suffix as the parent requirement where practical.
  - ADDED IDs must not already exist in the canonical capability; MODIFIED/REMOVED IDs must exist. Empty invented sections fail validation.
- `tasks.md`: one task per line, exactly:
  `- [ ] T001 [FR-001] Small vertical slice of work`
  Use `- [x]` for done, or `spechelix task <change> T001` (never falsify this). Multiple refs are comma-separated: `[FR-001, NFR-001]`. Every task must reference delta requirement IDs, and every ADDED/MODIFIED requirement must be referenced by at least one task. Prefer small, independently verifiable tasks.
- `gates.json`:
  ```json
  {"schema_version": 1, "gates": [
    {"id": "tests", "command": "python -m pytest -q", "acceptance": ["AC-001.1", "AC-001.2"], "timeout": 300}
  ]}
  ```
  `command` is a shell command run from the repository root by `spechelix prove`; it is trusted repo code. Every gate must be run; all acceptance criteria from the delta must be covered by passing gates. Use one or more real commands that execute the relevant tests/checks. Do not point a gate at a command that cannot fail (e.g. `true`).

Example delta:

```markdown
# Delta Spec: url-shortener

## ADDED Requirements

### FR-001 Create short links
The service MUST return a unique short code for every submitted valid long URL.

#### AC-001.1 Valid URL creates a link
- **Given** no existing link for `https://example.com/a`
- **When** the client submits that URL
- **Then** the response is 201 with a short code and a single stored link
```

## Workflow

Run all commands from the repository root (or pass `-C <dir>` before the subcommand).

1. **Orient.** `spechelix status` and read `.spechelix/constitution.md` plus canonical specs for affected capabilities. Use `spechelix next <change>` whenever you lose the thread.
2. **Create.** `spechelix new <change-id> --title "Outcome" --track standard --capability <capability>`. Keep one change = one coherent outcome. For high-risk work add `--author` only if git identity is wrong.
3. **Think before writing (Superpowers discipline).** Brainstorm 2–3 genuinely different approaches (including "do less"). Pick one and record rejected options + why in `## Alternatives Considered` and `design.md`. Identify risks, non-goals, rollback, and the verification strategy before implementation. If an ambiguity changes scope or acceptance, ask the human owner; do not silently guess.
4. **Specify.** Fill the delta with outcome requirements and falsifiable Given/When/Then scenarios. Delete unused placeholder sections. Avoid vague words ("fast", "robust") unless made measurable. A requirement without an observable acceptance criterion is incomplete. Existing behaviour changed by this delta must be MODIFIED explicitly.
5. **Plan.** Write small tasks, each referencing requirements, covering every requirement. Tasks should be vertical slices with observable completion, not "write all tests" / "write all code" horizontal phases.
6. **Implement test-first.** For each task: write the failing test/check for its acceptance criteria and confirm it fails for the right reason; implement the minimum to pass; re-run; refactor only while green. Mark the task done with `spechelix task <change> T00N`. Never mark a task done because code was written.
7. **Prove.** Put real commands in `gates.json`, then run `spechelix prove <change> --all` (or `--gate <id>`). `prove` records exit code, duration, output digests, git state, and a workspace fingerprint. A subsequent edit to the constitution, proposal, design, delta, gates, or source code makes that evidence stale; re-run.
8. **Independent review.** For `standard`/`deep`, a reviewer who is not the author must inspect spec compliance and code quality, run or inspect the evidence, and record:
   `spechelix review <change> --reviewer "<name>" --mode independent --verdict pass --notes "what was checked; residual risks"`
   For `deep`, also record an `--mode adversarial` pass after trying to break the change. Use `changes-requested` when fixing is needed; a reviewer's latest fresh verdict must be `pass`.
9. **Check and trace.** `spechelix check <change>` must exit 0; `spechelix trace <change>` shows every requirement → acceptance → tasks → gate → evidence state. If the canonical spec changed since you created the change, `check`/`archive` refuse with a stale baseline: review the overlap and run `spechelix rebase <change> --reason "..."` (this is a deliberate merge-readiness action, not a rubber stamp).
10. **Archive.** `spechelix archive <change>` runs the full gate again, atomically merges the delta into `.spechelix/specs/`, moves the change into `.spechelix/archive/<date>-<id>/`, and writes `manifest.json` with before/after hashes, evidence digest, and artifact hashes. Then run `spechelix status` and `spechelix doctor`.

## Evidence and limits you must disclose

- `prove` proves that the recorded command exited 0 on the fingerprinted inputs; it cannot prove that a test is well-designed or that the command covers every semantic nuance. Independent review and adversarial thinking cover that gap. Never describe a passing gate as stronger than it is.
- Evidence and review files are local JSON with content hashes, not external notarization. A malicious actor with write access to the whole repo can rewrite them; use branch protection, code review, and CI verification (`spechelix check`) for team trust.
- If a task is blocked, record why in `tasks.md` as a note and leave the checkbox open. Do not fill in evidence manually; do not use `--force` (it does not exist for gates).
- `light` skips formal design and independent review only. It never skips tests, traceability, or archive safety.

## Status meanings

`draft` → essential spec artifacts incomplete or invalid; `specified` → design/tasks incomplete; `planned` → tasks ready, none done; `in_progress` → some tasks done; `implemented` → all tasks done, verification incomplete; `verified` → every check passes and archive is allowed.
