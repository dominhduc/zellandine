"""Tests for Phase 8 — tombstones to prevent fact resurrection."""
from __future__ import annotations

from datetime import datetime, timezone



class TestAddTombstone:
    def test_add_tombstone_creates_entry(self):
        from zellandine.index import empty_index, add_tombstone

        idx = empty_index()
        idx = add_tombstone(
            idx,
            target="memory",
            text="User prefers Python",
            proposal_id="gc-stale-001",
            reason="archived by collector",
        )
        assert len(idx["tombstones"]) == 1
        t = idx["tombstones"][0]
        assert t["target"] == "memory"
        assert "entry_hash" in t
        assert "removed_at" in t
        assert "do_not_readd_until" in t
        assert t["proposal_id"] == "gc-stale-001"

    def test_tombstone_ttl_respected(self):
        from zellandine.index import empty_index, add_tombstone, is_tombstoned

        idx = empty_index()
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        idx = add_tombstone(
            idx,
            target="memory",
            text="User prefers Python",
            proposal_id="gc-001",
            reason="archived",
            ttl_days=90,
            now=now,
        )
        # Within TTL: tombstoned
        assert is_tombstoned(idx, target="memory", text="User prefers Python",
                              now=datetime(2026, 2, 1, tzinfo=timezone.utc))
        # After TTL: not tombstoned
        assert not is_tombstoned(idx, target="memory", text="User prefers Python",
                                 now=datetime(2026, 6, 1, tzinfo=timezone.utc))


class TestIsTombstoned:
    def test_tombstoned_entry_returns_true(self):
        from zellandine.index import empty_index, add_tombstone, is_tombstoned

        idx = empty_index()
        idx = add_tombstone(idx, target="memory", text="Removed fact",
                            proposal_id="gc-001", reason="test")
        assert is_tombstoned(idx, target="memory", text="Removed fact")

    def test_untombstoned_entry_returns_false(self):
        from zellandine.index import empty_index, is_tombstoned

        idx = empty_index()
        assert not is_tombstoned(idx, target="memory", text="Not removed")

    def test_expired_tombstone_returns_false(self):
        from zellandine.index import empty_index, add_tombstone, is_tombstoned

        idx = empty_index()
        past = datetime(2020, 1, 1, tzinfo=timezone.utc)
        idx = add_tombstone(idx, target="memory", text="Old removed fact",
                            proposal_id="gc-001", reason="test", ttl_days=1, now=past)
        # Way past TTL
        assert not is_tombstoned(idx, target="memory", text="Old removed fact")

    def test_tombstone_normalizes_text(self):
        from zellandine.index import empty_index, add_tombstone, is_tombstoned

        idx = empty_index()
        idx = add_tombstone(idx, target="memory", text="User prefers Python",
                            proposal_id="gc-001", reason="test")
        # Whitespace/case variants should also match
        assert is_tombstoned(idx, target="memory", text="  User PREFERS python  ")


