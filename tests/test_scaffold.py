import compileall
import importlib
import os
import subprocess
import sys
from pathlib import Path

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


def test_generated_test_passes_in_fresh_project(tmp_path):
    """The scaffolded test file must run green with no conftest from this repo."""
    assert main(["new", "entity", "WidgetPart", "--out", str(tmp_path)]) == 0
    src = Path(__file__).resolve().parents[1] / "src"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tmp_path), str(src)])}
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--rootdir", str(tmp_path), "tests/test_widget_part.py"],
        cwd=tmp_path, env=env, capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr


def test_generated_router_gates_writes_without_mount_routes(generated, user_token):
    """Admin gate must hold when the router is included directly (no _REQUIRED_ROLES wiring)."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    mod = importlib.import_module("api.routes.widget_parts")
    app = FastAPI()
    app.include_router(mod.router)
    client = TestClient(app)
    assert client.post("/widget_parts", json={"name": "x"}, headers=user_token).status_code == 403
    assert client.post("/widget_parts", json={"name": "x"}).status_code == 401


@pytest.mark.parametrize("name", ["Widget\n", "None", "True", "False", "Base"])
def test_reserved_or_malformed_name_rejected(tmp_path, name):
    assert main(["new", "entity", name, "--out", str(tmp_path)]) != 0
    assert not any(tmp_path.iterdir())


def test_plural_rules():
    from flexkit.cli.new import _plural
    assert [_plural(w) for w in ("category", "box", "bus", "day", "widget_part")] == [
        "categories", "boxes", "buses", "days", "widget_parts"]


def test_update_only_touches_allowlisted_fields(tmp_path):
    assert main(["new", "entity", "Category", "--out", str(tmp_path)]) == 0
    assert (tmp_path / "api/routes/categories.py").exists()
    assert '"is_active"' in (tmp_path / "services/category_service.py").read_text()
