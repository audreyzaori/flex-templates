import compileall
import importlib
import sys

import pytest

from flexkit.cli.new import main
from flexkit.database.base import Base

EXPECTED = [
    "models/widget_part.py",
    "repositories/widget_part_repository.py",
    "services/widget_part_service.py",
    "api/routes/widget_parts.py",
    "tests/test_widget_part.py",
]


@pytest.fixture
def generated(tmp_path, monkeypatch):
    """Scaffold WidgetPart into tmp_path, importable from there; undo global side effects."""
    assert main(["new", "entity", "WidgetPart", "--out", str(tmp_path)]) == 0
    monkeypatch.syspath_prepend(str(tmp_path))
    before = set(sys.modules)
    yield tmp_path
    for name in set(sys.modules) - before:
        if name.split(".")[0] in {"models", "repositories", "services", "api"}:
            del sys.modules[name]
    Base.metadata.remove(Base.metadata.tables["widget_parts"])


def test_scaffold_generates_importable_files(generated, db_factory):
    for rel in EXPECTED:
        assert (generated / rel).is_file(), rel
    assert compileall.compile_dir(str(generated), quiet=1)
    for rel in EXPECTED[:4]:
        importlib.import_module(rel[:-3].replace("/", "."))
    # Generated service is wired to the generated model/repo and actually works.
    db_factory.create_tables(Base)
    svc = importlib.import_module("services.widget_part_service").WidgetPartService(db_factory)
    created = svc.create({"name": "a"})
    assert svc.get({"id": created["id"]})["name"] == "a"


def test_scaffold_refuses_overwrite(tmp_path):
    assert main(["new", "entity", "WidgetPart", "--out", str(tmp_path)]) == 0
    existing = tmp_path / EXPECTED[0]
    existing.write_text("# mine", encoding="utf-8")
    other = tmp_path / EXPECTED[1]
    other.unlink()
    assert main(["new", "entity", "WidgetPart", "--out", str(tmp_path)]) != 0
    assert existing.read_text(encoding="utf-8") == "# mine"
    assert not other.exists()


@pytest.mark.parametrize("name", ["1bad", "a-b", "", "lower"])
def test_invalid_name_rejected(tmp_path, name):
    assert main(["new", "entity", name, "--out", str(tmp_path)]) != 0
    assert not any(tmp_path.iterdir())
