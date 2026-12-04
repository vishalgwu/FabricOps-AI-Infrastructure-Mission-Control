"""Where settings come from: the .env files a person will actually create."""
from pathlib import Path

import pytest

from app.core.config import ENV_FILES, EnvFileError, Settings, check_env_files
from evals import live

BACKEND = Path(__file__).resolve().parents[1]


def test_env_files_are_read_from_the_repo_root_and_the_backend_wherever_the_server_starts():
    root, backend, cwd = ENV_FILES
    assert root == BACKEND.parent / ".env" and backend == BACKEND / ".env" and cwd == Path(".env")


def test_a_later_env_file_wins(tmp_path):
    root, backend = tmp_path / "root.env", tmp_path / "backend.env"
    root.write_text("FABRICOPS_LLM_PROVIDER=anthropic\nOPENAI_API_KEY=sk-fake-root-0123456789\n", encoding="utf-8")
    backend.write_text("FABRICOPS_LLM_PROVIDER=openai\n", encoding="utf-8")
    s = Settings(_env_file=(root, backend))
    assert s.llm_provider == "openai"                                   # backend/.env overrides the root
    assert s.api_key_for("openai") == "sk-fake-root-0123456789"         # and the root still supplies the key


def test_a_utf8_file_with_a_byte_order_mark_works(tmp_path):
    env = tmp_path / ".env"
    env.write_bytes("\ufeffFABRICOPS_LLM_PROVIDER=openai\nOPENAI_API_KEY=sk-fake-bom-0123456789\n".encode("utf-8"))
    check_env_files([env])
    s = Settings(_env_file=env)
    assert s.llm_provider == "openai" and s.api_key_for("openai") == "sk-fake-bom-0123456789"


def test_a_utf16_file_gets_a_clear_message_instead_of_a_decode_crash(tmp_path):
    """Found by probing: PowerShell 5.1 `echo ... > .env` writes UTF-16 and the backend died with UnicodeDecodeError."""
    env = tmp_path / ".env"
    env.write_text("FABRICOPS_LLM_PROVIDER=openai\n", encoding="utf-16")
    with pytest.raises(EnvFileError, match="UTF-16.*UTF-8"):
        check_env_files([env])


def test_missing_env_files_are_fine(tmp_path):
    check_env_files([tmp_path / "nope.env", tmp_path / "also-missing.env"])


def test_the_live_check_reports_an_unreadable_env_file_plainly(monkeypatch, capsys):
    def broken():
        raise EnvFileError("C:/x/.env is saved as UTF-16. Save it as UTF-8")

    monkeypatch.setattr(live, "get_settings", broken)
    assert live.main([]) == 2
    assert "UTF-16" in capsys.readouterr().out


def test_the_suite_ignores_a_developers_own_env_file():
    """conftest.py switches .env loading off, so a real key on this machine never reaches a test."""
    assert Settings.model_config["env_file"] is None
    assert Settings().llm_provider == "anthropic" and Settings().api_key_for("openai") is None


def test_a_blank_key_line_counts_as_not_set(tmp_path):
    env = tmp_path / ".env"
    env.write_text("FABRICOPS_LLM_PROVIDER=openai\nOPENAI_API_KEY=\n", encoding="utf-8")
    s = Settings(_env_file=env)
    assert s.api_key_for("openai") is None and s.all_secret_values() == []


def test_spaces_around_a_pasted_key_are_ignored(tmp_path):
    env = tmp_path / ".env"
    env.write_text("OPENAI_API_KEY=   sk-fake-padded-0123456789   \n", encoding="utf-8")
    assert Settings(_env_file=env).api_key_for("openai") == "sk-fake-padded-0123456789"


def test_a_blank_generic_key_does_not_hide_the_providers_own_key(tmp_path):
    env = tmp_path / ".env"
    env.write_text("FABRICOPS_LLM_API_KEY=\nOPENAI_API_KEY=sk-fake-own-0123456789\n", encoding="utf-8")
    assert Settings(_env_file=env).api_key_for("openai") == "sk-fake-own-0123456789"
