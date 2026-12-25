import json

import pytest

from app.config import connection_config as cc
from app.config import crypto


def test_crypto_roundtrip():
    token = crypto.encrypt("سر@123")
    assert crypto.is_encrypted(token) == crypto.dpapi_available()
    assert "سر@123" not in token
    assert crypto.decrypt(token) == "سر@123"


def test_crypto_empty_and_legacy_plain():
    assert crypto.decrypt("") == ""
    assert crypto.decrypt("old-plain") == "old-plain"


def test_profile_save_never_writes_plain_password(tmp_path, monkeypatch):
    target = tmp_path / "connection.json"
    monkeypatch.setenv("ITEC_CONFIG_PATH", str(target))
    profile = cc.ConnectionProfile(db_password="TopSecret!9")
    cc.save(profile)

    raw = target.read_text(encoding="utf-8")
    assert "TopSecret!9" not in raw
    data = json.loads(raw)
    assert data["database"]["name"] == "DBITEC"
    assert crypto.is_encrypted(data["database"]["password"]) == crypto.dpapi_available()

    loaded = cc.load()
    assert loaded is not None and loaded.db_password == "TopSecret!9"


def test_load_missing_or_broken(tmp_path, monkeypatch):
    target = tmp_path / "connection.json"
    monkeypatch.setenv("ITEC_CONFIG_PATH", str(target))
    assert cc.load() is None
    target.write_text("{not json", encoding="utf-8")
    assert cc.load() is None


@pytest.mark.parametrize("field,value", [
    ("server_address", ""), ("server_port", 0), ("db_name", " "), ("db_user", ""), ("sslmode", "xx"),
])
def test_profile_validation(field, value):
    profile = cc.ConnectionProfile()
    assert profile.validate() == []
    setattr(profile, field, value)
    assert profile.validate()


@pytest.mark.parametrize("legacy", ["old-value", "plain:b2xkLXZhbHVl"])
def test_stage2_legacy_explicit_reprotect(tmp_path, monkeypatch, legacy):
    path = tmp_path / "connection.json"
    monkeypatch.setenv("ITEC_CONFIG_PATH", str(path))
    path.write_text(json.dumps({"database": {"password": legacy}}))
    saved = path.read_bytes()
    profile = cc.load()
    assert profile.password_issue == "legacy" and profile.db_password == "old-value"
    assert path.read_bytes() == saved and not crypto.is_encrypted(legacy)
    monkeypatch.setattr(crypto, "dpapi_available", lambda: True)
    monkeypatch.setattr(crypto, "_dpapi_crypt", lambda data, encrypt: data[::-1])
    profile.runtime_only = True
    cc.save(profile)
    assert json.loads(path.read_text())["database"]["password"].startswith("dpapi:")
    assert cc.load().db_password == "old-value" and cc.load().runtime_only and not cc.load().password_issue


@pytest.mark.parametrize("failure", [OSError, AttributeError])
def test_stage2_protection_failure_preserves_file(tmp_path, monkeypatch, caplog, failure):
    target = tmp_path / "connection.json"
    monkeypatch.setenv("ITEC_CONFIG_PATH", str(target))
    target.write_bytes(b'{"database":{"password":"dpapi:AA=="}}')
    original = target.read_bytes()
    secret = "synthetic-only-marker"

    def fail(data, encrypt):
        raise failure(secret)

    monkeypatch.setattr(crypto, "dpapi_available", lambda: True)
    monkeypatch.setattr(crypto, "_dpapi_crypt", fail)
    profile = cc.load()
    assert profile.password_issue == "unreadable" and profile.validate()
    with pytest.raises(OSError):
        cc.save(profile)
    profile.db_password = secret
    with pytest.raises(OSError, match="DPAPI") as exc:
        cc.save(profile)
    assert target.read_bytes() == original and list(tmp_path.iterdir()) == [target]
    assert secret not in str(exc.value) + caplog.text + repr(profile)


def test_stage2_settings_sources(monkeypatch, tmp_path):
    from app.config.settings import get_settings

    path = tmp_path / "profile.json"
    monkeypatch.setenv("ITEC_CONFIG_PATH", str(path))
    monkeypatch.setenv("DB_PASSWORD", "env-marker")
    monkeypatch.setenv("ITEC_RUNTIME_ONLY", "1")
    monkeypatch.delenv("DB_USER", raising=False)
    assert not get_settings().db_user
    assert get_settings().runtime_only and get_settings().db_password == "env-marker"
    assert "env-marker" not in repr(get_settings())
    cc.save(cc.ConnectionProfile(db_password=""))
    assert get_settings().db_password == "env-marker" and not get_settings().runtime_only
    path.write_text('{"database":{"password":"dpapi:!"}}')
    assert get_settings().password_issue == "unreadable" and not get_settings().db_password


def test_stage2_windows_without_provider(monkeypatch, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setattr(crypto, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(crypto, "dpapi_available", lambda: False)
    monkeypatch.setattr(crypto, "_dpapi_crypt", lambda *args, **kw: b"")
    target = tmp_path / "missing.json"
    with pytest.raises(OSError, match="DPAPI"):
        cc.save(cc.ConnectionProfile(db_password="synthetic"), target)
    assert not target.exists()


def test_stage2_no_shadow_on_explicit_path_error(tmp_path, monkeypatch):
    path = tmp_path / "folder"
    path.mkdir()
    monkeypatch.setenv("ITEC_CONFIG_PATH", str(path))
    monkeypatch.setattr(cc, "_local_config_path", lambda: tmp_path / "shadow.json")
    with pytest.raises(OSError):
        cc.save(cc.ConnectionProfile())
    assert list(tmp_path.iterdir()) == [path]


def test_stage2_connection_form(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from app.ui.screens.connection_screen import ConnectionSettingsWidget

    app = QApplication.instance() or QApplication([])
    target = tmp_path / "profile.json"
    monkeypatch.setenv("ITEC_CONFIG_PATH", str(target))
    assert ConnectionSettingsWidget().txt_user.text() == "postgres"
    assert cc.ConnectionProfile.from_dict({"database": {"runtime_only": True}}).validate()
    original = b'{"database":{"user":"workstation","password":"dpapi:!"}}'
    target.write_bytes(original)
    widget = ConnectionSettingsWidget()
    assert not widget.save() and not widget.txt_password.text()
    widget.txt_password.setText("fake-marker")
    monkeypatch.setattr(crypto, "dpapi_available", lambda: True)
    monkeypatch.setattr(crypto, "_dpapi_crypt", lambda *args, **kw: b"")
    assert not widget.save() and "DPAPI" in widget.status.text()
    assert "fake-marker" not in widget.status.text() and target.read_bytes() == original
    monkeypatch.setattr(crypto, "_dpapi_crypt", lambda data, encrypt: data[::-1])
    assert widget.save() and cc.load().db_password == "fake-marker"
    widget.deleteLater()
    app.processEvents()