class TestApplyWritesTombstones:
    def test_successful_remove_writes_tombstone(self, tmp_path, monkeypatch):
        from zellandine import apply as zapply, hermes_api
        from zellandine.artifact import Manifest, write_artifact
        from zellandine.consolidate import Proposal
        from zellandine import index as idx_module

        props = [
            Proposal(id="p1", target="memory", action="remove",
                     content="", reason="test", confidence=0.95,
                     approved=True, target_entry="User prefers Python"),
        ]
        m = Manifest(artifact_id="test")
        art_path = tmp_path / "test"
        write_artifact(art_path, m, props, "rep")

        monkeypatch.setattr(hermes_api, "snapshot_memory", lambda d: [])
        monkeypatch.setattr(hermes_api, "read_memory",
                            lambda: {"memory": ["User prefers Python"], "user": []})
        monkeypatch.setattr(hermes_api, "apply_memory",
                            lambda **kw: {"success": True})
        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(tmp_path))

        tombstone_calls = []
        original_add = idx_module.add_tombstone

        def mock_add_tombstone(idx, **kwargs):
            tombstone_calls.append(kwargs)
            return original_add(idx, **kwargs)

        monkeypatch.setattr(idx_module, "add_tombstone", mock_add_tombstone)

        save_calls = []
        monkeypatch.setattr(idx_module, "save_index", lambda idx, path=None: save_calls.append(idx))

        result = zapply.apply_artifact(art_path, auto=False)
        assert result["applied"] == 1
        assert len(tombstone_calls) >= 1

    def test_successful_archive_replace_writes_tombstone(self, tmp_path, monkeypatch):
        from zellandine import apply as zapply, hermes_api
        from zellandine.artifact import Manifest, write_artifact
        from zellandine.consolidate import Proposal
        from zellandine import index as idx_module

        props = [
            Proposal(id="p1", target="memory", action="replace",
                     content="[ARCHIVED] User prefers Python", reason="test",
                     confidence=0.95, approved=True, target_entry="User prefers Python"),
        ]
        m = Manifest(artifact_id="test2")
        art_path = tmp_path / "test2"
        write_artifact(art_path, m, props, "rep")

        monkeypatch.setattr(hermes_api, "snapshot_memory", lambda d: [])
        monkeypatch.setattr(hermes_api, "read_memory",
                            lambda: {"memory": ["User prefers Python"], "user": []})
        monkeypatch.setattr(hermes_api, "apply_memory",
                            lambda **kw: {"success": True})
        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(tmp_path))

        tombstone_calls = []
        original_add = idx_module.add_tombstone

        def mock_add_tombstone(idx, **kwargs):
            tombstone_calls.append(kwargs)
            return original_add(idx, **kwargs)

        monkeypatch.setattr(idx_module, "add_tombstone", mock_add_tombstone)
        monkeypatch.setattr(idx_module, "save_index", lambda idx, path=None: None)

        result = zapply.apply_artifact(art_path, auto=False)
        assert result["applied"] == 1
        assert len(tombstone_calls) >= 1

    def test_non_destructive_replace_does_not_write_tombstone(self, tmp_path, monkeypatch):
        from zellandine import apply as zapply, hermes_api
        from zellandine.artifact import Manifest, write_artifact
        from zellandine.consolidate import Proposal
        from zellandine import index as idx_module

        props = [
            Proposal(id="p1", target="memory", action="replace",
                     content="User prefers Python and TypeScript", reason="test",
                     confidence=0.95, approved=True, target_entry="User prefers Python"),
        ]
        m = Manifest(artifact_id="test3")
        art_path = tmp_path / "test3"
        write_artifact(art_path, m, props, "rep")

        monkeypatch.setattr(hermes_api, "snapshot_memory", lambda d: [])
        monkeypatch.setattr(hermes_api, "read_memory",
                            lambda: {"memory": ["User prefers Python"], "user": []})
        monkeypatch.setattr(hermes_api, "apply_memory",
                            lambda **kw: {"success": True})
        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(tmp_path))

        tombstone_calls = []
        original_add = idx_module.add_tombstone

        def mock_add_tombstone(idx, **kwargs):
            tombstone_calls.append(kwargs)
            return original_add(idx, **kwargs)

        monkeypatch.setattr(idx_module, "add_tombstone", mock_add_tombstone)
        monkeypatch.setattr(idx_module, "save_index", lambda idx, path=None: None)

        result = zapply.apply_artifact(art_path, auto=False)
        assert result["applied"] == 1
        assert len(tombstone_calls) == 0  # no tombstone for non-archival replace


class TestTombstoneFilterInRun:
    def test_tombstoned_add_proposal_is_filtered(self):
        from zellandine.index import empty_index, add_tombstone
        from zellandine.consolidate import Proposal
        from zellandine.run import _filter_tombstoned_proposals

        idx = empty_index()
        idx = add_tombstone(idx, target="memory", text="User prefers Python",
                            proposal_id="gc-001", reason="test")

        proposals = [
            Proposal(id="p1", target="memory", action="add",
                     content="User prefers Python", reason="test", confidence=0.9),
            Proposal(id="p2", target="memory", action="add",
                     content="User likes Go as well", reason="test", confidence=0.9),
        ]
        filtered = _filter_tombstoned_proposals(proposals, idx)
        assert len(filtered) == 1
        assert filtered[0].id == "p2"

    def test_replace_proposal_not_filtered_by_tombstone(self):
        from zellandine.index import empty_index, add_tombstone
        from zellandine.consolidate import Proposal
        from zellandine.run import _filter_tombstoned_proposals

        idx = empty_index()
        idx = add_tombstone(idx, target="memory", text="Old content",
                            proposal_id="gc-001", reason="test")

        # Replace proposals target existing entries — not blocked by tombstone
        proposals = [
            Proposal(id="p1", target="memory", action="replace",
                     content="Old content updated", reason="test",
                     confidence=0.9, target_entry="Old content"),
        ]
        filtered = _filter_tombstoned_proposals(proposals, idx)
        assert len(filtered) == 1
