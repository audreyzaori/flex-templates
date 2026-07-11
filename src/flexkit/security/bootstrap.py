import logging
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

_SECRETS_PATH = Path(".secrets/.env")
_CHANGE_ME = "CHANGE_ME"


def check_secrets_file() -> None:
    if _SECRETS_PATH.exists():
        return
    _SECRETS_PATH.parent.mkdir(parents=True, exist_ok=True)
    jwt_secret = secrets.token_hex(32)
    content = (
        "# ── JWT ─────────────────────────────────────────────────────────────────\n"
        "# REPLACE — auto-generated dev secret\n"
        "# Regenerate: python -c \"import secrets; print(secrets.token_hex(32))\"\n"
        f"JWT_SECRET_KEY={jwt_secret}\n\n"
        "JWT_ALGORITHM=HS256\n"
        "JWT_EXPIRE_MINUTES=30\n"
        "JWT_REFRESH_ENABLED=false\n"
        "JWT_REFRESH_EXPIRE_MINUTES=10080\n\n"
        "# ── Database ─────────────────────────────────────────────────────────────\n"
        "# REPLACE — set your PostgreSQL connection string\n"
        f"DATABASE_POSTGRES=postgresql://user:{_CHANGE_ME}@localhost:5432/myapp\n\n"
        "# ── Master Admin Account ─────────────────────────────────────────────────\n"
        "# Leave BOTH empty to disable (safe default)\n"
        "ADMIN_EMAIL=\n"
        "ADMIN_PASSWORD=\n"
    )
    _SECRETS_PATH.write_text(content, encoding="utf-8")
    logger.info(
        f"Created {_SECRETS_PATH} — configure JWT_SECRET_KEY and DATABASE_POSTGRES before starting."
    )
    sys.exit(1)


def warn_placeholders() -> None:
    if not _SECRETS_PATH.exists():
        return
    if _CHANGE_ME in _SECRETS_PATH.read_text(encoding="utf-8"):
        logger.warning(f"{_SECRETS_PATH} contains placeholder values — replace before deploying.")


def confirm_production(config) -> None:
    if config.app_env != "production":
        return
    print(
        f"\n{'═' * 54}\n"
        f"  PRODUCTION LAUNCH\n"
        f"{'═' * 54}\n"
        f"  App:   {config.app_title}\n"
        f"  Host:  {config.host}:{config.port}\n"
        f"  Admin: {config.admin_email or '(none)'}\n"
        f"{'═' * 54}\n"
    )
    answer = input("Continue? (y/N) ").strip()
    if answer.lower() != "y":
        sys.exit(0)


def seed_admin(config, factory) -> None:
    if not config.admin_email and not config.admin_password:
        return
    if bool(config.admin_email) != bool(config.admin_password):
        raise RuntimeError(
            "Bootstrap: set both ADMIN_EMAIL and ADMIN_PASSWORD in .secrets/.env, or neither."
        )
    from flexkit.security.password import hash_password
    from flexkit.models.user import User

    ph, salt = hash_password(config.admin_password)
    with factory.session() as s:
        user = s.query(User).filter(User.email == config.admin_email).first()
        if user is None:
            s.add(User(
                username="admin",
                email=config.admin_email,
                password_hash=ph,
                salt=salt,
                is_active=True,
                is_superuser=True,
                client_id=None,
            ))
        else:
            user.password_hash = ph
            user.salt = salt
            user.is_superuser = True

    _clear_admin_password()


def _clear_admin_password() -> None:
    if not _SECRETS_PATH.exists():
        return
    lines = _SECRETS_PATH.read_text(encoding="utf-8").splitlines()
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    new_lines = [
        f"ADMIN_PASSWORD=# password set {stamp}"
        if line.startswith("ADMIN_PASSWORD=") and not line.startswith("ADMIN_PASSWORD=#")
        else line
        for line in lines
    ]
    _SECRETS_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def seed_dev_superuser(config, factory) -> None:
    if config.app_env == "production":
        if config.dev_superuser_email or config.dev_superuser_password:
            logger.warning("DEV_SUPERUSER_EMAIL/PASSWORD ignored in production.")
        return
    if config.app_env != "development":
        return
    if not config.dev_superuser_email or not config.dev_superuser_password:
        return
    from flexkit.security.password import hash_password
    from flexkit.models.user import User

    ph, salt = hash_password(config.dev_superuser_password)
    with factory.session() as s:
        if s.query(User).filter(User.email == config.dev_superuser_email).first() is None:
            s.add(User(
                username="dev",
                email=config.dev_superuser_email,
                password_hash=ph,
                salt=salt,
                is_active=True,
                is_superuser=True,
                client_id=None,
            ))


def run(config, factory) -> None:
    if config.app_env == "test":
        return
    check_secrets_file()
    warn_placeholders()
    confirm_production(config)
    seed_admin(config, factory)
    seed_dev_superuser(config, factory)
