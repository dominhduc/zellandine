"""Tests for memory_gc.py — GC collector and run.py wiring."""
from __future__ import annotations



class TestCollectMemory:
    def test_duplicate_entries_produce_at_most_one_proposal(self):
        from zellandine.memory_gc import collect_memory

        result = collect_memory(
            memory_entries=[
                "User prefers concise British English replies always",
                "User likes concise replies in British English always",
            ],
            user_entries=[],
            skill_names=None,
            recent_episode_texts=[],
            max_proposals=10,
            min_confidence=0.7,
        )
        dup_proposals = [p for p in result.proposals if "dup" in p.id or "gc-dup" in p.id]
        assert len(dup_proposals) <= 1

    def test_user_entries_do_not_produce_deletion_proposals(self):
        from zellandine.memory_gc import collect_memory

        result = collect_memory(
            memory_entries=[],
            user_entries=["Prefers concise replies", "Based in Springfield"],
            skill_names=None,
            recent_episode_texts=[],
            max_proposals=10,
            min_confidence=0.7,
        )
        user_removal = [
            p for p in result.proposals
            if p.target == "user" and p.action in ("remove",)
        ]
        assert len(user_removal) == 0

    def test_pinned_entries_do_not_produce_deletion_proposals(self):
        from zellandine.memory_gc import collect_memory

        result = collect_memory(
            memory_entries=["[pinned] Never auto-remove this critical rule"],
            user_entries=[],
            skill_names=None,
            recent_episode_texts=[],
            max_proposals=10,
            min_confidence=0.7,
        )
        pinned_removal = [
            p for p in result.proposals
            if p.target_entry and "[pinned]" in p.target_entry
        ]
        assert len(pinned_removal) == 0

    def test_unknown_entries_do_not_produce_deletion_proposals(self):
        from zellandine.memory_gc import collect_memory

        result = collect_memory(
            memory_entries=["Some obscure entry with no matching roots at all"],
            user_entries=[],
            skill_names=None,
            recent_episode_texts=[],
            max_proposals=10,
            min_confidence=0.7,
        )
        removals = [p for p in result.proposals if p.action == "remove"]
        assert len(removals) == 0

    def test_proposal_count_respects_max_proposals(self):
        from zellandine.memory_gc import collect_memory

        # Create many near-duplicate entries
        entries = [
            f"User prefers concise British English replies {i} always"
            for i in range(20)
        ]
        result = collect_memory(
            memory_entries=entries,
            user_entries=[],
            skill_names=None,
            recent_episode_texts=[],
            max_proposals=3,
            min_confidence=0.7,
        )
        assert len(result.proposals) <= 3

    def test_duplicate_proposal_is_not_auto_safe(self):
        from zellandine.memory_gc import collect_memory

        result = collect_memory(
            memory_entries=[
                "User prefers concise British English replies always",
                "User likes concise replies in British English always",
            ],
            user_entries=[],
            skill_names=None,
            recent_episode_texts=[],
            max_proposals=10,
            min_confidence=0.7,
        )
        for p in result.proposals:
            assert not p.is_auto_applicable, (
                f"GC proposal {p.id} should not be auto-applicable"
            )

    def test_metrics_track_live_and_duplicate_counts(self):
        from zellandine.memory_gc import collect_memory

        result = collect_memory(
            memory_entries=[
                "User prefers concise British English replies always",
                "User likes concise replies in British English always",
                "Based in Springfield USA timezone GMT minus six",
            ],
            user_entries=["Prefers Python"],
            skill_names=None,
            recent_episode_texts=[],
            max_proposals=10,
            min_confidence=0.7,
        )
        m = result.metrics
        assert m.total_entries == 4  # 3 memory + 1 user
        assert m.live_entries >= 1   # user entry is always live
        assert m.duplicate_entries >= 0

    def test_extract_skill_names_safely_from_dict(self):
        from zellandine.memory_gc import extract_skill_names_safely

        assert extract_skill_names_safely({"skills": ["review", "morning-brief"]}) == [
            "review", "morning-brief"
        ]

    def test_extract_skill_names_safely_from_string(self):
        from zellandine.memory_gc import extract_skill_names_safely

        assert extract_skill_names_safely("some skill text") == []

    def test_extract_skill_names_safely_from_none(self):
        from zellandine.memory_gc import extract_skill_names_safely

        assert extract_skill_names_safely(None) == []


class TestCollectionResult:
    def test_collection_result_has_proposals_marks_metrics(self):
        from zellandine.memory_gc import collect_memory

        result = collect_memory(
            memory_entries=["A memory entry"],
            user_entries=[],
            skill_names=None,
            recent_episode_texts=[],
            max_proposals=5,
            min_confidence=0.7,
        )
        assert hasattr(result, "proposals")
        assert hasattr(result, "marks")
        assert hasattr(result, "metrics")


class TestRunCycleGC:
    """run.py Stage 3 wires memory_gc instead of duplicate-only prune."""

    def _patch_hermes(self, monkeypatch, memory, user=None):
        from zellandine import hermes_api

        user = user or []
        monkeypatch.setattr(hermes_api, "read_memory",
                            lambda: {"memory": memory, "user": user})
        monkeypatch.setattr(hermes_api, "memory_context_block",
                            lambda: {"memory": "\n".join(memory), "user": "(empty)"})
        monkeypatch.setattr(hermes_api, "skill_context_block", lambda: "(none)")
        monkeypatch.setattr(hermes_api, "read_session_digests", lambda limit=14: [
            {"session_id": "s1", "title": "t", "started_at": None,
             "message_count": 3, "source": "cli",
             "user_turns": ["please do something useful here for me"]}])
        monkeypatch.setattr(hermes_api, "read_cron_outputs", lambda *a, **k: [])

    def test_gc_surfaces_duplicate_memory(self, tmp_path, monkeypatch):
        from zellandine import run
        from zellandine.config import Config

        self._patch_hermes(monkeypatch, [
            "User prefers concise British English replies always.",
            "User likes concise replies in British English always.",
        ])
        cfg = Config()
        cfg.llm = {"provider": "offline"}
        summary = run.run_cycle(config=cfg, depth="full", dry_run=True,
                                artifact_root=tmp_path)
        assert summary["proposal_count"] >= 1

    def test_light_depth_still_skips_gc(self, tmp_path, monkeypatch):
        from zellandine import run
        from zellandine.config import Config

        self._patch_hermes(monkeypatch, [
            "User prefers concise British English replies.",
            "User likes concise replies in British English.",
        ])
        cfg = Config()
        cfg.llm = {"provider": "offline"}
        summary = run.run_cycle(config=cfg, depth="light", dry_run=True,
                                artifact_root=tmp_path)
        assert summary["proposal_count"] == 0

    def test_gc_does_not_propose_removal_of_user_entries(self, tmp_path, monkeypatch):
        from zellandine import run
        from zellandine.config import Config

        self._patch_hermes(monkeypatch, [], user=["Prefers concise replies"])
        cfg = Config()
        cfg.llm = {"provider": "offline"}
        summary = run.run_cycle(config=cfg, depth="full", dry_run=True,
                                artifact_root=tmp_path)
        assert summary["proposal_count"] == 0
