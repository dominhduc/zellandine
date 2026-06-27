# Zellandine — Architecture Document

> **A native dreaming system for Hermes Agent.** Sleep-inspired memory consolidation, skill evolution, and self-reflection — built on Hermes' own APIs, safe by design, contributing back to the community.

---

## 1. The Problem

Every Hermes session starts with the same ~3,700 chars of injected memory. The agent forgets corrections from three sessions ago. Skills don't evolve unless manually patched. No system connects dots across sessions, surfaces patterns, or prunes stale knowledge.

Hermes has all the **primitives** — `memory()`, `skill_manage()`, `session_search()`, `cron` — but no **orchestration loop** that uses them during idle time to consolidate, prune, and improve.

## 2. Design Principles

| Principle | What it means |
|-----------|--------------|
| **Hermes-native** | Uses `memory()`, `skill_manage()`, `session_search()`, `cron` APIs directly. No parallel memory store. No flat-file duplication. |
| **Safe by default** | Every proposed change is staged in an artifact. Nothing mutates live state without review + explicit apply. Full revert via backups. |
| **Cheap to run** | Nightly cycle costs < $0.03 in API tokens. Uses the agent's existing model. No vector DB required. |
| **Observable** | Dream journal delivered to Telegram. Artifacts inspectable on disk. Run ledger for auditability. |
| **Configurable** | Fully dormant by default. Operator opts in per feature. Schedule, depth, and delivery are all configurable. |
| **Community-ready** | Ships as a proper Hermes plugin with skill, cron integration, and documentation. MIT licensed. |

## 3. Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                      ZELLANDINE DREAM CYCLE                     │
│                   (cron: nightly, configurable)                  │
│                                                                 │
│  ┌──────────┐    ┌──────────────┐    ┌──────────┐    ┌───────┐ │
│  │ COLLECT  │───▶│ CONSOLIDATE  │───▶│  GC      │───▶│SYNTH  │ │
│  │ (NREM-1) │    │  (NREM-2)    │    │(downscal)│    │ (REM) │ │
│  └──────────┘    └──────────────┘    └──────────┘    └───────┘ │
│       │                 │                 │              │      │
│       ▼                 ▼                 ▼              ▼      │
│  session_search    memory()          mark/sweep     skill_     │
│  cron outputs      skill_manage()    /compact       manage()   │
│  error logs        (patch)           proposals      (patch)    │
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │                    STAGE → REVIEW → APPLY                 │   │
│  │                                                          │   │
│  │  artifacts/dream-YYYY-MM-DD/                             │   │
│  │    manifest.json    — run metadata, timestamps           │   │
│  │    report.md        — human-readable dream report        │   │
│  │    proposals.jsonl  — staged changes with provenance     │   │
│  │    audit.jsonl      — every action, timestamped          │   │
│  │    backup/          — pre-apply snapshots                │   │
│  └──────────────────────────────────────────────────────────┘   │
│                          │                                      │
│                          ▼                                      │
│  ┌──────────┐    ┌──────────────┐    ┌───────────────────────┐  │
│  │ DELIVER  │    │  JOURNAL     │    │  MORNING BRIEF HOOK   │  │
│  │ Telegram │    │  Obsidian    │    │  (inject into existing│  │
│  │ summary  │    │  vault       │    │   morning brief cron) │  │
│  └──────────┘    └──────────────┘    └───────────────────────┘  │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

## 4. The Five Stages

### Stage 1 — COLLECT (Sleep Onset / Hippocampal Replay)

**Goal:** Gather the raw material from the day.

**Inputs:**
- `session_search(limit=N, sort="newest")` — recent session digests
- Cron job output logs (`~/.hermes/cron/output/`) — what ran, what failed
- Previous dream artifact (if any) — continuity marker
- System prompt snapshot — current memory + skill state

**Process:**
- Extract compact session digests (title, first/last messages, key turns)
- Read cron run statuses and errors from the last 24h
- Identify "episodes": decisions, corrections, new tasks, errors, preferences

**Output:** `episodes.jsonl` — one JSON object per salient episode

```json
{
  "source": "session:abc123",
  "timestamp": "2026-06-24T15:30:00+07:00",
  "type": "correction",
  "content": "User corrected greeting time: said 'Good morning' at 20:00",
  "existing_memory_match": "User in UTC+7... NEVER greet with assumed time-of-day",
  "severity": "high"
}
```

### Stage 2 — CONSOLIDATE (NREM-2 / Declarative Memory)

**Goal:** Convert episodes into structured proposals for memory, skills, and user profile.

**Process (single LLM pass with structured output):**

The model receives:
1. Collected episodes (from Stage 1)
2. Current memory state (both stores, via `memory(action=read)`)
3. Current user profile
4. Skill list with descriptions

The model outputs proposals in structured JSON:

