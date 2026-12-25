"""Risk-adaptive track policy: the minimum artifacts and reviews per track."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TrackPolicy:
    proposal_sections: tuple[str, ...]
    design_required: bool
    design_sections: tuple[str, ...]
    review_modes: tuple[str, ...]


TRACK_POLICY: dict[str, TrackPolicy] = {
    "light": TrackPolicy(
        proposal_sections=("why", "what changes"),
        design_required=False,
        design_sections=(),
        review_modes=(),
    ),
    "standard": TrackPolicy(
        proposal_sections=("why", "what changes", "alternatives considered"),
        design_required=True,
        design_sections=("approach", "risks", "verification strategy"),
        review_modes=("independent",),
    ),
    "deep": TrackPolicy(
        proposal_sections=("why", "what changes", "alternatives considered", "non-goals"),
        design_required=True,
        design_sections=("approach", "risks", "verification strategy", "rollback"),
        review_modes=("independent", "adversarial"),
    ),
}

SECTION_TITLES = {
    "why": "Why",
    "what changes": "What Changes",
    "alternatives considered": "Alternatives Considered",
    "non-goals": "Non-Goals",
    "approach": "Approach",
    "risks": "Risks",
    "verification strategy": "Verification Strategy",
    "rollback": "Rollback",
}
