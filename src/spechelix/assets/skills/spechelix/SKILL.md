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
4. **No self-certification.** A checkbox, prose claim, or passing `check` on an incomplete change is not proof. Only fresh passing evidence from `spechelix prove` counts for a gate. For `standard` and `deep`, the author cannot record the required independent review; a different reviewer must run `spechelix review`. For `deep`, the independent and adversarial passes must come from two different reviewer names. Open blocker/major findings can only be closed by the reviewer who raised them, in a later review on a changed fingerprint.
5. **Do not game gates.** Do not weaken or delete assertions, gates, or acceptance criteria to get a green result; do not lower a track; do not edit evidence JSON or review records by hand. If a gate is genuinely wrong, change the spec/design visibly with a reason and re-run proof. If a light change needs to modify or remove any existing requirement (even wording with unchanged ACs), raise it with `spechelix retrack` and follow the stronger track.
6. **Archive only through the CLI.** `spechelix archive` re-checks everything and merges deltas atomically.

## Choose the right track

| Track | Use for | Required artifacts | Required proof |
|---|---|---|---|
| `light` | Small, reversible, low-risk change with no security/privacy/data/API/invariant impact. May ONLY ADD new requirements. Cannot MODIFY or REMOVE existing requirements (not even wording/title with identical ACs: changed wording can invert normative meaning), and cannot touch a capability listed in `sensitive_capabilities` | `proposal.md` (Why, What Changes), `tasks.md`, delta spec, `gates.json` | ≥1 fresh passing gate covering every acceptance criterion; all tasks done |
| `standard` | Normal feature or behaviour change | light + `design.md` (Approach, Risks, Verification Strategy); proposal also needs Alternatives Considered | above + fresh independent reviewer pass (reviewer ≠ author) |
| `deep` | High-risk: security/privacy, auth, payments, data migration/loss, public API/contract, cross-cutting architecture, invariant changes, large refactor | standard + proposal Non-Goals + design Rollback | standard + fresh adversarial review pass in addition to independent review, from a **different reviewer name** |

