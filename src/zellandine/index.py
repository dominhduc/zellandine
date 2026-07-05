"""Metadata sidecar index for GC memory collector.

Tracks entry hashes, generations, reference counts, tombstones, and dirty cards.
This is NOT a second memory store — Hermes memory remains the source of truth.
Only metadata and short snippets are stored here.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from datetime import timedelta

from .liveness import (
    Generation,
    is_pinned_text,
    stable_entry_hash,
    utc_now_iso,
)

_DEFAULT_INDEX_FILENAME = "zellandine-index.json"


def default_index_path() -> Path:
    try:
        from . import hermes_api
        home = Path(hermes_api.hermes_home())
    except Exception:
        home = Path.home() / ".hermes"
    return home / "zellandine" / _DEFAULT_INDEX_FILENAME


def empty_index() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "updated_at": utc_now_iso(),
        "entries": {},
        "tombstones": [],
        "dirty_cards": [],
    }


def load_index(path: Path | None = None) -> dict[str, Any]:
    """Load the metadata index, returning empty if missing or corrupt."""
    target = path or default_index_path()
    if not target.exists():
        return empty_index()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return empty_index()
        # Fill in missing top-level keys for forward compatibility
        result = empty_index()
        result.update(data)
        if not isinstance(result.get("entries"), dict):
            result["entries"] = {}
        if not isinstance(result.get("tombstones"), list):
            result["tombstones"] = []
        if not isinstance(result.get("dirty_cards"), list):
            result["dirty_cards"] = []
        return result
    except Exception:
        return empty_index()


def save_index(index: dict[str, Any], path: Path | None = None) -> None:
    """Save the metadata index atomically enough for local use."""
    target = path or default_index_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    index["updated_at"] = utc_now_iso()
    target.write_text(
        json.dumps(index, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )


def add_tombstone(
    index: dict[str, Any],
    *,
    target: str,
    text: str,
    proposal_id: str,
    reason: str,
    ttl_days: int = 90,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record a tombstone for a removed/archived memory entry."""
    ts = (now or datetime.now(timezone.utc))
    expiry = ts + timedelta(days=ttl_days)
    entry_hash = stable_entry_hash(target, text)
    tombstones = index.setdefault("tombstones", [])
    tombstones.append({
        "entry_hash": entry_hash,
        "target": target,
        "removed_at": ts.isoformat(),
        "reason": reason,
        "proposal_id": proposal_id,
        "do_not_readd_until": expiry.isoformat(),
        "replacement_hash": None,
    })
    return index


def is_tombstoned(
    index: dict[str, Any],
    *,
    target: str,
    text: str,
    now: datetime | None = None,
) -> bool:
    """Check if a memory entry is currently tombstoned (within TTL)."""
    entry_hash = stable_entry_hash(target, text)
    now_ts = (now or datetime.now(timezone.utc))
    for t in index.get("tombstones", []):
        if t.get("entry_hash") != entry_hash:
            continue
        if t.get("target") != target:
            continue
        expiry_str = t.get("do_not_readd_until")
        if not expiry_str:
            return True
        try:
            expiry = datetime.fromisoformat(expiry_str)
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if now_ts < expiry:
                return True
        except Exception:
            return True
    return False


def add_dirty_card(
    index: dict[str, Any],
    *,
    target: str,
    text: str,
    proposal_id: str,
    action: str,
    reason: str,
    now: str | None = None,
) -> dict[str, Any]:
    """Record a mutation event (write barrier) for later collection pressure analysis."""
    entry_hash = stable_entry_hash(target, text)
    cards = index.setdefault("dirty_cards", [])
    cards.append({
        "target": target,
        "entry_hash": entry_hash,
        "proposal_id": proposal_id,
        "changed_at": now or utc_now_iso(),
        "action": action,
        "reason": reason,
    })
    return index


