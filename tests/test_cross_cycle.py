"""Tests for cross-cycle REM synthesis."""


class TestCrossCycleSynthesis:
    def test_past_insights_block_empty(self, tmp_path, monkeypatch):
        from zellandine import state
        monkeypatch.setattr(state, "state_path", lambda: tmp_path / "state.json")
        state.write_state(state.default_state())
        block = state.past_insights_block()
        assert "none" in block.lower()

    def test_record_and_retrieve_insights(self, tmp_path, monkeypatch):
        from zellandine import state
        monkeypatch.setattr(state, "state_path", lambda: tmp_path / "state.json")
        state.write_state(state.default_state())

        state.record_insights("dream-test-1", [
            {"type": "pattern", "content": "Digital metabolic syndrome", "confidence": 0.7},
        ])
        block = state.past_insights_block()
        assert "Digital metabolic" in block

    def test_synthesize_accepts_past_insights(self):
        """synthesize() should accept past_insights without crashing."""
        from zellandine.collect import CollectionResult, Episode
        from zellandine.providers import OfflineMarkerProvider
        from zellandine.synthesize import synthesize

        collected = CollectionResult(episodes=[
            Episode(source="test", timestamp="2026-01-01", type="info", content="test"),
        ])
        result = synthesize(
            collected,
            [],
            past_insights="1. [pattern] Previous pattern (conf 0.7)",
            provider=OfflineMarkerProvider(),
        )
        assert result is not None

    def test_synthesize_falls_back_for_legacy_providers(self):
        """Providers without the past_insights kwarg must still work."""
        from zellandine.collect import CollectionResult, Episode
        from zellandine.synthesize import synthesize

        class LegacyProvider:
            name = "legacy"

            def synthesize(self, episodes_text, proposals_text):
                return '[{"type": "pattern", "content": "legacy insight", "evidence": "x"}]'

        collected = CollectionResult(episodes=[
            Episode(source="test", timestamp="2026-01-01", type="info", content="test"),
        ])
        result = synthesize(
            collected, [], past_insights="something", provider=LegacyProvider(),
        )
        assert len(result.insights) == 1

    def test_past_insights_truncated_to_20(self, tmp_path, monkeypatch):
        from zellandine import state
        monkeypatch.setattr(state, "state_path", lambda: tmp_path / "state.json")
        state.write_state(state.default_state())

        for i in range(25):
            state.record_insights(f"dream-{i}", [
                {"type": "pattern", "content": f"Pattern {i}", "confidence": 0.5},
            ])
        s = state.read_state()
        assert len(s["past_insights"]) == 20
