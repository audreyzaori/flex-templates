

def test_auto_migrate_defaults_off_and_reads_env(monkeypatch):
    from flexkit.config.settings import AppConfig
    assert AppConfig().auto_migrate is False
    monkeypatch.setenv("AUTO_MIGRATE", "true")
    assert AppConfig().auto_migrate is True
