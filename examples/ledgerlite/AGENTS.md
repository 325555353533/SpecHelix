<!-- spechelix:begin (managed by SpecHelix; edits inside this block may be overwritten) -->
## SpecHelix — evidence-gated SDD

This repository uses **SpecHelix** as its single SDD control plane. Before changing code:

1. Read `.spechelix/constitution.md`, the relevant canonical specs under `.spechelix/specs/`, and any active change under `.spechelix/changes/`.
2. For any non-trivial work, create or resume a change with `spechelix new` / `spechelix status`. Canonical specs change only through `spechelix archive` after verification — never edit them by hand to make a change pass.
3. Follow `.spechelix/skills/spechelix/SKILL.md`: clarify intent and alternatives, write numbered requirements and Given/When/Then acceptance criteria, plan tasks that reference requirement IDs, implement test-first, configure gates schema 2 with strict structured reports (JUnit XML with consistent `tests`/`failures`/`errors` summaries and direct `<testcase>` children, or `spechelix-json`; skipped/zero checks never pass), run `spechelix prove`, obtain independent review for `standard`/`deep` (deep needs independent and adversarial passes from different reviewer names), then `spechelix check` and `spechelix archive`.
4. Never claim verified or done from prose alone. Only fresh evidence created by `spechelix prove` with a green structured report (and recorded independent review where required) counts. `archive` re-runs every gate on the current tree and refuses if any fails. Run `spechelix next <change>` when unsure.
5. A small change may use the `light` track only if it adds requirements or changes wording while every existing acceptance criterion stays identical; it may not remove requirements or change existing ACs, and capabilities in `sensitive_capabilities` cannot use light. Security, data, public API, migrations, and invariant changes require `standard` or `deep`. Never lower a track; use `spechelix retrack --track ... --reason "..."` to raise it.
6. When a reviewer raises a blocker/major finding (`spechelix review ... --finding F1:blocker:summary`), only the original reviewer can resolve it in a later review on changed inputs after fresh proof (`--resolve F1`). Other reviewers' fresh passes do not erase open findings. Findings are shown by `spechelix trace` and `check`.
<!-- spechelix:end -->
