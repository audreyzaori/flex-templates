"""Every path documented in docs/core/PUBLIC_API.md must import."""
import importlib
import re
from pathlib import Path

import flexkit

DOC = Path(__file__).resolve().parent.parent / "docs" / "core" / "PUBLIC_API.md"
ROW_PATH = re.compile(r"^\|\s*`(flexkit(?:\.\w+)+)`", re.M)


def _resolve(dotted: str):
    parts = dotted.split(".")
    for i in range(len(parts), 0, -1):
        try:
            obj = importlib.import_module(".".join(parts[:i]))
        except ModuleNotFoundError:
            continue
        for attr in parts[i:]:
            obj = getattr(obj, attr)
        return obj
    raise ImportError(dotted)


def test_documented_paths_import(monkeypatch):
    from flexkit.auth.jwt_handler import get_secret

    monkeypatch.setenv("JWT_SECRET_KEY", "k" * 40)
    get_secret.cache_clear()
    paths = ROW_PATH.findall(DOC.read_text(encoding="utf-8"))
    assert len(paths) >= 20
    try:
        for p in paths:
            assert _resolve(p) is not None, p
    finally:
        get_secret.cache_clear()


def test_top_level_all_resolves():
    for name in flexkit.__all__:
        assert hasattr(flexkit, name), name
