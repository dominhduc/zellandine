"""Root discovery for the GC memory collector.

Roots are evidence sources that protect memory entries from deletion.
No LLM calls — pure deterministic heuristics.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .liveness import is_pinned_text


@dataclass(slots=True)
class Root:
    kind: str
    text: str
    strength: str  # hard | soft | weak
    source: str


@dataclass(slots=True)
class RootSet:
    roots: list[Root] = field(default_factory=list)

    def texts(self) -> list[str]:
        return [r.text for r in self.roots]


def build_roots(
    *,
    memory_entries: list[str],
    user_entries: list[str],
    skill_names: list[str] | None = None,
    recent_episode_texts: list[str] | None = None,
) -> RootSet:
    """Discover roots from current Hermes state and recent episodes.

    Hard roots: user profile entries, pinned memory entries.
    Soft roots: skill names, recent episode texts.
    """
    roots: list[Root] = []

    for entry in user_entries:
        roots.append(Root(kind="user_profile", text=entry, strength="hard", source="user"))

    for entry in memory_entries:
        if is_pinned_text(entry):
            roots.append(Root(kind="pinned_memory", text=entry, strength="hard", source="memory"))

    for name in skill_names or []:
        roots.append(Root(kind="skill_name", text=name, strength="soft", source="skills"))

    for text in recent_episode_texts or []:
        roots.append(Root(kind="recent_episode", text=text, strength="soft", source="sessions"))

    return RootSet(roots=roots)
