"""Application settings, loaded from environment variables and an optional .env file."""
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_MODELS = {"anthropic": "claude-opus-5-5", "openai": "gpt-4.1"}

_BACKEND_DIR = Path(__file__).resolve().parents[2]
# Read in this order, later files winning: the repository root, the backend folder, then the folder the
# command runs in. So a key in either FabricOps/.env or FabricOps/backend/.env works wherever you start
# the server from. All of them are git-ignored.
ENV_FILES = (_BACKEND_DIR.parent / ".env", _BACKEND_DIR / ".env", Path(".env"))


class EnvFileError(RuntimeError):
    """A .env file exists but cannot be read (for example it was saved as UTF-16)."""


def check_env_files(files=ENV_FILES) -> None:
    """Fail with a clear message instead of a UnicodeDecodeError deep inside the settings loader.
    Windows PowerShell 5.1 writes UTF-16 for `echo ... > .env`, which is the usual cause."""
    for f in files:
        try:
            head = Path(f).read_bytes()[:2]
        except OSError:
            continue
        if head in (b"\xff\xfe", b"\xfe\xff"):
            raise EnvFileError(f"{Path(f).resolve()} is saved as UTF-16. Save it as UTF-8 (in Notepad: "
                               "File > Save as > Encoding: UTF-8), or create it with a text editor rather "
                               "than PowerShell's `echo ... > .env`.")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FABRICOPS_", env_file=ENV_FILES, env_file_encoding="utf-8-sig",
                                      extra="ignore", populate_by_name=True)

    app_name: str = "FabricOps"
    max_request_bytes: int = 65536             # request bodies larger than this get HTTP 413
    environment: str = "local"
    log_level: str = "INFO"
    # SQLite file. Defaults to backend/data/fabricops.db (git-ignored).
    database_path: str = str(Path(__file__).resolve().parents[2] / "data" / "fabricops.db")
    # --- LLM provider (backend only; never exposed to the browser) ---
    # "anthropic", "openai", "demo" (a SCRIPTED model, not an AI) or "mock"
    llm_provider: str = "anthropic"
    # Empty means "the provider's default" (see DEFAULT_MODELS). Set it to use a different model.
    llm_model: str | None = None
    # One key for whichever provider is selected. If unset, the provider's own key below is used.
    llm_api_key: SecretStr | None = None
    # The providers' standard variable names, so a backend/.env containing OPENAI_API_KEY=... just works.
    openai_api_key: SecretStr | None = Field(default=None, validation_alias=AliasChoices("OPENAI_API_KEY", "FABRICOPS_OPENAI_API_KEY"))
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias=AliasChoices("ANTHROPIC_API_KEY", "FABRICOPS_ANTHROPIC_API_KEY"))
    llm_max_tokens: int = 8000
    llm_effort: str = "high"                    # low | medium | high | xhigh | max (OpenAI: sent only to reasoning models)
    llm_timeout_seconds: float = 120.0
    llm_max_attempts: int = 3                   # bounded retries for transient failures only
    llm_enable_fallbacks: bool = True           # server-side refusal fallbacks (Anthropic beta only)
    # --- usage limits (there is no sign-in: they protect the model bill; 0 switches a limit off) ---
    # "per user" means per visitor, told apart by a keyed hash of the network address.
    runs_per_user_per_hour: int = 5
    runs_per_user_per_day: int = 15
    incidents_per_user_per_day: int = 20
    model_runs_per_day: int = 20               # everyone together: investigations that called a real model
    tokens_per_day: int = 200_000              # everyone together: model input + output tokens
    # Key for hashing visitors' addresses. Unset: derived from the database location, which is secret on a host.
    visitor_salt: SecretStr | None = None
    # Serve the interactive API docs at /docs and /openapi.json (switch off for a public deployment).
    expose_api_docs: bool = True
    # How an investigation runs after it is started:
    #   "background": in the server process, after the start request returns (one long-running local server).
    #   "request":    in its own request, POST /api/runs/{id}/execute, which the UI sends right after starting.
    #                 Needed on serverless hosts (Vercel), where nothing may run after a response is sent.
    run_execution: Literal["background", "request"] = "background"
    # The request header holding the real client address, set by a trusted proxy (on Vercel: x-real-ip).
    # Used for the per-visitor limits. Leave unset when clients connect directly, or they could fake it.
    client_ip_header: str | None = None
    # Postgres connection URL for hosted deployments. When set, it is used instead of database_path.
    # Also read from DATABASE_URL or POSTGRES_URL, which Vercel's Postgres integrations (Neon, Supabase) set.
    database_url: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("FABRICOPS_DATABASE_URL", "DATABASE_URL", "POSTGRES_URL"))
    approval_ttl_minutes: int = 1440           # how long a pending proposal stays decidable
    # Comma-separated list of allowed browser origins for the local frontend.
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def resolved_model(self, provider: str) -> str:
        """The model to use: the configured one, or the provider's default."""
        return self.llm_model or DEFAULT_MODELS[provider]

    def api_key_for(self, provider: str) -> str | None:
        """The key for this provider from settings (None means: let the SDK look in its own environment)."""
        own = {"openai": self.openai_api_key, "anthropic": self.anthropic_api_key}.get(provider)
        for candidate in (self.llm_api_key, own):
            # A blank line such as `OPENAI_API_KEY=` (or stray spaces around a pasted key) counts as "not set".
            value = candidate.get_secret_value().strip() if candidate else ""
            if value:
                return value
        return None

    def database_target(self) -> str:
        """The Postgres URL when one is configured, otherwise the SQLite file path."""
        url = self.database_url.get_secret_value().strip() if self.database_url else ""
        if url:
            return url
        if os.environ.get("VERCEL"):
            # A serverless disk is temporary and not shared: accounts and runs would vanish at random.
            raise RuntimeError("FabricOps on Vercel needs a Postgres database: add one (for example Neon from the"
                               " Vercel Marketplace) so DATABASE_URL is set, or set FABRICOPS_DATABASE_URL.")
        return self.database_path

    def visitor_salt_value(self) -> str:
        """The key for hashing visitors' addresses: the configured salt, else the database location."""
        if self.visitor_salt and self.visitor_salt.get_secret_value().strip():
            return self.visitor_salt.get_secret_value().strip()
        url = self.database_url.get_secret_value().strip() if self.database_url else ""
        return "fabricops-visitor|" + (url or str(Path(self.database_path).resolve()))

    def all_secret_values(self) -> list[str]:
        values = [k.get_secret_value().strip() for k in (self.llm_api_key, self.openai_api_key, self.anthropic_api_key)
                  if k and k.get_secret_value().strip()]
        if self.visitor_salt and self.visitor_salt.get_secret_value().strip():
            values.append(self.visitor_salt.get_secret_value().strip())
        url = self.database_url.get_secret_value().strip() if self.database_url else ""
        if url:
            values.append(url)
            password = urlsplit(url).password
            if password:
                values.append(password)
        return values


@lru_cache
def get_settings() -> Settings:
    check_env_files()
    return Settings()
