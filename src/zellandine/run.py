"""Dream cycle orchestrator.

Wires the five stages into one run, writes an artifact, and returns a
summary. This is the function the CLI `run` command and the cron script call.

The run NEVER mutates live Hermes state — it only stages proposals and
produces a report/digest. Mutation happens in a separate `apply` step.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import hermes_api, state
from .artifact import Manifest, artifact_dir, content_hash, make_artifact_id, write_artifact
from .collect import collect
from .config import Config, build_provider, load_config
from .consolidate import consolidate
from .report import generate_report, generate_telegram_digest
from .synthesize import synthesize


def _filter_tombstoned_proposals(
    proposals: list,
    index: dict,
) -> list:
    """Remove add proposals whose content is tombstoned in the metadata index."""
    from .index import is_tombstoned

    result = []
    for p in proposals:
        if (
            getattr(p, "target", None) in ("memory", "user")
            and getattr(p, "action", None) == "add"
            and is_tombstoned(index, target=p.target, text=p.content)
        ):
            continue
        result.append(p)
    return result


def default_artifact_root() -> Path:
    return Path(hermes_api.hermes_home()) / "zellandine" / "artifacts"


def run_cycle(
    *,
    config: Config | None = None,
    depth: str = "full",
    dry_run: bool = False,
    session_limit: int | None = None,
    artifact_root: Path | None = None,
    time_budget_s: float | None = None,
    clock: Callable[[], float] | None = None,
) -> dict[str, Any]:
    """Run a full dream cycle. Returns a summary dict (incl. artifact path).

    `time_budget_s` guards the optional REM synthesis: if consolidation already
    consumed more than this, synthesis is skipped so the whole cycle finishes
    inside Hermes' cron script limit. `clock` is injectable for testing.
    """
    cfg = config or load_config()
    depth = depth or cfg.depth
    session_limit = session_limit or cfg.session_lookback
    artifact_root = artifact_root or default_artifact_root()
    provider = build_provider(cfg)
    if time_budget_s is None:
        time_budget_s = cfg.time_budget_s
    clock = clock or time.monotonic
    started_at_mono = clock()

    audit: list[dict[str, Any]] = []

    def log(stage: str, **data: Any) -> None:
        audit.append(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "stage": stage,
                **data,
            }
        )

    # Stage 1 — Collect
    collected = collect(session_limit=session_limit)
    log("collect", episodes=len(collected.episodes), sessions=collected.session_count,
        cron_errors=len(collected.cron_errors))

    # Load and refresh metadata index (Phase 6)
    from .index import load_index, save_index, refresh_index_from_entries, update_generations

    raw_memory = hermes_api.read_memory()
    idx = load_index()
    idx = refresh_index_from_entries(
        idx,
        {"memory": raw_memory.get("memory", []), "user": raw_memory.get("user", [])},
    )
    idx = update_generations(idx)

    # Stage 2 — Consolidate
    mem = hermes_api.memory_context_block()

    # Self-assessment: past acceptance rates feed back into the prompt so the
    # LLM can self-correct. Best-effort — never blocks the cycle.
    try:
        acceptance_hint = state.acceptance_context()
    except Exception:
        acceptance_hint = ""

    consolidation = consolidate(
        collected,
        provider=provider,
        current_memory=mem["memory"],
        current_user_profile=mem["user"],
        skill_list=hermes_api.skill_context_block(),
        existing_entries=raw_memory.get("memory", []) + raw_memory.get("user", []),
        max_proposals=cfg.max_proposals,
        min_confidence=cfg.min_confidence,
        allow_soul_changes=cfg.allow_soul_changes,
        acceptance_hint=acceptance_hint,
    )
    proposals = _filter_tombstoned_proposals(consolidation.proposals, idx)
    log("consolidate", proposals=len(proposals), provider=consolidation.model_used)

    # Stage 2.5 — Write atoms to shared knowledge base (alfred-knowledge/)
    atoms_written = 0
    candidates_written = 0
    if consolidation.atoms and not dry_run:
        try:
            from .alfred_knowledge import AlfredKnowledgeWriter
            writer = AlfredKnowledgeWriter()
            result = writer.write(consolidation.atoms)
            atoms_written = len(result.get("atoms_written", []))
            candidates_written = len(result.get("candidates_written", []))
            log("alfred_knowledge", atoms=atoms_written, candidates=candidates_written)
        except Exception as exc:
            # Never let atom writing break the dream cycle
            log("alfred_knowledge", error=str(exc))


    # Stage 3 — GC mark/sweep/compact; part of the "full" cycle only.
    gc_result = None
    if depth == "full":
        from .memory_gc import collect_memory, extract_skill_names_safely

        recent_episode_texts = [
            e.content for e in collected.episodes if getattr(e, "content", None)
        ]
        skill_context = hermes_api.skill_context_block()
        skill_names = extract_skill_names_safely(skill_context)

        gc_result = collect_memory(
            memory_entries=raw_memory.get("memory", []),
            user_entries=raw_memory.get("user", []),
            skill_names=skill_names,
            recent_episode_texts=recent_episode_texts,
            max_proposals=cfg.max_proposals,
            min_confidence=cfg.min_confidence,
            index=idx,
        )
        log(
            "gc",
            proposals=len(gc_result.proposals),
            duplicates=gc_result.metrics.duplicate_entries,
            live=gc_result.metrics.live_entries,
            weak_live=gc_result.metrics.weak_live_entries,
            unknown=gc_result.metrics.unknown_entries,
        )
        proposals = (proposals + gc_result.proposals)[: cfg.max_proposals]

    # Stage 4 — Synthesize (REM); skipped in "light" depth, and skipped under
    # time pressure (it's best-effort and never committed to memory).
    # artifact_id is minted here (rather than at Stage 5) so recorded insights
    # can point back at the dream cycle that produced them.
    artifact_id = make_artifact_id()
    synthesis = None
    synthesis_skipped = False
    if depth == "full":
        elapsed = clock() - started_at_mono
        if elapsed > time_budget_s:
            synthesis_skipped = True
            log("synthesize", skipped=True, elapsed=round(elapsed, 1))
        else:
            # Cross-cycle context: what past dreams noticed. Best-effort.
            try:
                past_insights = state.past_insights_block()
            except Exception:
                past_insights = ""

            # Phase 2: feed validated atoms (from LERNIN) into synthesis so REM
            # can distinguish confirmed knowledge from conjecture.
            validated_atoms_context = ""
            try:
                from .alfred_knowledge import read_validated_atoms_context
                validated_atoms_context = read_validated_atoms_context()
            except Exception:
                pass

            synthesis = synthesize(
                collected,
                proposals,
                past_insights=past_insights,
                provider=provider,
                validated_atoms_context=validated_atoms_context,
            )
            log(
                "synthesize",
                insights=len(synthesis.insights),
                validated_atoms=len(validated_atoms_context.split("\n")) if validated_atoms_context else 0,
            )

            # Record this cycle's insights for future cycles (not in dry-run —
            # the same gate as every other state write in this function).
            if synthesis.insights and not dry_run:
                try:
                    state.record_insights(
                        artifact_id,
                        [ins.to_dict() for ins in synthesis.insights],
                    )
                except Exception:
                    pass

    # Stage 5 — Report
    quality = gc_result.metrics.to_dict() if gc_result else None
    report = generate_report(
        artifact_id=artifact_id,
        episode_count=len(collected.episodes),
        proposals=proposals,
        synthesis=synthesis,
        dry_run=dry_run,
        quality_metrics=quality,
    )
    digest = generate_telegram_digest(
        artifact_id=artifact_id,
        episode_count=len(collected.episodes),
        proposals=proposals,
        synthesis=synthesis,
    )

    snapshot = {
        "memory_hash": content_hash(raw_memory.get("memory", [])),
        "user_hash": content_hash(raw_memory.get("user", [])),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    manifest = Manifest(
        artifact_id=artifact_id,
        status="dry-run" if dry_run else "staged",
        depth=depth,
        dry_run=dry_run,
        session_count=collected.session_count,
        episode_count=len(collected.episodes),
        proposal_count=len(proposals),
        config={
            "apply_mode": cfg.apply_mode,
            "max_proposals": cfg.max_proposals,
            "min_confidence": cfg.min_confidence,
            "provider": consolidation.model_used,
            "session_lookback": session_limit,
        },
        snapshot=snapshot,
        quality=quality,
    )

    path = None
    if not dry_run:
        path = artifact_dir(artifact_root, artifact_id)
        log("report", artifact=str(path))
        write_artifact(path, manifest, proposals, report, audit_entries=audit)
        state.record_cycle(
            artifact_id=artifact_id,
            episode_count=len(collected.episodes),
            proposal_count=len(proposals),
            session_ids=[d for d in (e.session_id for e in collected.episodes) if d],
        )
        save_index(idx)

    return {
        "artifact_id": artifact_id,
        "artifact_path": str(path) if path else None,
        "dry_run": dry_run,
        "episode_count": len(collected.episodes),
        "session_count": collected.session_count,
        "proposal_count": len(proposals),
        "insight_count": len(synthesis.insights) if synthesis else 0,
        "synthesis_skipped": synthesis_skipped,
        "provider": consolidation.model_used,
        "atoms_written": atoms_written,
        "candidates_written": candidates_written,
        "report": report,
        "digest": digest,
    }
