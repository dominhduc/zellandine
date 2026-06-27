"""Tests for Phase 7 — safe-points and partial apply statuses."""
from __future__ import annotations

from pathlib import Path



class TestSnapshotHash:
    def test_content_hash_is_deterministic(self):
        from zellandine.artifact import content_hash

        a = content_hash(["entry one", "entry two"])
        b = content_hash(["entry one", "entry two"])
        assert a == b
        assert a.startswith("sha256:")

    def test_content_hash_changes_with_content(self):
        from zellandine.artifact import content_hash

        a = content_hash(["entry one"])
        b = content_hash(["entry two"])
        assert a != b

    def test_snapshot_written_to_manifest(self, tmp_path, monkeypatch):
        from zellandine import run, hermes_api
        from zellandine.config import Config
        from zellandine.artifact import read_manifest

        memory = ["User prefers concise replies"]
        monkeypatch.setattr(hermes_api, "read_memory",
                            lambda: {"memory": memory, "user": []})
        monkeypatch.setattr(hermes_api, "memory_context_block",
                            lambda: {"memory": "\n".join(memory), "user": "(empty)"})
        monkeypatch.setattr(hermes_api, "skill_context_block", lambda: "(none)")
        monkeypatch.setattr(hermes_api, "read_session_digests", lambda limit=14: [
            {"session_id": "s1", "title": "t", "started_at": None,
             "message_count": 3, "source": "cli",
             "user_turns": ["test"]}])
        monkeypatch.setattr(hermes_api, "read_cron_outputs", lambda *a, **k: [])
        monkeypatch.setattr(hermes_api, "hermes_home", lambda: str(tmp_path))

        from zellandine import index as idx_module
        monkeypatch.setattr(idx_module, "save_index", lambda idx, path=None: None)

        cfg = Config()
        cfg.llm = {"provider": "offline"}
        summary = run.run_cycle(config=cfg, depth="full", dry_run=False,
                                artifact_root=tmp_path / "artifacts")
        art_path = Path(summary["artifact_path"])
        manifest = read_manifest(art_path)
        assert manifest.snapshot is not None
        assert "memory_hash" in manifest.snapshot
        assert "user_hash" in manifest.snapshot


class TestApplySafePoints:
    def _setup_artifact(self, tmp_path, memory, proposals_data):
        from zellandine.artifact import Manifest, write_artifact
        from zellandine.consolidate import Proposal

        props = [
            Proposal(
                id=p["id"],
                target=p.get("target", "memory"),
                action=p.get("action", "replace"),
                content=p.get("content", "new content"),
                reason="test",
                confidence=0.95,
                approved=True,
                target_entry=p.get("target_entry"),
            )
            for p in proposals_data
        ]
        art_path = tmp_path / "dream-test"
        from zellandine.artifact import content_hash
        snapshot = {
            "memory_hash": content_hash(memory),
            "user_hash": content_hash([]),
            "created_at": "2026-01-01T00:00:00+00:00",
        }
        m = Manifest(artifact_id="dream-test", snapshot=snapshot)
        write_artifact(art_path, m, props, "report")
        return art_path

    def test_apply_detects_hash_drift(self, tmp_path, monkeypatch):
        from zellandine import apply as zapply, hermes_api

        original_memory = ["User prefers Python"]
        art_path = self._setup_artifact(tmp_path, original_memory, [
            {"id": "p1", "target_entry": "User prefers Python",
             "action": "replace", "content": "User prefers Ruby"}
        ])

        # Drift: memory changed since staging
        drifted_memory = ["User prefers JavaScript"]
        monkeypatch.setattr(hermes_api, "snapshot_memory", lambda d: [])
        monkeypatch.setattr(hermes_api, "read_memory",
                            lambda: {"memory": drifted_memory, "user": []})
        monkeypatch.setattr(hermes_api, "apply_memory",
                            lambda **kw: {"success": False, "error": "no match"})

        result = zapply.apply_artifact(art_path, auto=False)
        assert result.get("drift_detected") is True

    def test_apply_skips_stale_proposal_with_missing_target(self, tmp_path, monkeypatch):
        from zellandine import apply as zapply, hermes_api

        original_memory = ["User prefers Python"]
        art_path = self._setup_artifact(tmp_path, original_memory, [
            {"id": "p1", "target_entry": "User prefers Python",
             "action": "replace", "content": "User prefers Ruby"},
        ])

        # The target entry no longer exists in memory
        monkeypatch.setattr(hermes_api, "read_memory",
                            lambda: {"memory": ["Something completely different"], "user": []})
        monkeypatch.setattr(hermes_api, "snapshot_memory", lambda d: [])
        monkeypatch.setattr(hermes_api, "apply_memory",
                            lambda **kw: {"success": True})

        result = zapply.apply_artifact(art_path, auto=False)
        assert result.get("skipped_stale", 0) >= 1

    def test_partial_apply_status(self, tmp_path, monkeypatch):
        from zellandine import apply as zapply, hermes_api
        from zellandine.artifact import Manifest, write_artifact, read_manifest, content_hash
        from zellandine.consolidate import Proposal

        memory = ["Entry A exists", "Entry B exists"]
        snapshot = {
            "memory_hash": content_hash(memory),
            "user_hash": content_hash([]),
            "created_at": "2026-01-01T00:00:00+00:00",
        }
        props = [
            Proposal(id="p1", target="memory", action="replace",
                     content="New A", reason="test", confidence=0.95,
                     approved=True, target_entry="Entry A exists"),
            Proposal(id="p2", target="memory", action="replace",
                     content="New B", reason="test", confidence=0.95,
                     approved=True, target_entry="Entry B does not exist"),
        ]
        art_path = tmp_path / "test"
        m = Manifest(artifact_id="test", snapshot=snapshot)
        write_artifact(art_path, m, props, "rep")

        monkeypatch.setattr(hermes_api, "read_memory",
                            lambda: {"memory": memory, "user": []})
        monkeypatch.setattr(hermes_api, "snapshot_memory", lambda d: [])
        call_count = [0]

        def fake_apply_memory(**kw):
            call_count[0] += 1
            if "Entry A" in (kw.get("old_text") or ""):
                return {"success": True}
            return {"success": False, "error": "no match"}

        monkeypatch.setattr(hermes_api, "apply_memory", fake_apply_memory)

        result = zapply.apply_artifact(art_path, auto=False)
        assert result["applied"] == 1
        assert result["selected"] >= 2
        manifest = read_manifest(art_path)
        assert manifest.status == "partially_applied"

    def test_old_manifest_without_snapshot_still_applies(self, tmp_path, monkeypatch):
        from zellandine import apply as zapply, hermes_api
        from zellandine.artifact import Manifest, write_artifact
        from zellandine.consolidate import Proposal

        props = [
            Proposal(id="p1", target="memory", action="add",
                     content="New fact", reason="test", confidence=0.95,
                     approved=True),
        ]
        # Old manifest: no snapshot field
        m = Manifest(artifact_id="old-test")
        assert m.snapshot is None
        art_path = tmp_path / "old"
        write_artifact(art_path, m, props, "rep")

        monkeypatch.setattr(hermes_api, "read_memory",
                            lambda: {"memory": [], "user": []})
        monkeypatch.setattr(hermes_api, "snapshot_memory", lambda d: [])
        monkeypatch.setattr(hermes_api, "apply_memory",
                            lambda **kw: {"success": True})

        result = zapply.apply_artifact(art_path, auto=False)
        assert result["applied"] == 1
