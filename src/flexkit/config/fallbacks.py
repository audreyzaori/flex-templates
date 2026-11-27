"""Dev-only fallbacks must be loud: WARNING in development, fatal in production."""
import logging

logger = logging.getLogger(__name__)


def loud_fallback(config, what: str) -> None:
    """Log that a dev fallback is in use; raise if app_env is production."""
    if config.app_env == "production":
        raise RuntimeError(
            f"{what} is not allowed when APP_ENV=production. "
            "Configure the primary database and run migrations."
        )
    logger.warning("Using %s (APP_ENV=%s) - development only.", what, config.app_env)
