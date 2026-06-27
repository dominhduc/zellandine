# GC Memory Collector

Zellandine's Stage 3 is a deterministic, GC-inspired memory quality system for Hermes Agent.

It does not call an LLM. It does not auto-delete anything. It builds a metadata index, discovers roots, marks liveness, proposes manual-review compactions/archives, and emits quality metrics.

---

## Root Discovery

Before marking, the collector builds a *root set* — the set of entries that are definitely live.

Implemented in `src/zellandine/roots.py`.

| Root kind | Source | Strength |
|-----------|--------|----------|
| User entries | `hermes_api.read_memory()["user"]` | hard |
| Pinned memory | entries with `[pinned]` prefix | hard |
| Skill names | `skill_context_block()` | soft |
| Recent episode texts | last N session episodes | soft |

Hard roots survive any collection. Soft roots influence liveness but may still be swept.

---

## Liveness Marking

Implemented in `src/zellandine/mark.py`.

Each memory entry receives one of four liveness states:

| State | Meaning |
|-------|---------|
| `LIVE` | Anchored to a hard root. Never proposed for removal. |
| `WEAK_LIVE` | Overlaps a soft root. Safe to keep; could be archived later. |
| `DUPLICATE` | Near-duplicate of a longer entry (Jaccard ≥ 0.5). Candidate for compaction or removal. |
| `UNKNOWN` | No root overlap found. Never auto-removed — requires human review. |

**Rules (applied in order, first match wins):**

1. Pinned entry → `LIVE`
2. User entry → `LIVE`
3. Hard root overlap (Jaccard word-set similarity ≥ 0.3) → `LIVE`
4. Soft root overlap (Jaccard ≥ 0.2) → `WEAK_LIVE`
5. Near-duplicate of a longer entry (Jaccard ≥ 0.5) → `DUPLICATE`
6. Otherwise → `UNKNOWN`

(Thresholds are defined in `src/zellandine/mark.py`.)

---

## Generational Metadata

Implemented in `src/zellandine/index.py`. Stored in `~/.hermes/zellandine/zellandine-index.json`.

The index is a *metadata sidecar* — it tracks observation history without being a second memory store.

| Generation | Threshold |
|------------|-----------|
| `EPHEMERAL` | Never seen before |
| `YOUNG` | Seen 1–2 times |
| `SURVIVOR` | Seen 3+ times, or referenced by 2+ entries |
| `TENURED` | Seen 5+ times |
| `PINNED` | Explicitly pinned; never promoted or auto-removed |

Promotion runs on each cycle via `update_generations()`. The `seen_count` and `last_seen_at` fields are updated after checking promotion thresholds, not before — so a newly seen entry can't skip straight to SURVIVOR.

---

## Compaction Proposals

Implemented in `src/zellandine/memory_gc.py` (`propose_compactions()`).

When two entries have Jaccard similarity ≥ 0.5, the collector proposes *replacing the shorter one with the longer canonical one*. This is safer than removal: the information is preserved in the longer form.

Compaction proposals are generated **before** sweep proposals. If a shorter entry is already targeted by a compaction, no redundant sweep proposal is generated for it.

Constraints:
- Pinned entries are never compaction targets
- Confidence is always 0.72 (below the 0.9 auto-apply threshold)
- Risk is `low`

---

## Sweep Proposals

For `DUPLICATE` entries not covered by compaction, the collector proposes removal:

- Action: `remove`
- Confidence: `min(0.69, min_confidence)` — always below auto-apply threshold
- Risk: `medium`
- Requires manual review to apply

---

## Tombstones

Implemented in `src/zellandine/index.py` (`add_tombstone()`, `is_tombstoned()`).

When a proposal is applied (via `zellandine apply`), the removed or archived entry is tombstoned in the index. Tombstones have a TTL (default 90 days).

On the next cycle, `_filter_tombstoned_proposals()` in `run.py` prevents the consolidation stage from re-adding tombstoned facts.

---

## Write Barriers / Dirty Cards

Implemented in `src/zellandine/index.py` (`add_dirty_card()`, `consume_dirty_cards()`).

When `zellandine apply` successfully mutates memory, it records a dirty card for the affected entry. Dirty cards track:
- `entry_hash` — content hash of the affected entry
- `action` — what happened (`add`, `remove`, `replace`)
- `target` — `memory` or `user`
- `proposal_id`
- `recorded_at`

Dirty cards are consumed (deleted) after being read. They are available for future collection pressure analysis.

---

## Safe-Points

Implemented in `src/zellandine/apply.py`.

When a dream cycle runs, it snapshots the current memory hashes into the artifact manifest:

```json
{
  "snapshot": {
    "memory_hash": "sha256:...",
    "user_hash": "sha256:...",
    "created_at": "2026-06-27T..."
  }
}
```

When `zellandine apply` runs, it recomputes the current hashes and checks for drift. If memory has changed since the dream cycle ran:
- The drift is recorded in the result
- Proposals whose `target_entry` no longer exists in the current memory are skipped rather than failing

This prevents a stale artifact from corrupting memory that has since been updated.

---

## Quality Metrics

Collected at the end of each cycle and written to `manifest.json` and `report.md`.

| Field | Meaning |
|-------|---------|
| `total_entries` | All memory + user entries scanned |
| `live_entries` | Marked LIVE |
| `weak_live_entries` | Marked WEAK_LIVE |
| `duplicate_entries` | Marked DUPLICATE |
| `unknown_entries` | Marked UNKNOWN |
| `young_entries` | Generational count |
| `tenured_entries` | Generational count |
| `pinned_entries` | Generational count |
| `tombstone_count` | Active tombstones in index |
| `dirty_card_count` | Pending dirty cards |
| `proposals_created` | GC proposals staged this cycle |

---

## Archive vs Remove Policy

| Operation | When used | Confidence required | Provenance required |
|-----------|-----------|--------------------|--------------------|
| `remove` | Entry is definitively dead | ≥ 0.85 | Yes |
| `replace` (archival) | Prepend `[ARCHIVED]` — keeps content for reference | ≥ 0.75 | No (recommended) |
| `gc-compact` | Replace shorter dup with longer canonical | 0.72 | No |
| `gc-dup` | Remove near-dup not covered by compaction | ≤ 0.69 | No |

---

## Dry-Run Side-Effect Rules

When `zellandine run --dry-run` is called:
- The metadata index is **not** saved (no writes to `zellandine-index.json`)
- No artifact directory is created
- No proposals are staged
- No state (`state.json`) is updated
- All collection and marking still runs — the report and digest are generated in memory

`zellandine apply --dry-run`:
- Reads current memory and checks for drift
- Prints what would be applied
- Does **not** mutate memory, write backups, or update the index

---

## Module Map

| Module | Responsibility |
|--------|---------------|
| `liveness.py` | `Generation`, `Liveness` enums; `MemoryHeader` dataclass |
| `roots.py` | `build_roots()` — assemble root set from Hermes state |
| `mark.py` | `mark_entries()` — classify entries against roots |
| `index.py` | Metadata sidecar: generations, tombstones, dirty cards |
| `memory_gc.py` | `collect_memory()` — orchestrate mark/sweep/compact; `propose_compactions()` |
| `run.py` | Wires Stage 3 into the dream cycle; writes snapshot hashes |
| `apply.py` | Safe-point check; tombstone/dirty-card recording on apply |
