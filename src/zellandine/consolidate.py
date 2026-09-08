"""Stage 2 — Consolidate (NREM / Declarative Memory)

Convert collected episodes into structured proposals for memory,
skill, and user profile changes.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from .collect import CollectionResult

logger = logging.getLogger("zellandine")


ProposalAction = Literal["add", "replace", "remove", "patch", "create", "edit"]
ProposalTarget = Literal["memory", "user", "skill"]
ProposalRisk = Literal["low", "medium", "high"]
ProposalPriority = Literal["low", "normal", "high"]
AtomStatus = Literal["proposed", "pending_validation", "validated"]


@dataclass(slots=True, eq=True)
class Proposal:
    """A single staged change to Hermes state."""

    id: str
    target: ProposalTarget
    action: ProposalAction
    content: str
    reason: str
    confidence: float  # 0.0 – 1.0
    risk: ProposalRisk = "low"
    priority: ProposalPriority = "normal"
    provenance: str = ""
    approved: bool = False
    # For skill proposals
    skill_name: str | None = None
    old_string: str | None = None
    new_string: str | None = None
    # For memory replace/remove
    target_entry: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.id,
            "target": self.target,
            "action": self.action,
            "content": self.content,
            "reason": self.reason,
            "confidence": self.confidence,
            "risk": self.risk,
            "priority": self.priority,
            "provenance": self.provenance,
            "approved": self.approved,
        }
        if self.skill_name:
            d["skill_name"] = self.skill_name
        if self.old_string is not None:
            d["old_string"] = self.old_string
        if self.new_string is not None:
            d["new_string"] = self.new_string
        if self.target_entry:
            d["target_entry"] = self.target_entry
        return d

    @property
    def is_auto_applicable(self) -> bool:
        """Whether this proposal qualifies for auto-apply mode."""
        return self.confidence >= 0.9 and self.risk == "low"


@dataclass(slots=True, eq=True)
class KnowledgeAtom:
    """A factual unit extracted from sessions for the shared knowledge base."""

    id: str  # e.g., "rag-grounding-2026-07-08"
    content: str  # The factual statement
    evidence: str  # What was observed (session refs + quotes)
    pattern: str  # Why this atom exists (struggle? success? discovery?)
    connections: list[str] = field(default_factory=list)
    confidence: float = 0.7
    observed_count: int = 1
    source_sessions: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    status: AtomStatus = "proposed"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "content": self.content,
            "evidence": self.evidence,
            "pattern": self.pattern,
            "connections": self.connections,
            "confidence": self.confidence,
            "observed_count": self.observed_count,
            "source_sessions": self.source_sessions,
            "tags": self.tags,
            "status": self.status,
        }

    @property
    def filename(self) -> str:
        """Generate filename: {id}.md"""
        return f"{self.id}.md"


@dataclass
class ConsolidationResult:
    """Output of Stage 2 — proposals ready for review, plus atoms for shared knowledge base."""

    proposals: list[Proposal] = field(default_factory=list)
    atoms: list[KnowledgeAtom] = field(default_factory=list)
    consolidated_at: str = ""
    model_used: str = ""
    tokens_consumed: int = 0

    def __post_init__(self) -> None:
        from datetime import datetime, timezone
        if not self.consolidated_at:
            self.consolidated_at = datetime.now(timezone.utc).isoformat()


_VALID_TARGETS = {"memory", "user", "skill"}
_VALID_ACTIONS = {"add", "replace", "remove", "patch", "create", "edit"}
_VALID_RISK = {"low", "medium", "high"}
_VALID_PRIORITY = {"low", "normal", "high"}


def consolidate(
    collected: CollectionResult,
    *,
    provider: Any = None,
    current_memory: str = "",
    current_user_profile: str = "",
    skill_list: str = "",
    existing_entries: list[str] | None = None,
    max_proposals: int = 5,
    min_confidence: float = 0.7,
    allow_soul_changes: bool = False,
    model: str | None = None,
    acceptance_hint: str = "",
) -> ConsolidationResult:
    """Consolidate collected episodes into structured proposals (Stage 2).

    Single provider pass: episodes + current state → JSON object with
    {"proposals": [...], "atoms": [...]}. Parsed, validated, guard-railed,
    and clamped to max_proposals.
    """
    if provider is None:
        from .providers import OfflineMarkerProvider

        provider = OfflineMarkerProvider()

    if not collected.episodes:
        return ConsolidationResult(model_used=getattr(provider, "name", ""))

    context = {
        "memory": current_memory,
        "user": current_user_profile,
        "skills": skill_list,
        "acceptance_hint": acceptance_hint,
    }
    provider_name = getattr(provider, "name", "")
    try:
        raw = provider.consolidate(collected.to_prompt_block(), context)
    except Exception as exc:
        logger.warning("consolidation provider failed: %s", exc)
        return ConsolidationResult(model_used=f"{provider_name} (error: {exc})")
    parsed = _parse_json_object(raw)

    # Parse proposals (backward compat: if LLM returns old array-only format,
    # treat it as proposals-only with empty atoms)
    proposals_raw = parsed
    atoms_raw: list[dict[str, Any]] = []
    if isinstance(parsed, dict) and "proposals" in parsed:
        proposals_raw = parsed["proposals"]
        atoms_raw = parsed.get("atoms", [])
    elif isinstance(parsed, dict):
        # Single proposal object
        proposals_raw = [parsed]
    # else: raw is already a list (backward compat from old prompt)

    existing_entries = existing_entries or []
    proposals: list[Proposal] = []
    if isinstance(proposals_raw, list):
        for i, item in enumerate(proposals_raw, 1):
            if isinstance(item, dict):
                p = _to_proposal(item, fallback_id=f"dream-{i:03d}")
                if p is None:
                    continue
                if not _passes_guards(p, min_confidence, allow_soul_changes):
                    continue
                if p.action == "add" and _is_duplicate(p.content, existing_entries):
                    continue
                proposals.append(p)

    # Highest-confidence first, then clamp.
    proposals.sort(key=lambda p: p.confidence, reverse=True)
    proposals = proposals[:max_proposals]

    # Parse atoms
    atoms: list[KnowledgeAtom] = []
    if isinstance(atoms_raw, list):
        for i, item in enumerate(atoms_raw, 1):
            if isinstance(item, dict):
                a = _to_atom(item, fallback_id=f"atom-{i:03d}")
                if a is not None and a.confidence >= 0.5:
                    atoms.append(a)

    return ConsolidationResult(
        proposals=proposals,
        atoms=atoms,
        model_used=getattr(provider, "name", ""),
    )


def _significant_words(text: str) -> set[str]:
    """Extract significant words for dedup matching.

    Uses \\w (Unicode-aware) so Vietnamese, CJK, Cyrillic, etc. are included.
    Minimum length 4 to skip common stop words.
    """
    return {w for w in re.findall(r"\w{4,}", text.lower(), flags=re.UNICODE)}


def _is_duplicate(content: str, existing_entries: list[str], threshold: float = 0.7) -> bool:
    """True if `content` mostly restates an existing entry.

    Uses containment: the fraction of the proposal's significant words that
    already appear in a single existing entry. High containment ⇒ the proposal
    adds little new information.
    """
    words = _significant_words(content)
    if not words:
        return False
    for entry in existing_entries:
        ewords = _significant_words(entry)
        if not ewords:
            continue
        containment = len(words & ewords) / len(words)
        if containment >= threshold:
            return True
    return False


def _passes_guards(p: Proposal, min_confidence: float, allow_soul_changes: bool) -> bool:
    if p.confidence < min_confidence:
        return False
    # Never touch persona/SOUL unless explicitly allowed.
    if not allow_soul_changes and "soul" in (p.content + (p.skill_name or "")).lower():
        if "soul.md" in p.content.lower() or (p.skill_name or "").lower() == "soul":
            return False
    # Never delete skills; only patch/create/edit.
    if p.target == "skill" and p.action in ("remove",):
        return False
    # Memory removals require high confidence and provenance.
    if p.action == "remove":
        if p.confidence < 0.85:
            return False
        if not p.provenance:
            return False
    # Archival replacements ([ARCHIVED] prefix) require confidence >= 0.75.
    if p.action == "replace" and p.content.startswith("[ARCHIVED]"):
        if p.confidence < 0.75:
            return False
    return True


def _to_atom(item: dict[str, Any], *, fallback_id: str) -> KnowledgeAtom | None:
    """Parse a single atom dict from LLM output into a KnowledgeAtom."""
    if not isinstance(item, dict):
        return None
    atom_id = str(item.get("id") or fallback_id).strip()
    content = str(item.get("content", "")).strip()
    if not content:
        return None
    evidence = str(item.get("evidence", "")).strip()
    pattern = str(item.get("pattern", "")).strip()
    try:
        confidence = max(0.0, min(1.0, float(item.get("confidence", 0.7))))
    except (TypeError, ValueError):
        confidence = 0.0
    try:
        observed_count = max(1, int(item.get("observed_count", 1)))
    except (TypeError, ValueError):
        observed_count = 1
    connections = [str(c) for c in item.get("connections", []) if c]
    source_sessions = [str(s) for s in item.get("source_sessions", []) if s]
    tags = [str(t) for t in item.get("tags", []) if t]
    status = str(item.get("status", "proposed")).lower().strip()
    if status not in ("proposed", "pending_validation", "validated"):
        status = "proposed"
    return KnowledgeAtom(
        id=atom_id,
        content=content,
        evidence=evidence,
        pattern=pattern,
        connections=connections,
        confidence=confidence,
        observed_count=observed_count,
        source_sessions=source_sessions,
        tags=tags,
        status=status,  # type: ignore[arg-type]
    )


def _to_proposal(item: dict[str, Any], *, fallback_id: str) -> Proposal | None:
    if not isinstance(item, dict):
        return None
    target = str(item.get("target", "")).lower().strip()
    action = str(item.get("action", "")).lower().strip()
    content = str(item.get("content", "")).strip()
    if target not in _VALID_TARGETS or action not in _VALID_ACTIONS:
        return None
    if not content and action not in ("remove", "patch"):
        return None
    # Reject proposals that would fail or no-op at apply time.
    target_entry = item.get("target_entry") or None
    old_string = item.get("old_string") if item.get("old_string") is not None else None
    new_string = item.get("new_string") if item.get("new_string") is not None else None
    skill_name = item.get("skill_name") or None
    if action in ("replace", "remove") and not target_entry:
        # Memory replace/remove need an existing entry to match against.
        return None
    if target == "skill" and action == "patch" and not (
        skill_name and old_string and new_string
    ):
        return None
    try:
        confidence = max(0.0, min(1.0, float(item.get("confidence", 0.0))))
    except (TypeError, ValueError):
        confidence = 0.0
    risk = str(item.get("risk", "low")).lower().strip()
    priority = str(item.get("priority", "normal")).lower().strip()
    return Proposal(
        id=str(item.get("id") or fallback_id),
        target=target,  # type: ignore[arg-type]
        action=action,  # type: ignore[arg-type]
        content=content,
        reason=str(item.get("reason", "")).strip(),
        confidence=confidence,
        risk=risk if risk in _VALID_RISK else "low",  # type: ignore[arg-type]
        priority=priority if priority in _VALID_PRIORITY else "normal",  # type: ignore[arg-type]
        provenance=str(item.get("provenance", "")).strip(),
        skill_name=skill_name,
        old_string=old_string,
        new_string=new_string,
        target_entry=target_entry,
    )


def _parse_json_object(text: str) -> dict[str, Any] | list[dict[str, Any]]:
    """Best-effort extraction of a JSON object or array from an LLM response.

    New prompt expects {"proposals": [...], "atoms": [...]}.
    Falls back to array-only (backward compat).
    """
    if not text:
        return {}
    text = text.strip()
    # Strip markdown code fences if present.
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text).strip()
    try:
        data = json.loads(text)
    except Exception:
        match = re.search(r"[\[{].*[\]}]", text, re.DOTALL)
        if not match:
            return []
        try:
            data = json.loads(match.group(0))
        except Exception:
            return []
    return data


def _parse_json_array(text: str) -> list[dict[str, Any]]:
    """Best-effort extraction of a JSON array from an LLM response."""
    if not text:
        return []
    text = text.strip()
    # Strip markdown code fences if present.
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text).strip()
    try:
        data = json.loads(text)
    except Exception:
        match = re.search(r"\[.*\]", text, re.DOTALL)
        if not match:
            return []
        try:
            data = json.loads(match.group(0))
        except Exception:
            return []
    if isinstance(data, dict):
        # Some models wrap the array, e.g. {"proposals": [...]}.
        for key in ("proposals", "items", "data"):
            if isinstance(data.get(key), list):
                return data[key]
        return [data]
    return data if isinstance(data, list) else []
