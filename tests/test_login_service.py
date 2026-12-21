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

# --------------------------------------------------------------------------- #
# 失败原因必须能区分「验证码问题」和「账号密码问题」
# --------------------------------------------------------------------------- #

# 这些文案来自 2026-12 对真实服务端的实测
CAPTCHA_MSGS = [
    "验证码不正确或过期",
    "三个验证因子不能同时为空",
]
CREDENTIAL_MSGS = [
    "用户名或密码错误",
    "用户名或者密码不正确",
]


@pytest.mark.parametrize("msg", CAPTCHA_MSGS)
def test_captcha_messages_classified_as_captcha_error(msg):
    """验证码类文案必须归为 CaptchaError（可重试）。"""
    transport = FakeTransport(post_responses=[{"code": "1", "msg": msg, "data": None}])
    service = build_service(transport, FakeOcr("abc12"), max_attempts=1)

    with pytest.raises(CaptchaError):
        service.login(CREDS)


@pytest.mark.parametrize("msg", CREDENTIAL_MSGS)
def test_credential_messages_classified_as_credentials_error(msg):
    """账号密码类文案必须归为 CredentialsError（不重试）。"""
    transport = FakeTransport(post_responses=[{"code": "1", "msg": msg, "data": None}])
    service = build_service(transport, FakeOcr("abc12"), max_attempts=3)

    with pytest.raises(CredentialsError):
        service.login(CREDS)

    # 账号密码错不该重试：只发一次请求
    assert len(transport.posts()) == 1


def test_wrong_password_does_not_retry():
    """密码错是确定的错误，重试无意义。"""
    transport = FakeTransport(
        post_responses=[{"code": "1", "msg": "用户名或密码错误", "data": None}]
        * 5
    )
    service = build_service(transport, FakeOcr("abc12"), max_attempts=5)

    with pytest.raises(CredentialsError):
        service.login(CREDS)

    assert len(transport.posts()) == 1, "密码错误时不应重试"


def test_captcha_failure_retries_up_to_max():
    """验证码错要换图重试，直到上限。"""
    transport = FakeTransport(
        post_responses=[{"code": "1", "msg": "验证码不正确或过期", "data": None}]
        * 5
    )
    service = build_service(transport, FakeOcr("abc12"), max_attempts=3)

    with pytest.raises(CaptchaError):
        service.login(CREDS)

    assert len(transport.posts()) == 3


def test_captcha_exhausted_message_says_not_password():
    """验证码连续失败时，必须明确告诉用户「不是密码问题」。"""
    transport = FakeTransport(
        post_responses=[{"code": "1", "msg": "验证码不正确或过期", "data": None}]
        * 5
    )
    service = build_service(transport, FakeOcr("abc12"), max_attempts=2)

    with pytest.raises(CaptchaError) as info:
        service.login(CREDS)

    text = str(info.value)
    assert "验证码" in text
    assert "账号密码未验证" in text, f"没有说明账号密码没问题：{text}"
    assert "重试" in text or "ddddocr" in text


def test_on_attempt_reports_each_failure():
    """每次尝试失败都要通知订阅者，让 UI 能显示重试过程。"""
    transport = FakeTransport(
        post_responses=[
            {"code": "1", "msg": "验证码不正确或过期", "data": None},
            {"code": "1", "msg": "验证码不正确或过期", "data": None},
            {"code": "0", "msg": "1", "data": "tok-ok"},
        ]
    )
    seen = []
    service = LoginService(
        transport=transport,
        captcha_reader=FakeCaptchaReader(),
        ocr=FakeOcr("abc12"),
        max_attempts=5,
        on_attempt=seen.append,
    )

    result = service.login(CREDS)

    assert result.token == "tok-ok"
    assert result.attempts == 3
    assert len(seen) == 2, "应报告前两次失败"
    assert all(a.is_captcha for a in seen)
    assert [a.index for a in seen] == [1, 2]
    assert len(result.history) == 2


def test_empty_ocr_result_reported_as_captcha_failure():
    """识别不出结果也要算验证码失败并重试。"""
    class EmptyOcr:
        def recognize(self, image):
            return ""

    transport = FakeTransport(
        post_responses=[{"code": "0", "msg": "1", "data": "tok"}]
    )
    seen = []
    service = LoginService(
        transport=transport,
        captcha_reader=FakeCaptchaReader(),
        ocr=EmptyOcr(),
        max_attempts=2,
        on_attempt=seen.append,
    )

    with pytest.raises(CaptchaError):
        service.login(CREDS)

    assert len(seen) == 2
    assert all(a.is_captcha for a in seen)
    assert len(transport.posts()) == 0, "识别为空时不该发请求"


def test_on_attempt_callback_error_does_not_break_login():
    """订阅者抛异常不能影响登录本身。"""
    transport = FakeTransport(post_responses=[{"code": "0", "msg": "1", "data": "tok"}])

    def boom(record):
        raise RuntimeError("callback exploded")

    service = LoginService(
        transport=transport,
        captcha_reader=FakeCaptchaReader(),
        ocr=FakeOcr("abc12"),
        max_attempts=2,
        on_attempt=boom,
    )

    result = service.login(CREDS)
    assert result.token == "tok"
