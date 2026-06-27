"""Tests for index.py — metadata sidecar."""
from __future__ import annotations




class TestLoadIndex:
    def test_missing_file_returns_empty_index(self, tmp_path):
        from zellandine.index import load_index

        idx = load_index(tmp_path / "nonexistent.json")
        assert idx["schema_version"] == 1
        assert idx["entries"] == {}
        assert idx["tombstones"] == []
        assert idx["dirty_cards"] == []

    def test_corrupt_json_returns_empty_index(self, tmp_path):
        from zellandine.index import load_index

        bad = tmp_path / "index.json"
        bad.write_text("{not valid json", encoding="utf-8")
        idx = load_index(bad)
        assert idx["entries"] == {}

    def test_valid_index_loaded(self, tmp_path):
        from zellandine.index import load_index, save_index, empty_index

        idx = empty_index()
        idx["entries"]["sha256:abc"] = {"entry_hash": "sha256:abc", "target": "memory"}
        path = tmp_path / "index.json"
        save_index(idx, path)

        loaded = load_index(path)
        assert "sha256:abc" in loaded["entries"]


class TestSaveIndex:
    def test_saved_index_can_be_loaded_again(self, tmp_path):
        from zellandine.index import load_index, save_index, empty_index

        idx = empty_index()
        idx["entries"]["sha256:xyz"] = {"entry_hash": "sha256:xyz", "target": "user"}
        path = tmp_path / "index.json"
        save_index(idx, path)

        loaded = load_index(path)
        assert loaded["entries"]["sha256:xyz"]["target"] == "user"

    def test_save_creates_parent_dirs(self, tmp_path):
        from zellandine.index import save_index, empty_index

        path = tmp_path / "deep" / "dir" / "index.json"
        save_index(empty_index(), path)
        assert path.exists()


class TestRefreshIndex:
    def test_refresh_creates_headers_for_memory_entries(self, tmp_path):
        from zellandine.index import empty_index, refresh_index_from_entries

        idx = empty_index()
        entries = {"memory": ["User likes Python", "Based in Springfield"], "user": []}
        idx = refresh_index_from_entries(idx, entries)
        assert len(idx["entries"]) == 2

    def test_refresh_creates_headers_for_user_entries(self, tmp_path):
        from zellandine.index import empty_index, refresh_index_from_entries

        idx = empty_index()
        entries = {"memory": [], "user": ["Prefers concise replies"]}
        idx = refresh_index_from_entries(idx, entries)
        assert len(idx["entries"]) == 1
        entry = list(idx["entries"].values())[0]
        assert entry["target"] == "user"

    def test_refresh_preserves_created_at_for_existing_hash(self):
        from zellandine.index import empty_index, refresh_index_from_entries
        from zellandine.liveness import stable_entry_hash

        idx = empty_index()
        entries = {"memory": ["User likes Python"], "user": []}
        idx = refresh_index_from_entries(idx, entries, now="2026-01-01T00:00:00+00:00")

        h = stable_entry_hash("memory", "User likes Python")
        original_created = idx["entries"][h]["created_at"]

        # Second refresh with different time should preserve created_at
        idx = refresh_index_from_entries(idx, entries, now="2026-06-01T00:00:00+00:00")
        assert idx["entries"][h]["created_at"] == original_created

    def test_refresh_updates_last_seen_at(self):
        from zellandine.index import empty_index, refresh_index_from_entries
        from zellandine.liveness import stable_entry_hash

        idx = empty_index()
        entries = {"memory": ["User likes Python"], "user": []}
        idx = refresh_index_from_entries(idx, entries, now="2026-01-01T00:00:00+00:00")
        idx = refresh_index_from_entries(idx, entries, now="2026-06-01T00:00:00+00:00")

        h = stable_entry_hash("memory", "User likes Python")
        assert idx["entries"][h]["last_seen_at"] == "2026-06-01T00:00:00+00:00"

    def test_pinned_text_becomes_pinned_generation(self):
        from zellandine.index import empty_index, refresh_index_from_entries
        from zellandine.liveness import stable_entry_hash, Generation

        idx = empty_index()
        entries = {"memory": ["[pinned] Never auto-remove this fact"], "user": []}
        idx = refresh_index_from_entries(idx, entries)

        h = stable_entry_hash("memory", "[pinned] Never auto-remove this fact")
        assert idx["entries"][h]["generation"] == Generation.PINNED.value

    def test_new_unpinned_entry_starts_as_young(self):
        from zellandine.index import empty_index, refresh_index_from_entries
        from zellandine.liveness import stable_entry_hash, Generation

        idx = empty_index()
        entries = {"memory": ["User prefers Python"], "user": []}
        idx = refresh_index_from_entries(idx, entries)

        h = stable_entry_hash("memory", "User prefers Python")
        assert idx["entries"][h]["generation"] == Generation.YOUNG.value

    def test_snippet_stored_in_notes(self):
        from zellandine.index import empty_index, refresh_index_from_entries
        from zellandine.liveness import stable_entry_hash

        idx = empty_index()
        long_entry = "A" * 200
        entries = {"memory": [long_entry], "user": []}
        idx = refresh_index_from_entries(idx, entries)

        h = stable_entry_hash("memory", long_entry)
        snippet = idx["entries"][h]["notes"]["snippet"]
        assert len(snippet) <= 120


class TestEmptyIndex:
    def test_empty_index_schema(self):
        from zellandine.index import empty_index

        idx = empty_index()
        assert idx["schema_version"] == 1
        assert "updated_at" in idx
        assert idx["entries"] == {}
        assert idx["tombstones"] == []
        assert idx["dirty_cards"] == []
