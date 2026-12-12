from pathlib import Path

from scripts.dev_servers import load_env_file


def test_dotenv_loader_sets_child_environment_without_printing_values(tmp_path, capsys):
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "# comment\n"
        "export LLM_MODE=live\n"
        "GROQ_API_KEY='test-fixture-not-a-provider-key'\n"
        'MESSAGE="hello # customer" # trailing comment\n'
        "UNQUOTED=value # inline comment\n",
        encoding="utf-8",
    )
    child_environment = {"LLM_MODE": "replay"}

    loaded = load_env_file(dotenv, child_environment)

    assert loaded == {
        "LLM_MODE": "replay",
        "GROQ_API_KEY": "test-fixture-not-a-provider-key",
        "MESSAGE": "hello # customer",
        "UNQUOTED": "value",
    }
    assert capsys.readouterr().out == ""


def test_dotenv_loader_ignores_non_assignments_and_missing_file(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text("not shell code\nexport BAD-NAME=x\n# comment\n", encoding="utf-8")
    assert load_env_file(dotenv, {}) == {}
    assert load_env_file(tmp_path / "missing.env", {}) == {}


def test_dev_launchers_delegate_to_environment_loading_supervisor():
    root = Path(__file__).parents[1]
    assert "scripts/dev_servers.py" in (root / "scripts" / "dev.ps1").read_text(encoding="utf-8")
    assert "scripts/dev_servers.py" in (root / "scripts" / "dev.sh").read_text(encoding="utf-8")
    supervisor = (root / "scripts" / "dev_servers.py").read_text(encoding="utf-8")
    assert 'load_env_file(ROOT / ".env")' in supervisor
    assert "env=os.environ.copy()" in supervisor
    assert "Customer storefront: http://127.0.0.1:8081/" in supervisor
    assert "Support operator console: http://127.0.0.1:8081/operator" in supervisor
    assert "Engineering workbench: http://127.0.0.1:8081/ui/" in supervisor
    assert 'os.environ.setdefault("LLM_MODE", "live")' in supervisor
    assert "LLM_MODE=live" in (root / ".env.example").read_text(encoding="utf-8")
