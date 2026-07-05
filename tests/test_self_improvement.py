"""Tests for the self-improvement feedback loop."""


class TestSelfImprovement:
    def test_action_breakdown_stored(self, tmp_path, monkeypatch):
        from zellandine import state
        monkeypatch.setattr(state, "state_path", lambda: tmp_path / "state.json")
        state.write_state(state.default_state())

        state.record_acceptance(
            artifact_id="dream-1",
            proposed=4,
            applied=2,
            action_breakdown={
                "add": {"proposed": 3, "applied": 1},
                "replace": {"proposed": 1, "applied": 1},
            },
        )
        s = state.read_state()
        assert "action_acceptance_ema" in s
        assert s["action_acceptance_ema"]["add"] is not None
        assert s["cycle_history"][0]["action_breakdown"]["add"]["proposed"] == 3

    def test_acceptance_context_includes_action_bias(self, tmp_path, monkeypatch):
        from zellandine import state
        monkeypatch.setattr(state, "state_path", lambda: tmp_path / "state.json")
        state.write_state(state.default_state())

        # Three cycles with low add acceptance, high replace acceptance
        for i in range(3):
            state.record_acceptance(
                artifact_id=f"dream-{i}",
                proposed=5,
                applied=3,
                action_breakdown={
                    "add": {"proposed": 3, "applied": 1},
                    "replace": {"proposed": 2, "applied": 2},
                },
            )
        ctx = state.acceptance_context()
        assert "add" in ctx.lower() and "replace" in ctx.lower()
        assert "prefer 'replace' over 'add'" in ctx

    def test_no_action_bias_without_breakdown(self, tmp_path, monkeypatch):
        from zellandine import state
        monkeypatch.setattr(state, "state_path", lambda: tmp_path / "state.json")
        state.write_state(state.default_state())

        for i in range(3):
            state.record_acceptance(
                artifact_id=f"dream-{i}", proposed=4, applied=4,
            )
        ctx = state.acceptance_context()
        assert "prefer 'replace'" not in ctx
