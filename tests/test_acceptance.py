"""Tests for acceptance rate tracking."""


class TestAcceptanceTracking:
    def test_default_state_has_acceptance_fields(self, tmp_path, monkeypatch):
        from zellandine import state
        monkeypatch.setattr(state, "state_path", lambda: tmp_path / "state.json")
        s = state.default_state()
        assert "cycle_history" in s
        assert "acceptance_rate_ema" in s
        assert "rejection_reasons" in s

    def test_record_acceptance_updates_ema(self, tmp_path, monkeypatch):
        from zellandine import state
        monkeypatch.setattr(state, "state_path", lambda: tmp_path / "state.json")
        state.write_state(state.default_state())

        state.record_acceptance(
            artifact_id="dream-test-1",
            proposed=5,
            applied=3,
            rejected=2,
        )
        s = state.read_state()
        assert s["acceptance_rate_ema"] == 0.6
        assert len(s["cycle_history"]) == 1

    def test_acceptance_context_empty_for_new_state(self, tmp_path, monkeypatch):
        from zellandine import state
        monkeypatch.setattr(state, "state_path", lambda: tmp_path / "state.json")
        state.write_state(state.default_state())
        ctx = state.acceptance_context()
        assert ctx == ""

    def test_acceptance_context_after_cycles(self, tmp_path, monkeypatch):
        from zellandine import state
        monkeypatch.setattr(state, "state_path", lambda: tmp_path / "state.json")
        state.write_state(state.default_state())

        for i in range(3):
            state.record_acceptance(
                artifact_id=f"dream-test-{i}",
                proposed=4,
                applied=2,
                rejected=2,
                rejection_reasons={"duplicate": 1},
            )
        ctx = state.acceptance_context()
        assert "acceptance" in ctx.lower() or "applied" in ctx.lower()
        assert "duplicate" in ctx

    def test_cycle_history_capped_at_50(self, tmp_path, monkeypatch):
        from zellandine import state
        monkeypatch.setattr(state, "state_path", lambda: tmp_path / "state.json")
        state.write_state(state.default_state())

        for i in range(55):
            state.record_acceptance(
                artifact_id=f"dream-{i}", proposed=1, applied=1,
            )
        s = state.read_state()
        assert len(s["cycle_history"]) == 50