```json
[
  {
    "id": "dream-001",
    "target": "memory",
    "action": "add",
    "content": "Cron job greeting fix: Inbox Digest now checks `date '+%H'` before greeting",
    "target_entry": null,
    "reason": "Recurring correction — user raised greeting-time errors 3+ times",
    "confidence": 0.95,
    "risk": "low",
    "provenance": "session:abc123, session:def456, session:ghi789"
  },
  {
    "id": "dream-002",
    "target": "skill",
    "action": "patch",
    "skill_name": "email-triage",
    "old_string": "Label: email-cli apply label:X \"subject:...\" is:unread",
    "new_string": "Label: email-cli apply label:X \"subject:...\" (NEVER use is:unread)",
    "reason": "is:unread race condition caused silent labelling failures",
    "confidence": 0.90,
    "risk": "medium",
    "provenance": "session:abc123"
  }
]
```

**Proposal types:**

| Target | Actions | Hermes API |
|--------|---------|------------|
| `memory` | add, replace, remove | `memory(action=...)` |
| `user` | add, replace, remove | `memory(target="user", action=...)` |
| `skill` | patch, edit, create | `skill_manage(action=...)` |

### Stage 3 — GC COLLECT (Synaptic Downscaling)

**Goal:** Reduce noise deterministically. Identify stale and duplicate entries without an LLM. Emit quality metrics.

Stage 3 is deterministic by default. It does not require an LLM and does not auto-delete live memory. It builds a metadata index, discovers roots, marks liveness, proposes manual-review archives/removals for stale or duplicate entries, and emits quality metrics in the artifact manifest.

**Root discovery:**
- User profile entries → hard roots (always live)
- Pinned memory entries (`[pinned]` prefix) → hard roots
- Skill names from `skill_context_block()` → soft roots
- Recent episode texts → soft roots

**Liveness marking (6 rules, in order):**
1. Pinned entry → `LIVE`
2. User entry → `LIVE`
3. Hard root overlap (Jaccard ≥ 0.3) → `LIVE`
4. Soft root overlap (Jaccard ≥ 0.2) → `WEAK_LIVE`
5. Near-duplicate of a longer entry (Jaccard ≥ 0.5) → `DUPLICATE`
6. Otherwise → `UNKNOWN`

**Generational metadata (metadata index, not memory):**
- `EPHEMERAL` → new entries never seen before
- `YOUNG` → seen 1–2 times
- `SURVIVOR` → seen 3+ times or referenced 2+ times
- `TENURED` → seen 5+ times
- `PINNED` → explicitly pinned, never auto-removed

**Collection actions (all require manual review):**
- `gc-compact-NNN` — replace shorter duplicate with longer canonical entry (safer than remove)
- `gc-dup-NNN` — remove near-duplicate entries not covered by compaction
- Confidence always < `auto_apply_threshold` (0.9) — GC proposals never auto-apply

**Safety guarantees:**
- `LIVE` entries never receive proposals
- `UNKNOWN` entries never receive proposals
- User entries never receive removal proposals
- Pinned entries never receive proposals
- `run` never mutates live state

**Quality metrics** (written to `manifest.json` and `report.md`):
- `total_entries`, `live_entries`, `weak_live_entries`, `duplicate_entries`, `unknown_entries`
- `young_entries`, `tenured_entries`, `pinned_entries`
- `tombstone_count`, `dirty_card_count`, `proposals_created`

**Additional primitives:**
- **Tombstones** — removed entries are tombstoned to prevent resurrection on future cycles
- **Write barriers / dirty cards** — successful mutations are recorded for collection pressure analysis
- **Safe-points** — snapshot hashes in the manifest prevent stale proposals from applying after memory has changed

**Output:** Added to `proposals.jsonl` as compaction/removal proposals with `liveness=DUPLICATE` annotation.

### Stage 4 — SYNTHESIZE (REM / Associative Memory)

**Goal:** Connect dots. Surface patterns. Propose novel insights.

**Process (second LLM pass, higher temperature):**
- Cross-reference episodes across sessions
- Identify recurring themes: "User corrects greeting time every week" → systemic issue
- Surface non-obvious connections: "Three separate email failures all trace to is:unread queries" → pattern
- Generate 1-3 "dream insights" — suggestions, not facts

**Output:** Added to `report.md` under "Patterns & Insights" section. Not committed to memory — surfaced for human review.

### Stage 5 — REPORT (Wake / Dream Journal)

**Goal:** Deliver findings and update state.

**Outputs:**
1. **Dream report** — written to artifact `report.md`
2. **Telegram summary** — concise digest of proposals + insights (delivered if configured)
3. **Obsidian journal** — appended to `~/Documents/ObsidianVault/Dream/DREAMS.md`
4. **Morning brief hook** — proposals flagged as "high confidence + low risk" are injected into the existing morning brief for next-day review
5. **State update** — `last_dream_at` timestamp, `episode_count`, `proposal_count`

