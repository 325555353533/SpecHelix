<!-- spechelix:begin (managed by SpecHelix; edits inside this block may be overwritten) -->
## SpecHelix — evidence-gated SDD

This repository uses **SpecHelix** as its single SDD control plane. Before changing code:

1. Read `.spechelix/constitution.md`, the relevant canonical specs under `.spechelix/specs/`, and any active change under `.spechelix/changes/`.
2. For any non-trivial work, create or resume a change with `spechelix new` / `spechelix status`. Canonical specs change only through `spechelix archive` after verification — never edit them by hand to make a change pass.
3. Follow `.spechelix/skills/spechelix/SKILL.md`: clarify intent and alternatives, write numbered requirements and Given/When/Then acceptance criteria, plan tasks that reference requirement IDs, implement test-first, configure gates schema 2 with structured reports (JUnit XML or `spechelix-json`; skipped/zero checks never pass), run `spechelix prove`, obtain independent review for `standard`/`deep`, then `spechelix check` and `spechelix archive`.
4. Never claim verified or done from prose alone. Only fresh evidence created by `spechelix prove` with a green structured report (and recorded independent review where required) counts. `archive` re-runs every gate on the current tree and refuses if any fails. Run `spechelix next <change>` when unsure.
5. A small change may use the `light` track; security, data, public API, migrations, and invariant changes require `standard` or `deep`. Never lower a change's track to bypass review.
<!-- spechelix:end -->
