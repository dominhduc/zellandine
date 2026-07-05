"""Tests for provenance tracking in the index."""
from zellandine.index import (
    empty_index,
    query_provenance,
    refresh_index_from_entries,
)
from zellandine.liveness import stable_entry_hash


class TestProvenance:
    def test_new_entry_has_empty_provenance(self):
        idx = empty_index()
        idx = refresh_index_from_entries(
            idx, {"memory": ["Test entry about Bloomberg lock-in"]},
        )
        h = stable_entry_hash("memory", "Test entry about Bloomberg lock-in")
        entry = idx["entries"][h]
        assert entry["notes"]["source_proposal_ids"] == []
        assert entry["notes"]["source_dream_cycle"] is None

    def test_query_returns_none_for_unknown(self):
        idx = empty_index()
        result = query_provenance(idx, entry_text="nonexistent", target="memory")
        assert result is None

    def test_query_returns_entry_for_known(self):
        idx = empty_index()
        text = "Always check timezone before greeting"
        idx = refresh_index_from_entries(idx, {"memory": [text]})
        result = query_provenance(idx, entry_text=text, target="memory")
        assert result is not None
        assert result["target"] == "memory"
        assert result["source_proposal_ids"] == []

    def test_resight_preserves_provenance(self):
        idx = empty_index()
        text = "User prefers Vietnamese for daily notes"
        idx = refresh_index_from_entries(idx, {"memory": [text]})
        h = stable_entry_hash("memory", text)
        # Simulate apply having recorded provenance
        idx["entries"][h]["notes"]["source_proposal_ids"] = ["dream-001"]
        idx["entries"][h]["notes"]["source_dream_cycle"] = "dream-20260705"
        # A subsequent sight must not wipe it
        idx = refresh_index_from_entries(idx, {"memory": [text]})
        notes = idx["entries"][h]["notes"]
        assert notes["source_proposal_ids"] == ["dream-001"]
        assert notes["source_dream_cycle"] == "dream-20260705"

    def test_record_dirty_card_backfills_provenance(self):
        from zellandine.apply import _record_dirty_card

        idx = empty_index()
        text = "User prefers replace over add"
        idx = refresh_index_from_entries(idx, {"memory": [text]})
        proposal = {
            "id": "dream-042",
            "target": "memory",
            "action": "add",
            "content": text,
        }
        _record_dirty_card(idx, proposal, artifact_id="dream-20260705-abc")
        result = query_provenance(idx, entry_text=text, target="memory")
        assert result["source_proposal_ids"] == ["dream-042"]
        assert result["source_dream_cycle"] == "dream-20260705-abc"
