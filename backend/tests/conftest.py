"""Keep the test suite independent of the developer's own configuration.

Without this, a real backend/.env (for example FABRICOPS_LLM_PROVIDER=openai with a real key) or exported
OPENAI_API_KEY / ANTHROPIC_API_KEY would change what the tests see, and could even send a request to a
real provider. Tests that need a setting set it themselves.

Postgres: set FABRICOPS_TEST_POSTGRES_URL=postgresql://... to run the whole suite against Postgres instead
of SQLite. Every SQLite file a test would have used becomes its own fresh Postgres schema, dropped afterwards.
Tests that are about SQLite itself are marked `sqlite_only` and skipped then.
"""
import os
import uuid
from urllib.parse import quote

import pytest

from app.core.config import Settings, get_settings
from app.storage import db as db_module

_PROVIDER_VARS = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE",
                  "DATABASE_URL", "POSTGRES_URL", "VERCEL")
POSTGRES_URL = os.environ.get("FABRICOPS_TEST_POSTGRES_URL", "")  # read before the fixture below clears it


def pytest_configure(config):
    config.addinivalue_line("markers", "sqlite_only: the test is about SQLite itself (files, PRAGMAs, migrations)")


def pytest_collection_modifyitems(config, items):
    if POSTGRES_URL:
        skip = pytest.mark.skip(reason="SQLite-specific; this run uses Postgres")
        for item in items:
            if "sqlite_only" in item.keywords:
                item.add_marker(skip)


@pytest.fixture(autouse=True)
def _isolated_settings(monkeypatch):
    monkeypatch.setitem(Settings.model_config, "env_file", None)  # ignore every .env file
    for name in list(os.environ):
        if name.startswith("FABRICOPS_") or name in _PROVIDER_VARS:
            monkeypatch.delenv(name)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _postgres_instead_of_sqlite(monkeypatch):
    if not POSTGRES_URL:
        yield
        return
    import psycopg

    schemas: dict[str, str] = {}  # SQLite path -> Postgres URL, so reopening "the same file" finds the same data
    original_init = db_module.Database.__init__

    def init(self, target):
        target = str(target)
        if not db_module.is_postgres_url(target):
            if target not in schemas:
                name = "t_" + uuid.uuid4().hex[:12]
                with psycopg.connect(POSTGRES_URL, autocommit=True) as conn:
                    conn.execute(f'CREATE SCHEMA "{name}"')
                sep = "&" if "?" in POSTGRES_URL else "?"
                schemas[target] = f"{POSTGRES_URL}{sep}options={quote(f'-csearch_path={name}')}"
            target = schemas[target]
        original_init(self, target)

    monkeypatch.setattr(db_module.Database, "__init__", init)
    yield
    db_module.close_pools()
    with psycopg.connect(POSTGRES_URL, autocommit=True) as conn:
        for url in schemas.values():
            name = url.rsplit("search_path%3D", 1)[1]
            conn.execute(f'DROP SCHEMA "{name}" CASCADE')
