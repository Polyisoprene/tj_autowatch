"""领域模型与配置的边界测试。"""

from __future__ import annotations

import pytest

from auto_watch.config import AppConfig
from auto_watch.domain.models import CaptchaChallenge, Credentials, Session


def test_credentials_reject_blank_username():
    with pytest.raises(ValueError):
        Credentials(username="   ", password="x")


def test_credentials_reject_empty_password():
    with pytest.raises(ValueError):
        Credentials(username="u", password="")


def test_session_reject_empty_token():
    with pytest.raises(ValueError):
        Session(token="")


def test_captcha_is_empty():
    assert CaptchaChallenge(image=b"").is_empty
    assert not CaptchaChallenge(image=b"x").is_empty


def test_config_from_dict():
    config = AppConfig.from_dict({"username": "u", "password": "p"})
    assert config.credentials.username == "u"
    assert config.platform_id == ""
    assert config.max_login_attempts == 6


def test_config_missing_field_raises():
    with pytest.raises(ValueError, match="password"):
        AppConfig.from_dict({"username": "u"})
