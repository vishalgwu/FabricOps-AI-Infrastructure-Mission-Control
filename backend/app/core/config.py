"""Application settings, loaded from environment variables and an optional .env file."""
from functools import lru_cache
from pathlib import Path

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
    # --- sign-in (accounts are created with `python -m app.admin`; there is no self sign-up) ---
    session_hours: int = 12                    # how long a sign-in lasts
    login_max_failures: int = 5                # failed sign-ins allowed per 15 minutes, per username and per address
    login_lockout_minutes: int = 15
    # --- usage limits (they protect the model bill; 0 switches a limit off) ---
    runs_per_user_per_hour: int = 10
    runs_per_user_per_day: int = 30
    incidents_per_user_per_day: int = 50
    model_runs_per_day: int = 100              # all users together: investigations that called a real model
    tokens_per_day: int = 1_000_000            # all users together: model input + output tokens
    # Serve the interactive API docs at /docs and /openapi.json (switch off for a public deployment).
    expose_api_docs: bool = True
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

    def all_secret_values(self) -> list[str]:
        return [k.get_secret_value().strip() for k in (self.llm_api_key, self.openai_api_key, self.anthropic_api_key)
                if k and k.get_secret_value().strip()]


@lru_cache
def get_settings() -> Settings:
    check_env_files()
    return Settings()
