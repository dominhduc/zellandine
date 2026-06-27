"""Tests for Phase 9 — write barriers and dirty cards."""
from __future__ import annotations



class TestAddDirtyCard:
    def test_add_dirty_card_creates_entry(self):
        from zellandine.index import empty_index, add_dirty_card

        idx = empty_index()
        idx = add_dirty_card(
            idx,
            target="memory",
            text="User prefers Python",
            proposal_id="gc-001",
            action="replace",
            reason="proposal_applied",
        )
        assert len(idx["dirty_cards"]) == 1
        card = idx["dirty_cards"][0]
        assert card["target"] == "memory"
        assert card["action"] == "replace"
        assert card["proposal_id"] == "gc-001"
        assert "entry_hash" in card
        assert "changed_at" in card

    def test_multiple_dirty_cards_accumulate(self):
        from zellandine.index import empty_index, add_dirty_card

        idx = empty_index()
        idx = add_dirty_card(idx, target="memory", text="Entry A",
                             proposal_id="p1", action="add", reason="test")
        idx = add_dirty_card(idx, target="memory", text="Entry B",
                             proposal_id="p2", action="replace", reason="test")
        assert len(idx["dirty_cards"]) == 2

    def test_dirty_card_stores_snippet_not_full_content(self):
        from zellandine.index import empty_index, add_dirty_card

        long_text = "A" * 300
        idx = empty_index()
        idx = add_dirty_card(idx, target="memory", text=long_text,
                             proposal_id="p1", action="add", reason="test")
        card = idx["dirty_cards"][0]
        # Should store hash only, not full content
        assert len(str(card.get("entry_hash", ""))) < 100


class TestConsumeDirtyCards:
    def test_consume_returns_cards(self):
        from zellandine.index import empty_index, add_dirty_card, consume_dirty_cards

        idx = empty_index()
        idx = add_dirty_card(idx, target="memory", text="Entry A",
                             proposal_id="p1", action="add", reason="test")
        cards = consume_dirty_cards(idx)
        assert len(cards) >= 1

    def test_consume_with_limit(self):
        from zellandine.index import empty_index, add_dirty_card, consume_dirty_cards

        idx = empty_index()
        for i in range(5):
            idx = add_dirty_card(idx, target="memory", text=f"Entry {i}",
                                 proposal_id=f"p{i}", action="add", reason="test")
        cards = consume_dirty_cards(idx, limit=3)
        assert len(cards) <= 3


class TestApplyWritesDirtyCards:
    def test_successful_memory_add_writes_dirty_card(self, tmp_path, monkeypatch):
        from zellandine import apply as zapply, hermes_api
        from zellandine.artifact import Manifest, write_artifact
        from zellandine.consolidate import Proposal
        from zellandine import index as idx_module

        props = [
            Proposal(id="p1", target="memory", action="add",
                     content="New memory fact", reason="test",
                     confidence=0.95, approved=True),
        ]
        m = Manifest(artifact_id="test")
        art_path = tmp_path / "test"
        write_artifact(art_path, m, props, "rep")

        monkeypatch.setattr(hermes_api, "snapshot_memory", lambda d: [])
        monkeypatch.setattr(hermes_api, "read_memory",
                            lambda: {"memory": [], "user": []})
        monkeypatch.setattr(hermes_api, "apply_memory",
                            lambda **kw: {"success": True})
        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(tmp_path))

        dirty_card_calls = []
        original_add = idx_module.add_dirty_card

        def mock_add_dirty_card(idx, **kwargs):
            dirty_card_calls.append(kwargs)
            return original_add(idx, **kwargs)

        monkeypatch.setattr(idx_module, "add_dirty_card", mock_add_dirty_card)
        monkeypatch.setattr(idx_module, "save_index", lambda idx, path=None: None)

        result = zapply.apply_artifact(art_path, auto=False)
        assert result["applied"] == 1
        assert len(dirty_card_calls) >= 1

    def test_failed_mutation_does_not_write_dirty_card(self, tmp_path, monkeypatch):
        from zellandine import apply as zapply, hermes_api
        from zellandine.artifact import Manifest, write_artifact
        from zellandine.consolidate import Proposal
        from zellandine import index as idx_module

        props = [
            Proposal(id="p1", target="memory", action="replace",
                     content="new text", reason="test",
                     confidence=0.95, approved=True, target_entry="old text"),
        ]
        m = Manifest(artifact_id="test")
        art_path = tmp_path / "test"
        write_artifact(art_path, m, props, "rep")

        monkeypatch.setattr(hermes_api, "snapshot_memory", lambda d: [])
        monkeypatch.setattr(hermes_api, "read_memory",
                            lambda: {"memory": ["old text"], "user": []})
        # Simulate failure
        monkeypatch.setattr(hermes_api, "apply_memory",
                            lambda **kw: {"success": False, "error": "no match"})
        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(tmp_path))

        dirty_card_calls = []
        original_add = idx_module.add_dirty_card

        def mock_add_dirty_card(idx, **kwargs):
            dirty_card_calls.append(kwargs)
            return original_add(idx, **kwargs)

        monkeypatch.setattr(idx_module, "add_dirty_card", mock_add_dirty_card)
        monkeypatch.setattr(idx_module, "save_index", lambda idx, path=None: None)

        result = zapply.apply_artifact(art_path, auto=False)
        assert result["applied"] == 0
        assert len(dirty_card_calls) == 0