## 5. Safety Model

### The Artifact Gate

No proposal touches live state during the dream cycle. The flow is:

```
Dream cycle → STAGE proposals (artifact) → REPORT → [manual or auto review] → APPLY → live state
```

### Apply Modes

| Mode | Behaviour | Use case |
|------|-----------|----------|
| **Manual** (default) | Proposals staged. User reviews via `dream review`, approves/rejects, then `dream apply`. | Production, trust-building |
| **Auto (high-confidence only)** | Proposals with confidence ≥ 0.9 AND risk = "low" auto-apply. Everything else staged. | After trust is established |
| **Dry-run** | No writes at all. Report only. | Testing, first runs |

### Backups

Before any apply:
- `memory()` and `skill_manage()` are native APIs — they don't support pre-write snapshots
- Dream maintains its own backup: before apply, it snapshots the **current memory and skill state** to `artifact/backup/`
- Revert restores from backup snapshot

### Guard Rails

- Never propose changes to `SOUL.md` (persona) without explicit `--allow-soul` flag
- Never propose skill deletions — only patches and creates
- Memory removals require confidence ≥ 0.85 **and** provenance; archival replaces (`[ARCHIVED]` prefix) require confidence ≥ 0.75
- Maximum 5 proposals per cycle (prevents runaway mutations)
- Proposals that reference sessions older than 7 days are downgraded to "suggestion" (no apply)

## 6. Plugin Structure

```
zellandine/
├── plugin.yaml              # Hermes plugin manifest
├── README.md                # Community docs
├── config.example.yaml      # Annotated config template
├── docs/
│   └── architecture.md      # This document
├── pyproject.toml           # Python package config
├── src/
│   └── zellandine/
│       ├── __init__.py
│       ├── cli.py           # `zellandine run|review|apply|revert|status|install-cron|digest|doctor|init`
│       ├── collect.py       # Stage 1: session + cron data gathering
│       ├── consolidate.py   # Stage 2: episode → proposal extraction + validation/guards
│       ├── memory_gc.py     # Stage 3: GC mark/sweep/compact collector (orchestrator)
│       ├── roots.py         # Stage 3: root discovery (user/pinned/skills/episodes)
│       ├── mark.py          # Stage 3: liveness marking (LIVE/WEAK_LIVE/DUPLICATE/UNKNOWN)
│       ├── liveness.py      # Stage 3: Generation/Liveness enums + header primitives
│       ├── index.py         # Stage 3: metadata sidecar (generations/tombstones/dirty cards)
│       ├── prune.py         # Legacy importance-scoring utilities (not wired into the cycle)
│       ├── synthesize.py    # Stage 4: REM pattern detection
│       ├── report.py        # Stage 5: report + Telegram digest (incl. GC metrics)
│       ├── artifact.py      # Artifact read/write/validate + safe-point hashes
│       ├── apply.py         # Apply/revert with safe-point drift detection
│       ├── hermes_api.py    # Thin wrapper: calls memory(), skill_manage(), session_search()
│       ├── providers.py     # LLM provider abstraction (offline-marker, openai-compatible)
│       └── state.py         # Dream state persistence (timestamps, counters)
├── scripts/
│   └── dream_cycle.sh       # Cron entry point (script-only, no agent tokens)
├── templates/
│   ├── consolidation_prompt.txt   # Stage 2 LLM prompt
│   └── synthesis_prompt.txt       # Stage 4 LLM prompt
└── tests/
    └── test_zellandine.py   # Scoring, artifact, provider, state, report coverage
```

> **Planned, not yet present:** `SKILL.md` (conversational skill entry point, referenced in §9) and an `examples/quickstart/` offline fixture.

## 7. Configuration

```yaml
# ~/.hermes/zellandine/config.yaml
schedule: "0 2 * * *"          # Nightly at 02:00 local
depth: "full"                   # "light" (collect+consolidate only) | "full" (all 5 stages)
apply_mode: "manual"            # "manual" | "auto-high-confidence" | "dry-run"
max_proposals: 5
min_confidence: 0.7             # Minimum to stage a proposal
auto_apply_threshold: 0.9       # Minimum for auto-apply (if mode=auto)
session_lookback: 14            # Sessions to scan
deliver: "telegram"             # "telegram" | "local" | "none"
time_budget_s: 300              # skip REM synthesis if consolidation ran long
obsidian_vault: "~/Documents/ObsidianVault"
obsidian_enabled: true
allow_soul_changes: false

# LLM provider for the consolidate/synthesize stages. "offline" = $0 marker scan.
llm:
  provider: "offline"           # offline | openrouter | zai | zai-coding | glm | groq | openai-compatible
  base_url: ""
  api_key_env: ""               # e.g. OPENROUTER_API_KEY / GLM_API_KEY
  model: ""
  temperature: 0.3
  max_tokens: 4096
  timeout: 45

forgetting:
  enabled: true
  half_life_days: 180           # Recency decay
  archive_threshold: 0.1        # Score below this → archive proposal
  min_age_days: 90
model: null                     # null = use current Hermes model
```

