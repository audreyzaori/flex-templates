"""Assets under src/flexkit/assets must ship in the wheel."""
import re
from pathlib import Path


def test_assets_listed_in_package_data():
    text = (Path(__file__).parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    block = re.search(r"\[tool\.setuptools\.package-data\]\s*flexkit\s*=\s*\[(.*?)\]", text, re.S)
    assert block and "assets/**/*" in block.group(1)
