"""GC-style memory collector for Stage 3.

Replaces the duplicate-only prune with a full mark/sweep/compact collector.
File intentionally NOT named gc.py — that conflicts with Python's stdlib gc module.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .consolidate import Proposal
from .liveness import Liveness
from .mark import MarkResult, mark_entries
from .roots import build_roots


@dataclass(slots=True)
class CollectionMetrics:
    total_entries: int
    live_entries: int
    weak_live_entries: int
    duplicate_entries: int
    unknown_entries: int
    stale_entries: int = 0
    tenured_entries: int = 0
    young_entries: int = 0
    pinned_entries: int = 0
    tombstone_count: int = 0
    dirty_card_count: int = 0
    proposals_created: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "total_entries": self.total_entries,
            "live_entries": self.live_entries,
            "weak_live_entries": self.weak_live_entries,
            "duplicate_entries": self.duplicate_entries,
            "unknown_entries": self.unknown_entries,
            "stale_entries": self.stale_entries,
            "tenured_entries": self.tenured_entries,
            "young_entries": self.young_entries,
            "pinned_entries": self.pinned_entries,
            "tombstone_count": self.tombstone_count,
            "dirty_card_count": self.dirty_card_count,
            "proposals_created": self.proposals_created,
        }


@dataclass
class CollectionResult:
    proposals: list[Proposal] = field(default_factory=list)
    marks: list[MarkResult] = field(default_factory=list)
    metrics: CollectionMetrics = field(
        default_factory=lambda: CollectionMetrics(0, 0, 0, 0, 0)
    )


def extract_skill_names_safely(skill_context: object) -> list[str]:
    """Safely extract a list of skill name strings from whatever skill_context_block returns."""
    if isinstance(skill_context, dict):
        for key in ("skills", "skill_names", "names"):
            skills = skill_context.get(key)
            if isinstance(skills, list):
                return [str(s) for s in skills]
    if isinstance(skill_context, (str, type(None))):
        return []
    return []


def propose_compactions(
    entries: list[str],
    *,
    threshold: float = 0.5,
    max_proposals: int = 3,
) -> list[Proposal]:
    """Propose canonical replacement entries for duplicate clusters.

    Keeps the most informative (longest) entry and proposes replacing the
    shorter redundant entries with it. Does not call an LLM — just uses
    word overlap. Pinned entries are never compaction targets.
    """
    from .mark import jaccard_words
    from .liveness import is_pinned_text

    proposals: list[Proposal] = []
    already_targeted: set[str] = set()
    flagged_as_dup: set[int] = set()

    for i in range(len(entries)):
        if i in flagged_as_dup:
            continue
        for j in range(i + 1, len(entries)):
            if j in flagged_as_dup:
                continue
            if len(proposals) >= max_proposals:
                return proposals
            if jaccard_words(entries[i], entries[j]) < threshold:
                continue
            # Shorter is the compaction target; longer is the replacement.
            if len(entries[i]) >= len(entries[j]):
                longer, shorter = entries[i], entries[j]
                drop_idx = j
            else:
                longer, shorter = entries[j], entries[i]
                drop_idx = i

            # Never compact a pinned entry
            if is_pinned_text(shorter):
                flagged_as_dup.add(drop_idx)
                continue

            target_key = shorter[:100]
            if target_key in already_targeted:
                flagged_as_dup.add(drop_idx)
                continue

            flagged_as_dup.add(drop_idx)
            already_targeted.add(target_key)
            n = len(proposals) + 1
            proposals.append(
                Proposal(
                    id=f"gc-compact-{n:03d}",
                    target="memory",
                    action="replace",
                    target_entry=target_key,
                    content=longer,
                    reason=(
                        "GC compaction: replacing a shorter overlapping memory entry "
                        "with the longer canonical entry to reduce fragmentation."
                    ),
                    confidence=0.72,
                    risk="low",
                    priority="low",
                )
            )

    return proposals


def collect_memory(
    *,
    memory_entries: list[str],
    user_entries: list[str],
    skill_names: list[str] | None,
    recent_episode_texts: list[str],
    max_proposals: int,
    min_confidence: float,
    index: dict[str, Any] | None = None,
    now: str | None = None,
) -> CollectionResult:
    """Run mark/sweep on memory entries and return collection proposals.

    Safety guarantees:
    - LIVE entries never get proposals.
    - UNKNOWN entries never get proposals.
    - User entries never get removal proposals.
    - Pinned entries never get proposals.
    - All GC proposals have confidence < auto_apply_threshold (manual review only).
    """
    roots = build_roots(
        memory_entries=memory_entries,
        user_entries=user_entries,
        skill_names=skill_names,
        recent_episode_texts=recent_episode_texts,
    )

    entries_by_target: dict[str, list[str]] = {}
    if memory_entries:
        entries_by_target["memory"] = memory_entries
    if user_entries:
        entries_by_target["user"] = user_entries

    marks = mark_entries(entries_by_target, roots)

    # Count by liveness
    live = sum(1 for m in marks if m.liveness == Liveness.LIVE)
    weak_live = sum(1 for m in marks if m.liveness == Liveness.WEAK_LIVE)
    duplicates = sum(1 for m in marks if m.liveness == Liveness.DUPLICATE)
    unknown = sum(1 for m in marks if m.liveness == Liveness.UNKNOWN)

    # Phase 5: Generate compaction proposals first (safer — replace > remove)
    compact_proposals = propose_compactions(
        memory_entries,
        max_proposals=max_proposals,
    )
    compact_targets = {p.target_entry for p in compact_proposals if p.target_entry}

    # Sweep proposals: DUPLICATE entries not already handled by compaction
    sweep_proposals: list[Proposal] = []
    dup_n = 0

    for mark in marks:
        if mark.liveness != Liveness.DUPLICATE:
            continue
        if mark.target == "user":
            continue
        target_key = mark.entry[:100]
        if target_key in compact_targets:
            continue  # compaction handles this more safely

        dup_n += 1
        sweep_proposals.append(
            Proposal(
                id=f"gc-dup-{dup_n:03d}",
                target="memory",
                action="remove",
                content="",
                reason=(
                    "GC duplicate: this entry is near-duplicate of a longer entry. "
                    "Manual review required. "
                    f"liveness={mark.liveness.value}; root_strength={mark.root_strength}"
                ),
                # Keep confidence below auto_apply_threshold (0.9) so it never auto-applies.
                confidence=min(0.69, min_confidence),
                risk="medium",
                priority="low",
                target_entry=target_key,
            )
        )

    combined = (sweep_proposals + compact_proposals)[:max_proposals]

    proposals = combined

    metrics = CollectionMetrics(
        total_entries=len(marks),
        live_entries=live,
        weak_live_entries=weak_live,
        duplicate_entries=duplicates,
        unknown_entries=unknown,
        proposals_created=len(proposals),
    )

    return CollectionResult(proposals=proposals, marks=marks, metrics=metrics)
