"""Extras-gated adapters raise a clear ImportError naming the extra, not a bare
ModuleNotFoundError, when their third-party dependency is missing."""
import builtins
import sys

import pytest


def _block_import(monkeypatch, blocked_name: str):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == blocked_name or name.startswith(blocked_name + "."):
            raise ImportError(f"No module named '{blocked_name}'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.delitem(sys.modules, blocked_name, raising=False)


def test_redis_adapter_missing_redis_raises_helpful_error(monkeypatch):
    _block_import(monkeypatch, "redis")
    from flexkit.adapters.redis_adapter import RedisAdapter

    with pytest.raises(ImportError, match=r"flex-templates\[redis\]"):
        RedisAdapter(host="localhost")


def test_file_adapter_missing_pandas_raises_helpful_error(monkeypatch, tmp_path):
    _block_import(monkeypatch, "pandas")
    from flexkit.adapters.file_adapter import FileAdapter

    (tmp_path / "data.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    adapter = FileAdapter(base_path=str(tmp_path))

    with pytest.raises(ImportError, match=r"flex-templates\[files\]"):
        adapter.read({"path": "data.csv"})


def test_scheduler_missing_apscheduler_raises_helpful_error(monkeypatch):
    _block_import(monkeypatch, "apscheduler")
    from flexkit.tasks.scheduler import TaskScheduler

    with pytest.raises(ImportError, match=r"flex-templates\[scheduler\]"):
        TaskScheduler()
