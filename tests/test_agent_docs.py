"""AGENTS.md and llms.txt must only point at repo paths that exist."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FILES = ["AGENTS.md", "llms.txt"]
EXTS = (".md", ".py", ".toml", ".yml", ".txt", ".html", ".json")
SKIP = ("<", "{", "*", "http")


def _repo_paths(text):
    for tok in re.findall(r"`([^`\s]+)`", text):
        if "/" in tok and tok.endswith(EXTS + ("/",)) and not any(s in tok for s in SKIP):
            yield tok.lstrip("./") if tok.startswith("./") else tok


@pytest.mark.parametrize("name", FILES)
def test_paths_exist(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    missing = [p for p in _repo_paths(text) if not (ROOT / p).exists()]
    assert not missing, f"{name} mentions missing paths: {missing}"


@pytest.mark.parametrize("name", FILES)
def test_mentions_key_pointers(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    assert "docs/core/PUBLIC_API.md" in text
    assert "/_manifest" in text
