"""JWT secret must come from the config object (env > .secrets/.env), never silently the dev default."""
import jwt
import pytest

from flexkit.auth import jwt_handler
from flexkit.auth.jwt_handler import (
    _DEV_SECRET,
    JWTError,
    create_token,
    decode_token,
    get_secret,
)


@pytest.fixture
def clean(monkeypatch, tmp_path):
    """Empty cwd, no JWT env vars, fresh secret cache before and after."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    monkeypatch.delenv("ALLOW_DEV_SECRET", raising=False)
    get_secret.cache_clear()
    yield tmp_path
    get_secret.cache_clear()


def _write_env(path, text):
    (path / ".secrets").mkdir()
    (path / ".secrets" / ".env").write_text(text, encoding="utf-8")


def test_secret_read_from_env_file(clean):
    _write_env(clean, "JWT_SECRET_KEY=from-file-secret\n")
    assert get_secret() == "from-file-secret"
    token = create_token({"sub": "u1"})
    assert jwt.decode(token, "from-file-secret", algorithms=["HS256"])["sub"] == "u1"


def test_env_var_wins_over_file(clean, monkeypatch):
    _write_env(clean, "JWT_SECRET_KEY=from-file-secret\n")
    monkeypatch.setenv("JWT_SECRET_KEY", "from-env-secret")
    assert get_secret() == "from-env-secret"


def test_default_secret_refused_without_flag(clean):
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        get_secret()


def test_explicit_dev_secret_value_refused_without_flag(clean, monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", _DEV_SECRET)
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        get_secret()


def test_dev_secret_allowed_with_flag_and_warns(clean, monkeypatch):
    monkeypatch.setenv("ALLOW_DEV_SECRET", "true")
    with pytest.warns(UserWarning, match="insecure"):
        assert get_secret() == _DEV_SECRET


def test_forged_dev_secret_token_rejected_when_key_configured(clean):
    _write_env(clean, "JWT_SECRET_KEY=from-file-secret\n")
    forged = jwt.encode({"sub": "attacker", "is_superuser": True}, _DEV_SECRET, algorithm="HS256")
    with pytest.raises(JWTError):
        decode_token(forged)


def test_secret_is_cached(clean, monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "first")
    assert get_secret() == "first"
    monkeypatch.setenv("JWT_SECRET_KEY", "second")
    assert get_secret() == "first"  # resolved once per process; tests clear the cache


def test_import_does_not_exit_without_secret(clean):
    # Regression: the old module called sys.exit(1) at import time under strict mode.
    assert hasattr(jwt_handler, "get_secret")
