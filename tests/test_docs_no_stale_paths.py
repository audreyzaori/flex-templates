"""Docs must teach the flexkit package layout, not the dead `lib/` namespace model."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIRS = ["core", "guides", "reference", "examples", "troubleshooting"]
STALE = re.compile(r"from lib\.|import lib\.|\blib/")


def _docs():
    yield ROOT / "CLAUDE.md"
    for d in DIRS:
        yield from (ROOT / "docs" / d).rglob("*.md")


def test_no_legacy_lib_references():
    bad = sorted(str(p.relative_to(ROOT)) for p in _docs() if STALE.search(p.read_text(encoding="utf-8")))
    assert not bad, f"stale lib references in: {bad}"


def test_claude_md_has_no_namespace_package_teaching():
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "namespace package" not in text.lower()
