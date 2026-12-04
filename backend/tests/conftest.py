"""Keep the test suite independent of the developer's own configuration.

Without this, a real backend/.env (for example FABRICOPS_LLM_PROVIDER=openai with a real key) or exported
OPENAI_API_KEY / ANTHROPIC_API_KEY would change what the tests see, and could even send a request to a
real provider. Tests that need a setting set it themselves.
"""
import os

import pytest

from app.core.config import Settings, get_settings

_PROVIDER_VARS = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE")


@pytest.fixture(autouse=True)
def _isolated_settings(monkeypatch):
    monkeypatch.setitem(Settings.model_config, "env_file", None)  # ignore every .env file
    for name in list(os.environ):
        if name.startswith("FABRICOPS_") or name in _PROVIDER_VARS:
            monkeypatch.delenv(name)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
