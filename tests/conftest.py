"""Shared test fixtures.

Isolates zellandine's persistent state from the live deployment: without
this, any test that touches run_cycle/apply_artifact would write cycle
counters and acceptance history into the real ~/.hermes/zellandine/state.json.
"""
import pytest


@pytest.fixture(autouse=True)
def _isolate_state(tmp_path, monkeypatch):
    from zellandine import state

    monkeypatch.setattr(state, "state_path", lambda: tmp_path / "state.json")