When unsure, choose the higher track. The effective track is derived from `history` (`created` + `retracked`). Tracks can only be raised, never lowered: `spechelix retrack <change> --track standard|deep --reason "..."`. Each `retracked` event must carry a non-empty `at` timestamp and `reason`; new events also record `by` (the change author); missing/invalid fields report `track-history-invalid`. Hand-editing `change.json.track` breaks `track-history-mismatch`; retracking changes the fingerprint, so old proof/reviews become stale and required documents for the new track must be added. Initial classification is still a human judgement; there is no semantic risk classifier. `light` violations report `track-too-low`; capabilities in `.spechelix/config.json` -> `sensitive_capabilities` cannot use light.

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
  {"schema_version": 2, "gates": [
    {
      "id": "tests",
      "command": "python -m pytest -q --junitxml=.spechelix/changes/add-login/evidence/reports/tests.xml",
      "acceptance": ["AC-001.1", "AC-001.2"],
      "report": {"format": "junit-xml", "path": "evidence/reports/tests.xml"},
      "timeout": 300
    }
  ]}
  ```
  Schema **2 is mandatory**: exit code alone is never enough. Every gate must write a structured report under the change's `evidence/` directory (for example `evidence/reports/tests.xml`):
  - `report.format = "junit-xml"`: strict JUnit XML. Root must be `<testsuite>` or `<testsuites>` (the latter directly contains only suites). Every suite must have `tests`, `failures`, `errors` summary attributes (include `skipped` too) that equal the actual counts of its direct `<testcase>` children; only direct testcases are counted, metadata children (`properties`, `system-out`, `system-err`) are allowed, unknown/nested containers are rejected. Zero cases, skips, failures, or errors are never green.
  - `report.format = "spechelix-json"`: write a JSON envelope with `schema_version: 1` and non-negative integer counts `tests_run`, `tests_passed`, `tests_failed`, `tests_errors`, `tests_skipped` (run must equal the sum). Any non-test command check can be represented as one executed check, but **never** wrap a multi-test suite this way just to make skips look green.
  `command` is a shell command run from the repository root by `spechelix prove`; it is trusted repo code. Old reports are deleted before a gate runs, so a gate cannot pass on a stale file. Give each gate a separate report path and keep earlier reports intact. A batch fails if a later gate removes or changes a previously passing report before the final check. Every gate must be run; all acceptance criteria from the delta must be covered by passing gates. Do not point a gate at a command that cannot fail (e.g. `true`).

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
7. **Prove.** Put real commands and their report contracts in `gates.json`, then run `spechelix prove <change> --all` (or `--gate <id>`). `prove` records exit code, duration, output digests, structured check counts, report hash, git state, and a workspace fingerprint. Gate output capture is bounded: evidence stores per-stream digests, byte/line counts, and at most 4,000 decoded characters of head and tail; incomplete capture (reader failure, cleanup deadline, process-tree containment failure) fails the gate even if the command exits 0 and its report is green. A zero exit with skipped/failed/zero checks or an invalid/inconsistent report is a failed gate. `check` re-parses each report and compares counts with the evidence record, so editing evidence flags by hand yields `invalid-evidence`. A subsequent edit to the constitution, proposal, design, delta, gates, baseline, or source code makes that evidence stale; re-run.
8. **Independent review.** For `standard`/`deep`, a reviewer who is not the author must inspect spec compliance and code quality, run or inspect the evidence, and record:
   `spechelix review <change> --reviewer "<name>" --mode independent --verdict pass --notes "what was checked; residual risks"`
   For `deep`, also record an `--mode adversarial` pass after trying to break the change, using a **different reviewer name** (case/space variants of the independent reviewer do not count). Use `changes-requested` when fixing is needed; a reviewer's latest fresh verdict must be `pass`.
   **Findings closure:** when you find a blocking issue, raise a structured finding instead of only prose: `spechelix review <change> --reviewer "<you>" --mode independent --verdict changes-requested --notes "..." --finding F1:blocker:AC-001.1 is not asserted.` Severities are `blocker|major|minor`; a `pass` record may not introduce blocker/major findings. Open blocker/major findings persist across fingerprints and block `verified`/archive even if another reviewer passes. A different reviewer cannot close your finding. After the author fixes the issue and re-runs `prove`, the **original reviewer** records a new review on the changed fingerprint with `--verdict pass --resolve F1`; the same-fingerprint resolve is rejected. Open minor findings are warnings only. Inspect `spechelix trace <change>` or `check --json` -> `findings`.
9. **Check and trace.** `spechelix check <change>` must exit 0; `spechelix trace <change>` shows every requirement → acceptance → tasks → gate → evidence, plus reviews and findings. Each change stores a baseline snapshot of its capabilities at creation. If the canonical spec changed since then, `check`/`archive` refuse with a stale baseline. Run `spechelix rebase <change> --reason "..."`: if this delta MODIFIES or REMOVES a requirement that another change altered in the meantime, rebase refuses and names the overlapping IDs. Read the current canonical text, merge it into your delta, then rerun with one explicit `--accept-overlap <REQ_ID>` per reported ID (there is no "accept all" flag). Rebase changes the fingerprint: refresh `prove` and reviews before archiving. Rebase is never a rubber stamp.
10. **Archive.** `spechelix archive <change>` holds the change lock **and the workspace-level archive lock** (serializes archives of different changes that may touch the same capability), first re-checks everything, then **re-runs every gate on the current tree** (deleting old reports first), re-evaluates, and only if the fresh runs are green merges the delta against one canonical snapshot into `.spechelix/specs/` after a pre-write CAS, moves the change into `.spechelix/archive/<date>-<id>/`, and writes `manifest.json` with before/after hashes, evidence digest, artifact hashes, and the archive re-verification record. If a concurrent archive holds the lock you get an explicit error: wait, then `check` again because your baseline may now be stale and require `rebase`/re-proof. If re-verification fails the archive is refused and canonical specs are unchanged. Then run `spechelix status` and `spechelix doctor`.
11. **Locks.** `prove`, `review`, `task`, `rebase`, `retrack`, and `archive` take a single-writer lock `.spechelix/locks/<change>.lock`; `archive` also takes `.spechelix/locks/archive.lock` for the workspace. If you see a "locked" error, wait for the other operation rather than deleting the lock; after a crash, `doctor` reports the holder and a human may remove the stale file explicitly. Do not run two mutating commands on the same change concurrently, and expect the losing archive to be told to re-check/rebase.

## Evidence and limits you must disclose

- `prove` proves that the recorded command exited 0 with a green structured report (at least one executed check, no skipped/failed/errored checks) on the fingerprinted inputs. It still cannot prove that tests are well-designed or cover every semantic nuance. Independent review and adversarial thinking cover that gap. Never describe a passing gate as stronger than it is.
- Evidence, reports, and review files are local JSON/XML with content hashes, not external notarization. A malicious actor with write access to the whole repo can rewrite them; use branch protection, code review, and CI verification/re-execution for team trust. `doctor` checks archive artifact hashes, fixed manifest fields, metadata consistency, operations/acceptance coverage/evidence digest/archive re-verification against archived evidence, capability provenance chains, and that canonical specs still match the latest archive. Reviewer names, finding ownership and deep two-reviewer separation are attribution and workflow constraints, not authenticated identity; renaming can bypass them.
- If a task is blocked, record why in `tasks.md` as a note and leave the checkbox open. Do not fill in evidence manually; do not use `--force` (it does not exist for gates).
- `light` skips formal design and independent review only, and **only for ADDED requirements** (never MODIFY or REMOVE an existing requirement, even if ACs look identical). It never skips tests, traceability, or archive safety; sensitive capabilities force a higher track.

## Status meanings

`draft` → essential spec artifacts incomplete or invalid; `specified` → design/tasks incomplete; `planned` → tasks ready, none done; `in_progress` → some tasks done; `implemented` → all tasks done, verification incomplete; `verified` → every check passes and archive is allowed.
