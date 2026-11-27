from pathlib import Path

DOC = Path(__file__).parent.parent / "docs" / "guides" / "SECURITY.md"


def test_threat_model_documented():
    text = DOC.read_text(encoding="utf-8")
    assert "## Threat model" in text
    assert "session_enforcement" in text
    assert ".secrets" in text
