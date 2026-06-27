"""Tests for Phase 6 — generational memory metadata."""
from __future__ import annotations



class TestUpdateGenerations:
    def _make_entry(self, generation, seen_count=1, pinned=False, target="memory"):
        from zellandine.liveness import stable_entry_hash

        text = f"test entry {generation} {seen_count}"
        h = stable_entry_hash(target, text)
        return h, {
            "entry_hash": h,
            "target": target,
            "generation": generation,
            "pinned": pinned,
            "notes": {"seen_count": seen_count},
            "created_at": "2026-01-01T00:00:00+00:00",
            "last_seen_at": "2026-01-01T00:00:00+00:00",
        }

    def test_first_sight_entry_becomes_young(self):
        from zellandine.index import empty_index, update_generations
        from zellandine.liveness import Generation

        idx = empty_index()
        h, entry = self._make_entry(Generation.YOUNG.value, seen_count=1)
        idx["entries"][h] = entry
        idx = update_generations(idx)
        assert idx["entries"][h]["generation"] == Generation.YOUNG.value

    def test_pinned_entry_remains_pinned(self):
        from zellandine.index import empty_index, update_generations
        from zellandine.liveness import Generation

        idx = empty_index()
        h, entry = self._make_entry(Generation.PINNED.value, seen_count=10, pinned=True)
        idx["entries"][h] = entry
        idx = update_generations(idx)
        assert idx["entries"][h]["generation"] == Generation.PINNED.value

    def test_young_entry_with_seen_count_2_becomes_survivor(self):
        from zellandine.index import empty_index, update_generations
        from zellandine.liveness import Generation

        idx = empty_index()
        h, entry = self._make_entry(Generation.YOUNG.value, seen_count=2)
        idx["entries"][h] = entry
        idx = update_generations(idx)
        assert idx["entries"][h]["generation"] == Generation.SURVIVOR.value

    def test_survivor_with_seen_count_3_becomes_tenured(self):
        from zellandine.index import empty_index, update_generations
        from zellandine.liveness import Generation

        idx = empty_index()
        h, entry = self._make_entry(Generation.SURVIVOR.value, seen_count=3)
        idx["entries"][h] = entry
        idx = update_generations(idx)
        assert idx["entries"][h]["generation"] == Generation.TENURED.value

    def test_tenured_entry_never_proposed_for_automatic_removal(self):
        from zellandine.memory_gc import collect_memory
        from zellandine.index import empty_index, refresh_index_from_entries
        from zellandine.liveness import stable_entry_hash, Generation

        tenured_entry = "User prefers concise replies"
        idx = empty_index()
        idx = refresh_index_from_entries(idx, {"memory": [tenured_entry], "user": []})
        h = stable_entry_hash("memory", tenured_entry)
        idx["entries"][h]["generation"] = Generation.TENURED.value
        idx["entries"][h]["notes"]["seen_count"] = 10

        result = collect_memory(
            memory_entries=[tenured_entry],
            user_entries=[],
            skill_names=None,
            recent_episode_texts=[],
            max_proposals=10,
            min_confidence=0.7,
            index=idx,
        )
        # Tenured entries must not be removed/archived automatically
        removals = [
            p for p in result.proposals
            if p.action in ("remove",) and p.target_entry and tenured_entry[:80] in p.target_entry
        ]
        assert len(removals) == 0

    def test_seen_count_increments_on_update(self):
        from zellandine.index import empty_index, update_generations
        from zellandine.liveness import Generation

        idx = empty_index()
        h, entry = self._make_entry(Generation.YOUNG.value, seen_count=1)
        idx["entries"][h] = entry
        idx = update_generations(idx)
        assert idx["entries"][h]["notes"]["seen_count"] == 2


class TestDryRunIndexNotSaved:
    def test_dry_run_does_not_save_index(self, tmp_path, monkeypatch):
        from zellandine import run, hermes_api
        from zellandine.config import Config
        from zellandine import index as idx_module

        monkeypatch.setattr(hermes_api, "read_memory",
                            lambda: {"memory": ["A test memory fact"], "user": []})
        monkeypatch.setattr(hermes_api, "memory_context_block",
                            lambda: {"memory": "A test memory fact", "user": "(empty)"})
        monkeypatch.setattr(hermes_api, "skill_context_block", lambda: "(none)")
        monkeypatch.setattr(hermes_api, "read_session_digests", lambda limit=14: [
            {"session_id": "s1", "title": "t", "started_at": None,
             "message_count": 3, "source": "cli",
             "user_turns": ["please do something"]}])
        monkeypatch.setattr(hermes_api, "read_cron_outputs", lambda *a, **k: [])

        save_calls = []

        def mock_save(idx, path=None):
            save_calls.append(path)

        monkeypatch.setattr(idx_module, "save_index", mock_save)

        cfg = Config()
        cfg.llm = {"provider": "offline"}
        run.run_cycle(config=cfg, depth="full", dry_run=True, artifact_root=tmp_path)

        assert len(save_calls) == 0, "save_index must not be called during dry-run"

    def test_non_dry_run_saves_index(self, tmp_path, monkeypatch):
        from zellandine import run, hermes_api
        from zellandine.config import Config
        from zellandine import index as idx_module

        monkeypatch.setattr(hermes_api, "read_memory",
                            lambda: {"memory": ["A test memory fact"], "user": []})
        monkeypatch.setattr(hermes_api, "memory_context_block",
                            lambda: {"memory": "A test memory fact", "user": "(empty)"})
        monkeypatch.setattr(hermes_api, "skill_context_block", lambda: "(none)")
        monkeypatch.setattr(hermes_api, "read_session_digests", lambda limit=14: [
            {"session_id": "s1", "title": "t", "started_at": None,
             "message_count": 3, "source": "cli",
             "user_turns": ["please do something"]}])
        monkeypatch.setattr(hermes_api, "read_cron_outputs", lambda *a, **k: [])
        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(tmp_path))

        save_calls = []

        def mock_save(idx, path=None):
            save_calls.append(path)

        monkeypatch.setattr(idx_module, "save_index", mock_save)

        cfg = Config()
        cfg.llm = {"provider": "offline"}
        run.run_cycle(config=cfg, depth="full", dry_run=False, artifact_root=tmp_path)

        assert len(save_calls) >= 1, "save_index must be called on non-dry-run"
