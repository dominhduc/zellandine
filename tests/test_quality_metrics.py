"""Tests for Phase 10 — quality metrics in artifacts and reports."""
from __future__ import annotations

import json



class TestCollectionMetrics:
    def test_metrics_to_dict_has_all_fields(self):
        from zellandine.memory_gc import CollectionMetrics

        m = CollectionMetrics(
            total_entries=10,
            live_entries=5,
            weak_live_entries=2,
            duplicate_entries=1,
            unknown_entries=2,
            stale_entries=0,
            tenured_entries=3,
            young_entries=4,
            pinned_entries=1,
            tombstone_count=2,
            dirty_card_count=1,
            proposals_created=1,
        )
        d = m.to_dict()
        assert d["total_entries"] == 10
        assert d["live_entries"] == 5
        assert d["tenured_entries"] == 3
        assert d["young_entries"] == 4
        assert d["pinned_entries"] == 1
        assert d["tombstone_count"] == 2
        assert d["dirty_card_count"] == 1

    def test_metrics_all_integer_values(self):
        from zellandine.memory_gc import CollectionMetrics

        m = CollectionMetrics(
            total_entries=5,
            live_entries=3,
            weak_live_entries=1,
            duplicate_entries=0,
            unknown_entries=1,
        )
        d = m.to_dict()
        for k, v in d.items():
            assert isinstance(v, int), f"{k} should be int, got {type(v)}"


class TestManifestQuality:
    def test_manifest_serializes_quality_block(self, tmp_path):
        from zellandine.artifact import Manifest, write_artifact, read_manifest

        quality = {"total_entries": 5, "live_entries": 3}
        m = Manifest(artifact_id="test", quality=quality)
        art_path = tmp_path / "test"
        write_artifact(art_path, m, [], "rep")
        loaded = read_manifest(art_path)
        assert loaded.quality == quality

    def test_manifest_tolerates_missing_quality(self, tmp_path):
        from zellandine.artifact import Manifest, write_artifact, read_manifest

        m = Manifest(artifact_id="test2")
        assert m.quality is None
        art_path = tmp_path / "test2"
        write_artifact(art_path, m, [], "rep")
        loaded = read_manifest(art_path)
        assert loaded.quality is None

    def test_old_manifest_without_quality_still_loads(self, tmp_path):
        """Old manifests without quality field should load fine."""
        from zellandine.artifact import read_manifest

        # Manually write a manifest without quality field
        art_path = tmp_path / "old"
        art_path.mkdir()
        data = {
            "artifact_id": "old-test",
            "created_at": "2026-01-01T00:00:00+00:00",
            "status": "staged",
            "depth": "full",
            "dry_run": False,
        }
        (art_path / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
        loaded = read_manifest(art_path)
        assert loaded.quality is None


class TestReportWithMetrics:
    def test_report_includes_gc_metrics_when_present(self):
        from zellandine.report import generate_report

        quality = {
            "total_entries": 10,
            "live_entries": 6,
            "weak_live_entries": 2,
            "duplicate_entries": 1,
            "unknown_entries": 1,
            "young_entries": 4,
            "tenured_entries": 2,
            "pinned_entries": 0,
            "tombstones": 1,
            "dirty_card_count": 3,
        }
        report = generate_report(
            artifact_id="dream-test",
            episode_count=5,
            proposals=[],
            quality_metrics=quality,
        )
        assert "Memory GC Metrics" in report
        assert "Total entries" in report or "total_entries" in report.lower()

    def test_report_omits_metrics_when_absent(self):
        from zellandine.report import generate_report

        report = generate_report(
            artifact_id="dream-test",
            episode_count=5,
            proposals=[],
        )
        assert "Memory GC Metrics" not in report

    def test_existing_report_tests_still_pass(self):
        from zellandine.report import generate_report

        report = generate_report(
            artifact_id="dream-test",
            episode_count=0,
            proposals=[],
        )
        assert "Dream Report" in report
        assert "Episodes collected:** 0" in report
