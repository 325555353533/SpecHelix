"""Risk-adaptive track policy: the minimum artifacts and reviews per track."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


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

TRACK_RANK: dict[str, int] = {"light": 0, "standard": 1, "deep": 2}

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


def validate_track_history(history: object) -> tuple[str | None, list[str]]:
    """Derive the effective track from manifest history.

    A change starts on the track recorded in its ``created`` event and may only
    move upward through ``retracked`` events. Rebase and other events do not
    affect the track. Returns ``(effective_track, issues)``.
    """

    issues: list[str] = []
    effective: str | None = None
    if not isinstance(history, (list, tuple)):
        return None, ["history must be a list"]
    for index, event in enumerate(history):
        if not isinstance(event, dict):
            issues.append(f"history[{index}] is not an object")
            continue
        kind = event.get("event")
        if kind == "created":
            track = event.get("track")
            if index != 0:
                issues.append("the created event must be the first history entry")
            if not isinstance(track, str) or track not in TRACK_RANK:
                issues.append("the created event has no valid track")
            elif effective is not None:
                issues.append("history contains more than one created event")
            else:
                effective = track
        elif kind == "retracked":
            old_track = event.get("from")
            new_track = event.get("to")
            at_value = event.get("at")
            if not isinstance(at_value, str) or not at_value.strip():
                issues.append("retracked event requires a non-empty 'at' timestamp")
            else:
                try:
                    datetime.fromisoformat(at_value.strip().replace("Z", "+00:00"))
                except ValueError:
                    issues.append("retracked event 'at' must be a valid ISO-8601 timestamp")
            if not isinstance(event.get("reason"), str) or not event["reason"].strip():
                issues.append("retracked event requires a non-empty 'reason'")
            if "by" in event and (not isinstance(event.get("by"), str) or not event["by"].strip()):
                issues.append("retracked event 'by' must be a non-empty string when present")
            if effective is None:
                issues.append("retracked event appears before the created event")
            elif old_track != effective:
                issues.append(
                    f"retracked event 'from' is {old_track!r} but the effective track is {effective!r}"
                )
            elif not isinstance(new_track, str) or new_track not in TRACK_RANK:
                issues.append("retracked event has an invalid target track")
            elif TRACK_RANK[new_track] <= TRACK_RANK[effective]:
                issues.append(
                    f"track history is not strictly increasing ({effective} -> {new_track})"
                )
            else:
                effective = new_track
    if effective is None:
        issues.append("history has no creation track")
    return effective, issues
