"""Apply and revert staged proposals against live Hermes state.

This is the ONLY module that mutates the agent's memory/skills, and only when
invoked explicitly via `zellandine apply`. Before applying, the current
memory files are snapshotted into the artifact's backup/ dir so the whole
operation is revertable.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import hermes_api, index as idx_module
from .artifact import content_hash, read_manifest, read_proposals


def _audit(path: Path, entry: dict[str, Any]) -> None:
    entry = {"ts": datetime.now(timezone.utc).isoformat(), **entry}
    with open(path / "audit.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _should_apply(p: dict[str, Any], *, auto: bool, auto_threshold: float,
                  priority: str | None, target_kind: str | None) -> bool:
    if priority and p.get("priority") != priority:
        return False
    if target_kind and p.get("target") != target_kind:
        return False
    if auto:
        return (
            float(p.get("confidence", 0)) >= auto_threshold
            and p.get("risk") == "low"
        )
    # Manual mode: apply proposals explicitly marked approved.
    return bool(p.get("approved"))


def _is_archival_replace(p: dict[str, Any]) -> bool:
    """True if this replace proposal archives (prepends [ARCHIVED]) the target."""
    return (
        p.get("action") == "replace"
        and str(p.get("content", "")).startswith("[ARCHIVED]")
    )


def _maybe_record_tombstone(index_data: dict[str, Any], p: dict[str, Any]) -> None:
    """Record a tombstone if the proposal is a destructive or archival operation."""
    action = p.get("action")
    target = p.get("target", "")
    target_entry = p.get("target_entry") or ""
    proposal_id = p.get("id", "unknown")

    if target not in ("memory", "user") or not target_entry:
        return

    if action == "remove":
        idx_module.add_tombstone(
            index_data,
            target=target,
            text=target_entry,
            proposal_id=proposal_id,
            reason=f"removed by proposal {proposal_id}",
        )
    elif _is_archival_replace(p):
        idx_module.add_tombstone(
            index_data,
            target=target,
            text=target_entry,
            proposal_id=proposal_id,
            reason=f"archived by proposal {proposal_id}",
        )


def _record_dirty_card(
    index_data: dict[str, Any],
    p: dict[str, Any],
    artifact_id: str | None = None,
) -> None:
    """Record a write-barrier dirty card AND provenance for a successful mutation."""
    action = p.get("action", "")
    target = p.get("target", "")
    proposal_id = p.get("id", "unknown")

    if target == "skill":
        skill_name = p.get("skill_name") or ""
        if skill_name:
            idx_module.add_dirty_card(
                index_data,
                target="skill",
                text=skill_name,
                proposal_id=proposal_id,
                action="patch",
                reason="proposal_applied",
            )
        return

    # For memory/user: record content card (add/replace) and target_entry card (replace/remove)
    content = p.get("content") or ""
    target_entry = p.get("target_entry") or ""

    if action in ("add", "replace") and content:
        idx_module.add_dirty_card(
            index_data,
            target=target,
            text=content,
            proposal_id=proposal_id,
            action=action,
            reason="proposal_applied",
        )
    if action in ("replace", "remove") and target_entry:
        idx_module.add_dirty_card(
            index_data,
            target=target,
            text=target_entry,
            proposal_id=proposal_id,
            action=action,
            reason="proposal_applied",
        )

    # Update provenance on the index entry (if it's already indexed — new
    # content gets indexed on the next cycle's refresh, so this backfills
    # provenance for entries the index has already seen).
    from .liveness import stable_entry_hash

    if action in ("add", "replace") and content and target in ("memory", "user"):
        h = stable_entry_hash(target, content)
        entry = index_data.setdefault("entries", {}).get(h)
        if entry is not None:
            notes = entry.setdefault("notes", {})
            notes.setdefault("source_proposal_ids", []).append(proposal_id)
            if artifact_id and not notes.get("source_dream_cycle"):
                notes["source_dream_cycle"] = artifact_id


def apply_artifact(
    artifact_path: Path,
    *,
    auto: bool = False,
    auto_threshold: float = 0.9,
    dry_run: bool = False,
    priority: str | None = None,
    target_kind: str | None = None,
) -> dict[str, Any]:
    """Apply selected proposals from an artifact through native Hermes APIs."""
    manifest = read_manifest(artifact_path)
    proposals = read_proposals(artifact_path)

    selected = [
        p for p in proposals
        if _should_apply(p, auto=auto, auto_threshold=auto_threshold,
                         priority=priority, target_kind=target_kind)
    ]

    if not selected:
        return {"applied": 0, "skipped": len(proposals), "results": [],
                "note": "No proposals matched (mark approved, or use --auto)."}

    if dry_run:
        return {
            "applied": 0,
            "would_apply": len(selected),
            "results": [{"id": p.get("id"), "target": p.get("target"),
                         "action": p.get("action"), "preview": True} for p in selected],
        }

    # --- Safe-point check ---
    current_memory = hermes_api.read_memory()
    current_mem_hash = content_hash(current_memory.get("memory", []))
    current_user_hash = content_hash(current_memory.get("user", []))
    snapshot = getattr(manifest, "snapshot", None) or {}
    drift_detected = False
    if snapshot:
        drift_detected = (
            snapshot.get("memory_hash") != current_mem_hash
            or snapshot.get("user_hash") != current_user_hash
        )

    # Under drift: filter proposals whose target_entry no longer exists in memory
    all_current_entries = (
        current_memory.get("memory", []) + current_memory.get("user", [])
    )
    skipped_stale = 0
    safe_selected = []
    for p in selected:
        action = p.get("action")
        target_entry = p.get("target_entry")
        if drift_detected and action in ("replace", "remove") and target_entry:
            if not any(target_entry in e or e in target_entry for e in all_current_entries):
                skipped_stale += 1
                _audit(artifact_path, {"event": "skip_stale", "id": p.get("id"),
                                       "reason": "target_entry not found after drift"})
                continue
        safe_selected.append(p)

    # Snapshot memory before any mutation.
    backup = artifact_path / "backup"
    snapped = hermes_api.snapshot_memory(backup)
    _audit(artifact_path, {"event": "backup", "files": snapped})

    # Load index for tombstone recording
    index_data = idx_module.load_index()

    results: list[dict[str, Any]] = []
    applied = 0
    for p in safe_selected:
        try:
            res = _apply_one(p)
            # Native MemoryStore/skill_manage signal failure via {"success": False}
            # rather than raising — a no-match replace/remove or limit overflow.
            ok = not (isinstance(res, dict) and res.get("success") is False)
            if ok:
                applied += 1
                # Record tombstone for destructive/archival operations
                _maybe_record_tombstone(index_data, p)
                # Record dirty card (write barrier) + provenance
                _record_dirty_card(index_data, p, artifact_id=manifest.artifact_id)
            results.append({"id": p.get("id"), "ok": ok, "result": res})
            _audit(artifact_path, {"event": "apply", "id": p.get("id"),
                                   "target": p.get("target"), "action": p.get("action"),
                                   "ok": ok})
        except Exception as exc:
            results.append({"id": p.get("id"), "ok": False, "error": str(exc)})
            _audit(artifact_path, {"event": "apply", "id": p.get("id"),
                                   "ok": False, "error": str(exc)})

    # Save index (tombstones + dirty cards) — failure is non-fatal
    try:
        idx_module.save_index(index_data)
    except Exception as exc:
        _audit(artifact_path, {"event": "index_save_failed", "error": str(exc)})

    # Update manifest with partial/applied/failed status
    manifest.applied_count = applied
    total_selected = len(selected)
    if applied == total_selected and applied > 0:
        manifest.status = "applied"
    elif 0 < applied < total_selected:
        manifest.status = "partially_applied"
    elif applied == 0 and total_selected > 0:
        if not manifest.status.startswith("applied"):  # don't overwrite an applied status
            manifest.status = "failed" if not skipped_stale else "partially_applied"
    (artifact_path / "manifest.json").write_text(manifest.to_json(), encoding="utf-8")

    # Record acceptance outcome for cross-cycle self-correction — best-effort,
    # a state write failure must never fail an otherwise successful apply.
    try:
        from collections import defaultdict

        from .state import record_acceptance

        action_counts: dict[str, dict[str, int]] = defaultdict(
            lambda: {"proposed": 0, "applied": 0}
        )
        for p in proposals:
            action_counts[p.get("action", "unknown")]["proposed"] += 1
        applied_ids = {r.get("id") for r in results if r.get("ok")}
        for p in proposals:
            if p.get("id") in applied_ids:
                action_counts[p.get("action", "unknown")]["applied"] += 1

        record_acceptance(
            artifact_id=manifest.artifact_id,
            proposed=len(proposals),
            applied=applied,
            rejected=len(selected) - applied,  # selected but failed to apply
            reverted=0,
            action_breakdown=dict(action_counts),
        )
    except Exception as exc:
        _audit(artifact_path, {"event": "acceptance_record_failed", "error": str(exc)})

    return {
        "applied": applied,
        "selected": total_selected,
        "skipped_stale": skipped_stale,
        "drift_detected": drift_detected,
        "results": results,
    }


def _apply_one(p: dict[str, Any]) -> Any:
    target = p.get("target")
    action = p.get("action")
    if target in ("memory", "user"):
        return hermes_api.apply_memory(
            action=action,
            target=target,
            content=p.get("content", ""),
            old_text=p.get("target_entry"),
        )
    if target == "skill":
        if action != "patch":
            raise ValueError(f"only skill patch is supported via apply (got {action})")
        return hermes_api.apply_skill_patch(
            skill_name=p.get("skill_name") or "",
            old_string=p.get("old_string") or "",
            new_string=p.get("new_string") or "",
        )
    raise ValueError(f"unknown target: {target}")


def revert_artifact(artifact_path: Path) -> dict[str, Any]:
    """Restore memory from the artifact's backup snapshot.

    Note: skill patches are not auto-reverted (Hermes skill_manage has its own
    .bak files); memory is restored from snapshot.
    """
    backup = artifact_path / "backup"
    restored = hermes_api.restore_memory(backup)
    _audit(artifact_path, {"event": "revert", "restored": restored})

    try:
        manifest = read_manifest(artifact_path)
        manifest.status = "reverted"
        manifest.reverted_count = manifest.applied_count
        (artifact_path / "manifest.json").write_text(manifest.to_json(), encoding="utf-8")
    except Exception:
        pass

    return {"restored": restored,
            "note": "Memory restored from snapshot. Skill patches (if any) "
                    "must be reverted via Hermes' own .bak files."}
