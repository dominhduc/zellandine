"""Dream cycle state persistence.

Tracks last run timestamp, episode counts, and session pointers
so each cycle knows what's new since the last dream.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from hermes_constants import get_hermes_home  # type: ignore
except Exception:

    def get_hermes_home() -> Path:
        return Path.home() / ".hermes"


def state_path() -> Path:
    return Path(get_hermes_home()) / "zellandine" / "state.json"


def read_state() -> dict[str, Any]:
    """Read dream cycle state."""
    p = state_path()
    if not p.exists():
        return default_state()
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default_state()


def write_state(state: dict[str, Any]) -> None:
    """Persist dream cycle state."""
    p = state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def default_state() -> dict[str, Any]:
    return {
        "last_dream_at": None,
        "total_cycles": 0,
        "total_proposals": 0,
        "total_applied": 0,
        "total_reverted": 0,
        "recent_session_ids": [],
        "created_at": datetime.now(timezone.utc).isoformat(),
        # Acceptance tracking (cross-cycle bootstrapping)
        "cycle_history": [],          # list of {artifact_id, proposed, applied, rejected, reverted}
        "acceptance_rate_ema": None,  # exponential moving average of acceptance rate
        "rejection_reasons": {},      # {"duplicate": 3, "low_confidence": 1, ...}
        "past_insights": [],          # last N cycles' insights, condensed
    }


def record_cycle(
    *,
    artifact_id: str,
    episode_count: int = 0,
    proposal_count: int = 0,
    applied_count: int = 0,
    reverted_count: int = 0,
    session_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Update state after a dream cycle."""
    state = read_state()
    state["last_dream_at"] = datetime.now(timezone.utc).isoformat()
    state["total_cycles"] = state.get("total_cycles", 0) + 1
    state["total_proposals"] = state.get("total_proposals", 0) + proposal_count
    state["total_applied"] = state.get("total_applied", 0) + applied_count
    state["total_reverted"] = state.get("total_reverted", 0) + reverted_count
    if session_ids:
        state["recent_session_ids"] = session_ids[-50:]  # keep last 50
    write_state(state)
    return state


def record_acceptance(
    *,
    artifact_id: str,
    proposed: int,
    applied: int,
    rejected: int = 0,
    reverted: int = 0,
    rejection_reasons: dict[str, int] | None = None,
    action_breakdown: dict[str, dict[str, int]] | None = None,
    ema_alpha: float = 0.3,
) -> dict[str, Any]:
    """Record the acceptance outcome of a dream cycle's proposals.

    Updates the EMA of acceptance rate and the rejection reason tally.
    Called by `apply.py` after apply completes (or by the review workflow
    after manual review).

    action_breakdown: {"add": {"proposed": 3, "applied": 1}, "replace": {...}}
    """
    state = read_state()

    cycle_entry = {
        "artifact_id": artifact_id,
        "proposed": proposed,
        "applied": applied,
        "rejected": rejected,
        "reverted": reverted,
    }
    if action_breakdown:
        cycle_entry["action_breakdown"] = action_breakdown

    history = state.setdefault("cycle_history", [])
    history.append(cycle_entry)
    # Keep last 50 cycles
    state["cycle_history"] = history[-50:]

    # Update EMA
    if proposed > 0:
        rate = applied / proposed
        prev_ema = state.get("acceptance_rate_ema")
        if prev_ema is None:
            state["acceptance_rate_ema"] = round(rate, 3)
        else:
            state["acceptance_rate_ema"] = round(
                ema_alpha * rate + (1 - ema_alpha) * prev_ema, 3
            )

    # Update rejection reasons
    if rejection_reasons:
        reasons = state.setdefault("rejection_reasons", {})
        for reason, count in rejection_reasons.items():
            reasons[reason] = reasons.get(reason, 0) + count

    # Update per-action EMA so the prompt can bias add vs replace etc.
    if action_breakdown:
        action_emas = state.setdefault("action_acceptance_ema", {})
        for action, counts in action_breakdown.items():
            p = counts.get("proposed", 0)
            a = counts.get("applied", 0)
            if p > 0:
                rate = a / p
                prev = action_emas.get(action)
                if prev is None:
                    action_emas[action] = round(rate, 3)
                else:
                    action_emas[action] = round(
                        ema_alpha * rate + (1 - ema_alpha) * prev, 3
                    )

    write_state(state)
    return state


