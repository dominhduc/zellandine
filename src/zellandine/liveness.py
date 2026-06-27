"""GC object header primitives for Hermes memory entries.

Provides deterministic hashing, generation/liveness classification,
and metadata dataclasses. No Hermes dependency — pure stdlib.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import re
from typing import Any


class Generation(str, Enum):
    EPHEMERAL = "ephemeral"
    YOUNG = "young"
    SURVIVOR = "survivor"
    TENURED = "tenured"
    PINNED = "pinned"
    UNKNOWN = "unknown"


class Liveness(str, Enum):
    LIVE = "live"
    WEAK_LIVE = "weak_live"
    STALE = "stale"
    DUPLICATE = "duplicate"
    CONTRADICTED = "contradicted"
    UNREACHABLE = "unreachable"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class MemoryHeader:
    entry_hash: str
    target: str
    generation: Generation = Generation.UNKNOWN
    created_at: str = ""
    last_seen_at: str = ""
    last_confirmed_at: str | None = None
    source_sessions: list[str] = field(default_factory=list)
    reference_count: int = 0
    user_confirmed_count: int = 0
    agent_reference_count: int = 0
    contradiction_count: int = 0
    pinned: bool = False
    ttl_days: int | None = None
    notes: dict[str, Any] = field(default_factory=dict)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_entry(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text


def stable_entry_hash(target: str, text: str) -> str:
    payload = f"{target}\n{normalize_entry(text)}".encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def infer_generation_from_text(text: str) -> Generation:
    lowered = text.lower()
    if "[pinned]" in lowered or "pinned:" in lowered:
        return Generation.PINNED
    if "[ephemeral]" in lowered or "ttl:" in lowered:
        return Generation.EPHEMERAL
    return Generation.UNKNOWN


def is_pinned_text(text: str) -> bool:
    return infer_generation_from_text(text) == Generation.PINNED
