"""Application entry point — routes to /setup on first launch.

Run this instead of main.py directly. It checks whether first-time setup
has been completed before importing the full app stack, keeping the check
at zero import overhead.
"""
import os
from pathlib import Path


def _setup_complete() -> bool:
    """Return True if SETUP_COMPLETE=true is in .secrets/.env."""
    env = Path(".secrets/.env")
    return env.exists() and "SETUP_COMPLETE=true" in env.read_text(encoding="utf-8")


if __name__ == "__main__":
    if not _setup_complete():
        os.environ.setdefault("APP_INITIAL_ROUTE", "/setup")
    from main import main
    main()
