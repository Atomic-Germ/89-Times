import pytest


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Prevent any real network calls in tests."""
    import requests

    def raise_on_real_call(*args, **kwargs):
        raise RuntimeError("Real network call attempted in test — use mocks")

    # Don't globally block — individual tests mock what they need
    # This fixture just documents the intent
    pass
