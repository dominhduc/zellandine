"""Liveness marking for GC memory collector.

Classifies memory entries as live, weak-live, duplicate, or unknown.
No LLM calls — deterministic word-overlap heuristics.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .liveness import Liveness, is_pinned_text, stable_entry_hash
from .roots import RootSet


@dataclass(slots=True)
class MarkResult:
    entry_hash: str
    target: str
    entry: str
    liveness: Liveness
    root_strength: str  # hard | soft | weak | none
    matched_roots: list[str] = field(default_factory=list)
    reason: str = ""


def word_set(text: str) -> set[str]:
    return set(re.findall(r"[a-zA-Z0-9]{4,}", text.lower()))


def jaccard_words(a: str, b: str) -> float:
    aw = word_set(a)
    bw = word_set(b)
    if not aw or not bw:
        return 0.0
    return len(aw & bw) / len(aw | bw)


def mark_entries(
    entries_by_target: dict[str, list[str]],
    roots: RootSet,
    *,
    duplicate_threshold: float = 0.5,
) -> list[MarkResult]:
    """Classify each memory entry by liveness.

    Rules (applied in order):
    1. Pinned → LIVE, hard
    2. user target → LIVE, hard
    3. Substantial overlap with hard root → LIVE, hard
    4. Overlap with soft root → WEAK_LIVE, soft
    5. Near-duplicate of a longer entry in same target → DUPLICATE
    6. Otherwise → UNKNOWN (never UNREACHABLE in first pass)
    """
    results: list[MarkResult] = []
    hard_root_texts = [r.text for r in roots.roots if r.strength == "hard"]
    soft_root_texts = [r.text for r in roots.roots if r.strength == "soft"]

    # Build a flat list of all entries with their target for duplicate detection
    all_entries: list[tuple[str, str]] = []  # (target, entry)
    for target, entry_list in entries_by_target.items():
        for entry in entry_list:
            all_entries.append((target, entry))

    # Detect duplicates across all entries within each target
    flagged_as_dup: set[tuple[str, str]] = set()
    for i in range(len(all_entries)):
        ti, ei = all_entries[i]
        if (ti, ei) in flagged_as_dup:
            continue
        for j in range(i + 1, len(all_entries)):
            tj, ej = all_entries[j]
            if ti != tj:
                continue  # only compare within same target
            if (ti, ej) in flagged_as_dup:
                continue
            if jaccard_words(ei, ej) >= duplicate_threshold:
                # Keep the longer (more informative) one; drop the shorter
                keep, drop = (ei, ej) if len(ei) >= len(ej) else (ej, ei)
                flagged_as_dup.add((ti, drop))

    for target, entry_list in entries_by_target.items():
        for entry in entry_list:
            h = stable_entry_hash(target, entry)

            # Rule 1: Pinned
            if is_pinned_text(entry):
                results.append(MarkResult(
                    entry_hash=h,
                    target=target,
                    entry=entry,
                    liveness=Liveness.LIVE,
                    root_strength="hard",
                    matched_roots=[],
                    reason="pinned entry",
                ))
                continue

            # Rule 2: User target
            if target == "user":
                results.append(MarkResult(
                    entry_hash=h,
                    target=target,
                    entry=entry,
                    liveness=Liveness.LIVE,
                    root_strength="hard",
                    matched_roots=[],
                    reason="user profile entry",
                ))
                continue

            # Rule 3: Overlap with hard root
            hard_matches = [
                r for r in hard_root_texts if jaccard_words(entry, r) >= 0.3
            ]
            if hard_matches:
                results.append(MarkResult(
                    entry_hash=h,
                    target=target,
                    entry=entry,
                    liveness=Liveness.LIVE,
                    root_strength="hard",
                    matched_roots=hard_matches[:3],
                    reason="overlaps hard root",
                ))
                continue

            # Rule 4: Overlap with soft root
            soft_matches = [
                r for r in soft_root_texts if jaccard_words(entry, r) >= 0.2
            ]
            if soft_matches:
                results.append(MarkResult(
                    entry_hash=h,
                    target=target,
                    entry=entry,
                    liveness=Liveness.WEAK_LIVE,
                    root_strength="soft",
                    matched_roots=soft_matches[:3],
                    reason="overlaps soft root",
                ))
                continue

            # Rule 5: Duplicate
            if (target, entry) in flagged_as_dup:
                results.append(MarkResult(
                    entry_hash=h,
                    target=target,
                    entry=entry,
                    liveness=Liveness.DUPLICATE,
                    root_strength="none",
                    matched_roots=[],
                    reason="near-duplicate of a longer entry",
                ))
                continue

            # Rule 6: Unknown (never UNREACHABLE in first pass)
            results.append(MarkResult(
                entry_hash=h,
                target=target,
                entry=entry,
                liveness=Liveness.UNKNOWN,
                root_strength="none",
                matched_roots=[],
                reason="no roots matched",
            ))

    return results