> The canonical, commented config lives in [`config.example.yaml`](../config.example.yaml); `zellandine init` writes an equivalent file.

## 8. Unique Value Proposition (vs existing repos)

| Feature | Zellandine | Pluton | hermes-dreaming | Auto-Dream | ScallopBot | REM-Sleep |
|---------|:------------:|:------:|:---------------:|:----------:|:----------:|:---------:|
| Uses native `memory()` API | ✅ | ❌ (flat file) | ❌ (flat file) | ❌ | ❌ | ❌ |
| Uses native `skill_manage()` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Uses `session_search()` | ✅ | ❌ | ✅ (SQLite) | ❌ | ❌ | ❌ |
| NREM + REM stages | ✅ | ❌ | ❌ | ✅ | ✅ | ✅ |
| Forgetting curve | ✅ | ❌ | ❌ | ✅ | ✅ | ✅ (manual) |
| Telegram delivery | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Obsidian journal | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Safety gates (review/apply) | ✅ | ❌ | ✅ | ❌ | ❌ | ✅ |
| Skill evolution | ✅ | ❌ | ✅ | ❌ | ❌ | ❌ |
| Cron-native | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| Zero-vector-DB | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ |

**The key differentiator:** Every other plugin creates a *parallel memory store*. Zellandine operates on Hermes' *actual* memory and skill APIs — no second source of truth, no sync issues, no format mismatch.

## 9. API Surface (for community contribution)

### CLI Commands

```bash
# Run a dream cycle (manual or triggered by cron)
zellandine run [--depth full|light] [--dry-run]

# Review staged proposals
zellandine review [--latest | <artifact-id>]

# Apply approved proposals
zellandine apply <artifact-id> [--auto] [--dry-run]

# Revert an applied artifact
zellandine revert <artifact-id>

# Show status
zellandine status

# Install/update nightly cron
zellandine install-cron [--schedule "0 2 * * *"]

# Render digests
zellandine digest <artifact-id> [--weekly]
```

### Hermes Skill (SKILL.md)

The bundled skill lets the user trigger a dream cycle conversationally:

```
User: "Dream on today's sessions"
Agent: loads `zellandine` skill → runs consolidation → presents proposals → asks to apply
```

### Cron Integration

```bash
# Script-only nightly cycle (no agent tokens spent on orchestration)
zellandine install-cron --schedule "0 2 * * *"
# Creates a Hermes cron job with no_agent=true, script=dream_cycle.sh
```

## 10. Implementation Phases

### Phase 1 — MVP (Week 1-2)
- [ ] Plugin scaffold (`plugin.yaml`, `__init__.py`)
- [ ] Stage 1: `collect.py` — session_search + cron output reader
- [ ] Stage 2: `consolidate.py` — single-pass LLM extraction → proposals
- [ ] Stage 5: `report.py` — artifact write + Telegram digest
- [ ] `hermes_api.py` — wrapper around memory() + skill_manage()
- [ ] `cli.py` — run, review, apply, status
- [ ] Offline test fixture
- [ ] Safety: dry-run mode, backup snapshots, revert

### Phase 2 — Intelligence (Week 3-4)
- [ ] Stage 3: GC mark/sweep/compact collector (`memory_gc.py` + `roots.py`/`mark.py`/`index.py`)
- [ ] Stage 4: `synthesize.py` — REM pattern detection
- [ ] Auto-apply mode (high-confidence threshold gating)
- [ ] Obsidian journal integration

### Phase 3 — Polish & Community (Week 5-6)
- [ ] Config system (`config.yaml`)
- [ ] `install-cron` command
- [ ] Quickstart demo + video
- [ ] README with comparison table
- [ ] Submit to Hermes plugin registry
- [ ] Blog post / community announcement

## 11. Cost Estimate

| Operation | Calls/cycle | Tokens | Est. Cost |
|-----------|:-----------:|:------:|:---------:|
| Session collection | 1-3 (session_search) | ~2K | $0.001 |
| Consolidation (Stage 2) | 1 LLM call | ~8K | $0.01 |
| Pruning (Stage 3) | 0 (deterministic) | 0 | $0 |
| Synthesis (Stage 4) | 1 LLM call | ~6K | $0.008 |
| Report + delivery | 1 LLM call | ~2K | $0.003 |
| **Total per nightly cycle** | ~4-5 | ~18K | **~$0.02** |

Annual cost: ~$7.30. Cheaper than a cup of coffee per month.

## 12. License

MIT — same as Hermes Agent. Community-owned, community-improved.
