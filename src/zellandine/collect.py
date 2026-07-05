"""Stage 1 — Collect (Sleep Onset / Hippocampal Replay)

Gather raw material from recent Hermes sessions and cron outputs.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(slots=True, eq=True)
class Episode:
    """A salient event extracted from a session or cron run."""

    source: str
    timestamp: str
    type: str  # correction | decision | error | preference | task | info
    content: str
    severity: str = "normal"  # low | normal | high
    existing_memory_match: str | None = None
    session_id: str | None = None
    project: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "timestamp": self.timestamp,
            "type": self.type,
            "content": self.content,
            "severity": self.severity,
            "existing_memory_match": self.existing_memory_match,
            "session_id": self.session_id,
            "project": self.project,
        }


@dataclass
class CollectionResult:
    """Output of Stage 1 — episodes ready for consolidation."""

    episodes: list[Episode] = field(default_factory=list)
    session_count: int = 0
    cron_errors: list[str] = field(default_factory=list)
    collected_at: str = ""

    def __post_init__(self) -> None:
        if not self.collected_at:
            self.collected_at = datetime.now(timezone.utc).isoformat()

    def to_prompt_block(self) -> str:
        """Render for inclusion in a consolidation LLM prompt."""
        if not self.episodes:
            return "No episodes collected.\n"

        lines = [
            f"### Collected episodes ({len(self.episodes)} from {self.session_count} sessions)",
            "",
        ]

        # Grouped summary so the LLM can see which project contexts are hot.
        by_project: dict[str, list[Episode]] = {}
        ungrouped: list[Episode] = []
        for ep in self.episodes:
            if ep.project:
                by_project.setdefault(ep.project, []).append(ep)
            else:
                ungrouped.append(ep)

        if by_project:
            lines.append("**By project context:**")
            for project, eps in sorted(by_project.items(), key=lambda x: -len(x[1])):
                corrections = sum(1 for e in eps if e.type == "correction")
                lines.append(
                    f"- **{project}**: {len(eps)} episodes"
                    + (f" ({corrections} corrections)" if corrections else "")
                )
            lines.append(f"- **(unclassified)**: {len(ungrouped)} episodes")
            lines.append("")

        for i, ep in enumerate(self.episodes, 1):
            tag = f"[{ep.project}] " if ep.project else ""
            lines.append(
                f"{i}. **[{ep.type}]** {tag}{ep.content} "
                f"_(source: {ep.source}, severity: {ep.severity})_"
            )
            if ep.existing_memory_match:
                lines.append(f"   → Related memory: {ep.existing_memory_match}")

        if self.cron_errors:
            lines.append("")
            lines.append(f"### Cron errors ({len(self.cron_errors)})")
            for err in self.cron_errors:
                lines.append(f"- {err}")

        return "\n".join(lines) + "\n"


# Heuristic cues for classifying a user turn into an episode type.
# Ordered by priority — first match wins.
_CLASSIFIERS: list[tuple[str, tuple[str, ...]]] = [
    ("correction", (
        "no.", "no,", "not ", "don't", "do not", "never", "stop ", "wrong",
        "actually", "instead", "i said", "i told you", "again", "incorrect",
        "không phải", "đừng", "sai", "lại", "đã bảo",
    )),
    ("preference", (
        "i prefer", "i like", "i want", "always ", "from now", "please use",
        "i'd rather", "make sure", "remember", "tôi muốn", "tôi thích", "nhớ",
    )),
    ("decision", (
        "let's ", "we'll ", "go with", "decided", "use ", "build ", "create ",
        "i'll ", "we call this", "name it", "move ", "draft",
    )),
    ("task", (
        "can you", "could you", "please ", "run ", "find ", "fix ", "add ",
        "implement", "write ", "check ", "look ", "set up", "help me",
    )),
]


def _classify(text: str) -> tuple[str, str]:
    """Return (episode_type, severity) for a user turn."""
    low = text.lower()
    for etype, cues in _CLASSIFIERS:
        if any(cue in low for cue in cues):
            severity = "high" if etype == "correction" else "normal"
            return etype, severity
    return "info", "low"


# Generic starter keywords — case-insensitive substring match. Projects are
# deployment-specific, so define your own in ~/.hermes/zellandine/projects.json:
#   {"my-project": ["keyword", "other keyword"], ...}
# Keys are project names, values are lists of substrings to match.
_DEFAULT_PROJECT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "email": ("email", "gmail", "inbox", "triage"),
    "deploy": ("deploy", "release", "rollout"),
    "docs": ("readme", "changelog", "documentation"),
}


def _load_project_keywords() -> dict[str, tuple[str, ...]]:
    """Load user-defined project keywords, falling back to generic defaults.

    Never raises — a missing or malformed projects.json degrades to defaults.
    """
    try:
        from . import hermes_api

        path = Path(hermes_api.hermes_home()) / "zellandine" / "projects.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data:
                return {
                    str(name): tuple(str(kw).lower() for kw in kws)
                    for name, kws in data.items()
                    if isinstance(kws, (list, tuple)) and kws
                }
    except Exception:
        pass
    return _DEFAULT_PROJECT_KEYWORDS


def _detect_project(
    text: str,
    keywords: dict[str, tuple[str, ...]] | None = None,
) -> str | None:
    """Infer project context from episode text via keyword matching.

    Returns the project key or None.
    """
    if keywords is None:
        keywords = _load_project_keywords()
    lowered = text.lower()
    for project, kws in keywords.items():
        if any(kw in lowered for kw in kws):
            return project
    return None


def _match_existing_memory(text: str, memory_entries: list[str]) -> str | None:
    """Crude overlap match: does an existing memory entry share salient words?"""
    words = {w for w in re.findall(r"\w{4,}", text.lower(), flags=re.UNICODE)}
    if not words:
        return None
    best, best_overlap = None, 0
    for entry in memory_entries:
        ewords = {w for w in re.findall(r"\w{4,}", entry.lower(), flags=re.UNICODE)}
        overlap = len(words & ewords)
        if overlap > best_overlap:
            best, best_overlap = entry, overlap
    return best[:160] if best and best_overlap >= 3 else None


def collect(
    session_limit: int = 14,
    *,
    hermes_home: Path | None = None,
) -> CollectionResult:
    """Collect episodes from recent Hermes sessions and cron outputs.

    Stage 1 (Sleep Onset): read recent sessions + cron output, extract salient
    user turns, classify them, and note matches against existing memory.
    """
    from . import hermes_api

    memory = hermes_api.read_memory()
    mem_entries = memory.get("memory", []) + memory.get("user", [])

    digests = hermes_api.read_session_digests(limit=session_limit)
    project_keywords = _load_project_keywords()
    episodes: list[Episode] = []
    for d in digests:
        sid = d.get("session_id")
        ts = _coerce_ts(d.get("started_at"))
        for turn in d.get("user_turns", []):
            turn = _clean_turn(turn)
            if len(turn) < 12:
                continue
            etype, severity = _classify(turn)
            episodes.append(
                Episode(
                    source=f"session:{sid}",
                    timestamp=ts,
                    type=etype,
                    content=turn,
                    severity=severity,
                    existing_memory_match=_match_existing_memory(turn, mem_entries),
                    session_id=sid,
                    project=_detect_project(turn, project_keywords),
                )
            )

    cron_errors: list[str] = []
    for c in hermes_api.read_cron_outputs():
        if c.get("has_error"):
            cron_errors.append(
                f"{c.get('name')} ({c.get('job_id')}): error in {c.get('path')}"
            )
            episodes.append(
                Episode(
                    source=f"cron:{c.get('job_id')}",
                    timestamp=datetime.fromtimestamp(
                        c.get("mtime", 0), timezone.utc
                    ).isoformat(),
                    type="error",
                    content=(
                        f"Cron job '{c.get('name')}' reported an error. "
                        f"Excerpt: {c.get('excerpt', '')[:200]}"
                    ),
                    severity="high",
                    session_id=None,
                )
            )

    return CollectionResult(
        episodes=episodes,
        session_count=len(digests),
        cron_errors=cron_errors,
    )


def _clean_turn(text: str) -> str:
    # Strip the system-injected reply-quote prefix Hermes adds.
    text = re.sub(r"^\[Replying to:.*?\]\s*", "", text, flags=re.DOTALL)
    return text.strip()


def _coerce_ts(started: Any) -> str:
    if started is None:
        return datetime.now(timezone.utc).isoformat()
    try:
        return datetime.fromtimestamp(float(started), timezone.utc).isoformat()
    except (TypeError, ValueError):
        return str(started)