def acceptance_context() -> str:
    """Render acceptance-rate context for the consolidation prompt.

    Returns a short string like:
    'Previous 5 cycles: 3/5 proposals applied (acceptance EMA: 60%).
    Common rejection reasons: duplicate (3), low_confidence (1).'
    Returns empty string if insufficient history.
    """
    state = read_state()
    history = state.get("cycle_history", [])
    if len(history) < 2:
        return ""

    ema = state.get("acceptance_rate_ema")
    recent = history[-5:]
    total_proposed = sum(c.get("proposed", 0) for c in recent)
    total_applied = sum(c.get("applied", 0) for c in recent)

    parts = [
        f"Previous {len(recent)} cycles: "
        f"{total_applied}/{total_proposed} proposals applied"
    ]
    if ema is not None:
        parts.append(f"(acceptance EMA: {ema:.0%})")

    reasons = state.get("rejection_reasons", {})
    if reasons:
        # Top 3 reasons
        sorted_reasons = sorted(reasons.items(), key=lambda x: -x[1])[:3]
        reason_str = ", ".join(f"{r} ({c})" for r, c in sorted_reasons)
        parts.append(f"Common rejection reasons: {reason_str}")

    # Actionable nudge
    if ema is not None and ema < 0.5:
        parts.append(
            "Low acceptance rate — bias toward 'replace' over 'add', "
            "and raise confidence thresholds."
        )
    elif ema is not None and ema > 0.8:
        parts.append("High acceptance rate — maintain current quality.")

    # Per-action bias: if one action is consistently rejected more, say so.
    action_emas = state.get("action_acceptance_ema", {})
    if action_emas:
        add_rate = action_emas.get("add")
        replace_rate = action_emas.get("replace")
        if add_rate is not None and replace_rate is not None:
            if add_rate < replace_rate - 0.2:
                parts.append(
                    f"'add' proposals accepted {add_rate:.0%} vs 'replace' "
                    f"at {replace_rate:.0%} — prefer 'replace' over 'add'"
                )
            elif replace_rate < add_rate - 0.2:
                parts.append(
                    f"'replace' proposals accepted {replace_rate:.0%} vs 'add' "
                    f"at {add_rate:.0%} — be more conservative with replacements"
                )

    return ". ".join(parts) + "." if parts else ""


def record_insights(artifact_id: str, insights: list[dict[str, Any]]) -> None:
    """Record this cycle's insights for cross-cycle pattern detection.

    Stores a condensed form: type, content (truncated), confidence, artifact_id.
    Keeps last 20 insights across all cycles.
    """
    state = read_state()
    past = state.setdefault("past_insights", [])
    for insight in insights:
        past.append({
            "type": insight.get("type", "pattern"),
            "content": insight.get("content", "")[:200],
            "confidence": insight.get("confidence", 0.5),
            "artifact_id": artifact_id,
        })
    state["past_insights"] = past[-20:]
    write_state(state)


def past_insights_block(max_items: int = 10) -> str:
    """Render past insights for the REM synthesis prompt.

    Returns a placeholder string if no past insights.
    """
    state = read_state()
    past = state.get("past_insights", [])
    if not past:
        return "(none — first cycle or no past insights)"

    recent = past[-max_items:]
    lines = []
    for i, ins in enumerate(recent, 1):
        lines.append(
            f"{i}. [{ins.get('type', 'pattern')}] {ins.get('content', '')} "
            f"(conf {ins.get('confidence', 0.5):.1f})"
        )
    return "\n".join(lines)