def consume_dirty_cards(
    index: dict[str, Any],
    *,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Return pending dirty cards (does not remove them — first pass is append-only)."""
    cards = index.get("dirty_cards", [])
    if limit is not None:
        return cards[:limit]
    return list(cards)


def update_generations(index: dict[str, Any]) -> dict[str, Any]:
    """Apply generation promotion rules to all index entries.

    Promotion rules:
    - any → young: entry exists and is not pinned (handled in refresh)
    - young → survivor: seen_count >= 2 OR reference_count >= 2
    - survivor → tenured: seen_count >= 3 OR user_confirmed_count >= 1
    - any → pinned: pinned flag is True (never demoted)

    Pinned entries are never demoted.
    """
    entries = index.get("entries", {})
    for h, entry in entries.items():
        notes = entry.setdefault("notes", {})
        seen = notes.get("seen_count", 1)

        generation = entry.get("generation", Generation.UNKNOWN.value)
        pinned = entry.get("pinned", False)

        # Never demote pinned
        if pinned or generation == Generation.PINNED.value:
            entry["generation"] = Generation.PINNED.value
            notes["seen_count"] = seen + 1
            continue

        ref_count = entry.get("reference_count", 0)
        user_confirmed = entry.get("user_confirmed_count", 0)

        # Check promotion BEFORE incrementing seen_count
        if generation == Generation.UNKNOWN.value:
            entry["generation"] = Generation.YOUNG.value
        elif generation == Generation.YOUNG.value:
            if seen >= 2 or ref_count >= 2:
                entry["generation"] = Generation.SURVIVOR.value
        elif generation == Generation.SURVIVOR.value:
            if seen >= 3 or user_confirmed >= 1:
                entry["generation"] = Generation.TENURED.value
        # TENURED is never automatically removed — no demotion rule

        # Increment after promotion check so tests can set seen_count as threshold
        notes["seen_count"] = seen + 1
    return index


def refresh_index_from_entries(
    index: dict[str, Any],
    entries_by_target: dict[str, list[str]],
    *,
    now: str | None = None,
) -> dict[str, Any]:
    """Update index headers for all current memory entries.

    Preserves created_at for entries already seen; updates last_seen_at.
    Does not store full content — only a short snippet in notes.
    """
    timestamp = now or utc_now_iso()
    entries = index.setdefault("entries", {})

    for target, entry_list in entries_by_target.items():
        for text in entry_list:
            h = stable_entry_hash(target, text)
            existing = entries.get(h)

            if existing is None:
                # First sight
                generation = (
                    Generation.PINNED.value if is_pinned_text(text) else Generation.YOUNG.value
                )
                entries[h] = {
                    "entry_hash": h,
                    "target": target,
                    "generation": generation,
                    "created_at": timestamp,
                    "last_seen_at": timestamp,
                    "last_confirmed_at": None,
                    "source_sessions": [],
                    "reference_count": 0,
                    "user_confirmed_count": 0,
                    "agent_reference_count": 0,
                    "contradiction_count": 0,
                    "pinned": is_pinned_text(text),
                    "ttl_days": None,
                    "notes": {
                        "snippet": text[:120],
                        "source_proposal_ids": [],
                        "source_dream_cycle": None,
                        "source_episode_type": None,
                    },
                }
            else:
                # Subsequent sight — update last_seen_at, re-check pinned.
                # Provenance (source_proposal_ids etc.) is preserved, never
                # overwritten — only backfilled with empty defaults if absent.
                existing["last_seen_at"] = timestamp
                if is_pinned_text(text):
                    existing["generation"] = Generation.PINNED.value
                    existing["pinned"] = True
                # Refresh snippet in case text evolved
                notes = existing.setdefault("notes", {})
                notes["snippet"] = text[:120]
                notes.setdefault("source_proposal_ids", [])
                notes.setdefault("source_dream_cycle", None)
                notes.setdefault("source_episode_type", None)

    return index


def query_provenance(
    index: dict[str, Any],
    *,
    entry_text: str,
    target: str,
) -> dict[str, Any] | None:
    """Look up the provenance chain for a memory entry.

    Returns a flattened view of the index entry (including provenance notes)
    if found, else None. This lets any consumer ask: "Where did this memory
    come from?"
    """
    h = stable_entry_hash(target, entry_text)
    entry = index.get("entries", {}).get(h)
    if entry is None:
        return None
    return {
        "entry_hash": h,
        "target": target,
        "generation": entry.get("generation"),
        "created_at": entry.get("created_at"),
        "last_seen_at": entry.get("last_seen_at"),
        "source_proposal_ids": entry.get("notes", {}).get("source_proposal_ids", []),
        "source_dream_cycle": entry.get("notes", {}).get("source_dream_cycle"),
        "source_episode_type": entry.get("notes", {}).get("source_episode_type"),
        "reference_count": entry.get("reference_count", 0),
        "user_confirmed_count": entry.get("user_confirmed_count", 0),
        "contradiction_count": entry.get("contradiction_count", 0),
    }
