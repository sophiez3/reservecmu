import pytest

@pytest.fixture(autouse=True)
def _isolated_state(monkeypatch):
    """Demo mode defaults to ON in the app, and the AI guard keeps in-memory counters; reset both for every test."""
    from app import config, db, guard
    monkeypatch.setattr(config, "DEMO_MODE", False)
    monkeypatch.setattr(config, "LLM_PROVIDER", ""); monkeypatch.setattr(config, "GEMINI_API_KEY", "")   # tests start with no provider configured
    monkeypatch.setattr(db, "_built", False)
    guard.reset()
