"""init 子命令：把输入落成配置文件。"""

from __future__ import annotations

import json
import stat

from auto_watch.__main__ import main


def test_init_writes_config_with_restricted_permissions(tmp_path, monkeypatch):
    target = tmp_path / "config.json"
    inputs = iter(["myuser"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(inputs))
    monkeypatch.setattr("getpass.getpass", lambda _prompt="": "mypass")

    code = main(["init", "-c", str(target)])

    assert code == 0
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["username"] == "myuser"
    assert payload["password"] == "mypass"
    mode = stat.S_IMODE(target.stat().st_mode)
    assert mode == 0o600


def test_init_refuses_to_overwrite_without_force(tmp_path, monkeypatch):
    target = tmp_path / "config.json"
    target.write_text("{}", encoding="utf-8")

    code = main(["init", "-c", str(target)])

    assert code == 1
    assert target.read_text(encoding="utf-8") == "{}"


def test_init_rejects_empty_password(tmp_path, monkeypatch):
    target = tmp_path / "config.json"
    inputs = iter(["myuser"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(inputs))
    monkeypatch.setattr("getpass.getpass", lambda _prompt="": "")

    code = main(["init", "-c", str(target)])

    assert code == 1
    assert not target.exists()


def test_login_with_missing_config_is_friendly(tmp_path, capsys):
    missing = tmp_path / "nope.json"

    code = main(["login", "-c", str(missing)])

    assert code == 1
    assert "init" in capsys.readouterr().err
