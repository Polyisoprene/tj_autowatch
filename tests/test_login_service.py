"""登录用例的行为测试。"""

from __future__ import annotations

import pytest

from auto_watch.domain.errors import (
    CaptchaError,
    CredentialsError,
    LoginRejected,
    ManualActionRequired,
    SessionInvalid,
)
from auto_watch.domain.models import Credentials
from auto_watch.services.login_service import LoginService, md5_hex

from .fakes import FakeCaptchaReader, FakeOcr, FakeTransport

CREDS = Credentials(username="u1", password="p1")


def build_service(transport, ocr, *, max_attempts=3, platform_id=""):
    return LoginService(
        transport=transport,
        captcha_reader=FakeCaptchaReader(),
        ocr=ocr,
        platform_id=platform_id,
        max_attempts=max_attempts,
    )


def test_login_success_returns_token():
    transport = FakeTransport(post_responses=[{"code": "0", "msg": "1", "data": "tok-123"}])
    service = build_service(transport, FakeOcr("wfxay"))

    result = service.login(CREDS)

    assert result.token == "tok-123"
    assert result.attempts == 1


def test_login_form_matches_frontend_contract():
    transport = FakeTransport(post_responses=[{"code": "0", "msg": "1", "data": "tok"}])
    service = build_service(transport, FakeOcr("ab12c"), platform_id="77")

    service.login(CREDS)

    form = transport.posts()[0]
    assert form["from"] == 1
    assert form["userName"] == "u1"
    assert form["password"] == md5_hex("p1")  # 密码必须 md5
    assert form["captcha"] == "ab12c"
    assert form["platformId"] == "77"


def test_login_sends_hrt_random_header():
    transport = FakeTransport(post_responses=[{"code": "0", "msg": "1", "data": "tok"}])
    service = build_service(transport, FakeOcr("x"))

    service.login(CREDS)

    post_headers = [c[3] for c in transport.calls if c[0] == "post_form"][0]
    assert post_headers["hrt-random"].isdigit()


def test_captcha_error_retries_with_new_captcha():
    transport = FakeTransport(
        post_responses=[
            {"code": "1", "msg": "验证码不正确或过期"},
            {"code": "0", "msg": "1", "data": "tok-after-retry"},
        ]
    )
    reader = FakeCaptchaReader()
    ocr = FakeOcr(["bad1", "good"])
    service = LoginService(transport=transport, captcha_reader=reader, ocr=ocr, max_attempts=3)

    result = service.login(CREDS)

    assert result.token == "tok-after-retry"
    assert result.attempts == 2
    assert reader.count == 2  # 每轮都重新取验证码
    assert ocr.count == 2


def test_captcha_retry_exhausted_raises():
    transport = FakeTransport(
        post_responses=[{"code": "1", "msg": "验证码不正确或过期"}] * 3
    )
    service = build_service(transport, FakeOcr("x"), max_attempts=3)

    with pytest.raises(CaptchaError):
        service.login(CREDS)

    assert len(transport.posts()) == 3


def test_wrong_password_does_not_retry():
    transport = FakeTransport(post_responses=[{"code": "1", "msg": "用户名或密码错误"}])
    service = build_service(transport, FakeOcr("x"), max_attempts=5)

    with pytest.raises(CredentialsError):
        service.login(CREDS)

    assert len(transport.posts()) == 1  # 密码错重试无意义


def test_scan_qrcode_required_raises_manual_action():
    transport = FakeTransport(post_responses=[{"code": "0", "msg": "2", "data": None}])
    service = build_service(transport, FakeOcr("x"))

    with pytest.raises(ManualActionRequired, match="扫码"):
        service.login(CREDS)


def test_guided_flow_raises_manual_action_with_url():
    transport = FakeTransport(
        post_responses=[{"code": "0", "msg": "3", "data": "https://x/choose"}]
    )
    service = build_service(transport, FakeOcr("x"))

    with pytest.raises(ManualActionRequired, match="引导流程"):
        service.login(CREDS)


def test_unknown_rejection_raises_login_rejected():
    transport = FakeTransport(post_responses=[{"code": "9", "msg": "系统维护中"}])
    service = build_service(transport, FakeOcr("x"))

    with pytest.raises(LoginRejected):
        service.login(CREDS)


def test_empty_ocr_result_is_retried():
    transport = FakeTransport(post_responses=[{"code": "0", "msg": "1", "data": "tok"}])
    ocr = FakeOcr(["", "ok123"])
    service = LoginService(
        transport=transport, captcha_reader=FakeCaptchaReader(), ocr=ocr, max_attempts=3
    )

    result = service.login(CREDS)

    assert result.token == "tok"
    assert len(transport.posts()) == 1  # 空结果不发请求


def test_max_attempts_must_be_positive():
    with pytest.raises(ValueError):
        LoginService(FakeTransport(), FakeCaptchaReader(), FakeOcr(), max_attempts=0)


def test_verify_session_ok():
    transport = FakeTransport(post_responses=[{"code": "0", "data": {"platFormId": "77"}}])
    service = build_service(transport, FakeOcr())

    session = service.verify_session("tok")

    assert session["platFormId"] == "77"
    headers = [c[3] for c in transport.calls if c[0] == "post_form"][0]
    assert headers["hrttoken"] == "tok"


def test_verify_session_invalid_raises():
    transport = FakeTransport(post_responses=[{"code": "TOKEN_EXPIRE", "msg": "无效的请求"}])
    service = build_service(transport, FakeOcr())

    with pytest.raises(SessionInvalid):
        service.verify_session("bad")
