"""Tests for Phase 5 — compaction proposals."""
from __future__ import annotations



class TestProposeCompactions:
    def test_compaction_replaces_shorter_with_longer_entry(self):
        from zellandine.memory_gc import propose_compactions

        long_entry = "User prefers concise British English replies in all contexts"
        short_entry = "User prefers concise British English"
        proposals = propose_compactions([long_entry, short_entry])

        assert len(proposals) >= 1
        compact = proposals[0]
        assert compact.action == "replace"
        assert compact.content == long_entry
        assert short_entry[:80] in (compact.target_entry or "")

    def test_pinned_entries_are_not_compaction_targets(self):
        from zellandine.memory_gc import propose_compactions

        pinned = "[pinned] Never auto-remove this critical rule ever"
        similar = "Never auto-remove this critical rule ever at all"
        proposals = propose_compactions([pinned, similar])

        # The pinned entry must not be the target_entry of any compaction
        for p in proposals:
            assert not (p.target_entry and "[pinned]" in p.target_entry)

    def test_same_target_does_not_appear_twice(self):
        from zellandine.memory_gc import propose_compactions

        entries = [
            "User prefers concise British English replies always",
            "User likes concise replies in British English always here",
            "User enjoys concise British English quite a lot",
        ]
        proposals = propose_compactions(entries)
        targets = [p.target_entry for p in proposals if p.target_entry]
        # No target entry should appear more than once
        assert len(targets) == len(set(targets))

    def test_max_proposal_limit_respected(self):
        from zellandine.memory_gc import propose_compactions

        entries = [f"User prefers concise English replies {i} always" for i in range(10)]
        proposals = propose_compactions(entries, max_proposals=2)
        assert len(proposals) <= 2

    def test_non_overlapping_entries_produce_no_compaction(self):
        from zellandine.memory_gc import propose_compactions

        entries = ["Likes cats.", "Works at Initech company.", "Based in Springfield USA."]
        proposals = propose_compactions(entries)
        assert proposals == []

    def test_compaction_proposal_is_not_auto_safe(self):
        from zellandine.memory_gc import propose_compactions

        long_entry = "User prefers concise British English replies in all contexts"
        short_entry = "User prefers concise British English"
        proposals = propose_compactions([long_entry, short_entry])

        for p in proposals:
            assert not p.is_auto_applicable

    def test_compaction_id_format(self):
        from zellandine.memory_gc import propose_compactions

        long_entry = "User prefers concise British English replies in all contexts"
        short_entry = "User prefers concise British English"
        proposals = propose_compactions([long_entry, short_entry])

        for p in proposals:
            assert p.id.startswith("gc-compact-")


class TestCollectMemoryWithCompaction:
    """collect_memory combines sweep and compaction proposals."""

    def test_collect_memory_includes_compaction_proposals(self):
        from zellandine.memory_gc import collect_memory

        long_entry = "User prefers concise British English replies in all contexts"
        short_entry = "User prefers concise British English"
        result = collect_memory(
            memory_entries=[long_entry, short_entry],
            user_entries=[],
            skill_names=None,
            recent_episode_texts=[],
            max_proposals=10,
            min_confidence=0.7,
        )
        compact_proposals = [p for p in result.proposals if "compact" in p.id]
        assert len(compact_proposals) >= 1

    def test_max_proposals_cap_still_holds(self):
        from zellandine.memory_gc import collect_memory

        entries = [
            f"User prefers concise British English replies {i} always" for i in range(10)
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

    def test_no_duplicate_targets_across_proposals(self):
        from zellandine.memory_gc import collect_memory

        long_entry = "User prefers concise British English replies in all contexts"
        short_entry = "User prefers concise British English"
        result = collect_memory(
            memory_entries=[long_entry, short_entry],
            user_entries=[],
            skill_names=None,
            recent_episode_texts=[],
            max_proposals=10,
            min_confidence=0.7,
        )
        targets = [p.target_entry for p in result.proposals if p.target_entry]
        assert len(targets) == len(set(targets))
