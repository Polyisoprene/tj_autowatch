"""登录用例。

这里是"业务编排"，只依赖端口（协议），不 import httpx / ddddocr。
所以它天然可测：测试里塞几个替身就能覆盖全部分支。
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass

from ..domain.errors import (
    CaptchaError,
    CredentialsError,
    LoginRejected,
    ManualActionRequired,
    SessionInvalid,
)
from ..domain.models import Credentials
from ..ports.captcha_reader import CaptchaReader
from ..ports.http_transport import HttpTransport
from ..ports.ocr_engine import OcrEngine


def md5_hex(text: str) -> str:
    """前端用 js-md5 对密码做摘要，这里等价复刻。"""
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def _now_ms() -> int:
    return int(time.time() * 1000)


@dataclass(frozen=True)
class LoginAttempt:
    """一次登录尝试的结果，用于把重试过程展示给用户。"""

    index: int
    """第几次尝试（从 1 开始）。"""

    reason: str
    """失败原因（人类可读）。"""

    is_captcha: bool
    """是否与验证码有关（这类失败会重试）。"""


@dataclass(frozen=True)
class LoginResult:
    """登录结果。"""

    token: str
    attempts: int
    history: tuple[LoginAttempt, ...] = ()
    """失败过的尝试记录，便于排查是验证码问题还是账号问题。"""


class LoginService:
    """把"取验证码 -> 识别 -> 提交 -> 校验"串成一个用例。"""

    LOGIN_PATH = "/gp6/system/manager/login/valid"
    SESSION_PATH = "/gp6/system/stu/user/getSession"

    def __init__(
        self,
        transport: HttpTransport,
        captcha_reader: CaptchaReader,
        ocr: OcrEngine,
        *,
        platform_id: str = "",
        max_attempts: int = 6,
        on_attempt=None,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts 至少为 1")
        self._transport = transport
        self._captcha_reader = captcha_reader
        self._ocr = ocr
        self._platform_id = platform_id
        self._max_attempts = max_attempts
        #: 每次尝试失败时回调 (LoginAttempt) -> None，用于实时展示
        self._on_attempt = on_attempt

    def login(self, credentials: Credentials) -> LoginResult:
        """执行登录，成功返回 token；失败抛领域异常。

        只有验证码类失败会重试（换一张图），账号密码错立刻失败，
        因为重试再多次也不会变对。
        """
        history: list[LoginAttempt] = []
        captcha_failures = 0

        for attempt in range(1, self._max_attempts + 1):
            challenge = self._captcha_reader.fetch()
            code = self._ocr.recognize(challenge.image)

            if not code:
                captcha_failures += 1
                record = LoginAttempt(
                    index=attempt,
                    reason="验证码识别不出结果（图片异常）",
                    is_captcha=True,
                )
                history.append(record)
                self._notify(record)
                continue

            try:
                result = self._submit(credentials, code, attempt)
            except CaptchaError as exc:
                # 验证码错：换一张重试，这是唯一值得重试的失败
                captcha_failures += 1
                record = LoginAttempt(
                    index=attempt,
                    reason=f"验证码 {code} 不被服务端接受（{exc}）",
                    is_captcha=True,
                )
                history.append(record)
                self._notify(record)
                continue
            else:
                return LoginResult(
                    token=result.token,
                    attempts=result.attempts,
                    history=tuple(history),
                )

        # 全部失败：给一个能说明「不是账号问题」的错误
        raise CaptchaError(
            f"连续 {self._max_attempts} 次验证码都没通过"
            f"（共识别失败 {captcha_failures} 次）。"
            "账号密码未验证，请稍后重试；"
            "若反复失败，可用 --ocr ddddocr 换更强的识别引擎。"
        )

    def _notify(self, record: LoginAttempt) -> None:
        """把尝试记录推给订阅者，失败不影响登录流程。"""
        if self._on_attempt is None:
            return
        try:
            self._on_attempt(record)
        except Exception:
            pass

    def verify_session(self, token: str) -> dict:
        """用 token 调一次 getSession，确认会话真的可用。"""
        response = self._transport.post_form(
            self.SESSION_PATH,
            form={},
            headers={"hrttoken": token},
        )
        payload = response.json()
        if str(payload.get("code")) != "0":
            raise SessionInvalid(str(payload.get("msg") or payload))
        return payload.get("data") or {}

    def _submit(self, credentials: Credentials, captcha_code: str, attempt: int) -> LoginResult:
        response = self._transport.post_form(
            self.LOGIN_PATH,
            form={
                "from": 1,
                "userName": credentials.username,
                "password": md5_hex(credentials.password),
                "captcha": captcha_code,
                "platformId": self._platform_id,
            },
            headers={
                "hrt-random": str(_now_ms()),
                "x-requested-with": "XMLHttpRequest",
            },
        )
        return self._interpret(response.json(), attempt)

    @staticmethod
    def _interpret(payload: dict, attempt: int) -> LoginResult:
        """把服务端的 code/msg 翻译成领域结果。

        服务端约定（来自前端 doLogin 的实现）：
            code=0, msg=1, data=token   -> 登录成功
            code=0, msg=2               -> 需要扫码 / 人脸
            code=0, msg=3, data=url     -> 需要先跳转完成引导流程
            其它                        -> msg 是错误提示
        """
        code = str(payload.get("code", ""))
        msg = str(payload.get("msg") or "")
        data = payload.get("data")

        if code == "0":
            if msg == "1" and data:
                return LoginResult(token=str(data), attempts=attempt)
            if msg == "3" and data:
                raise ManualActionRequired(f"账号需要在浏览器里完成引导流程：{data}")
            if msg == "2":
                raise ManualActionRequired("账号需要扫码或人脸验证，纯 HTTP 无法继续")

        # 实测得到的服务端文案（2026-12 真实账号验证）：
        #   验证码不正确或过期            -> 验证码错
        #   三个验证因子不能同时为空      -> 验证码缺失
        #   用户名或密码错误              -> 账号密码错
        #   用户名或者密码不正确          -> 账号不存在或密码错
        lowered = msg.lower()

        if "验证码" in msg or "验证因子" in msg or "captcha" in lowered:
            raise CaptchaError(msg or "验证码不正确")

        if "密码" in msg or "账号" in msg or "用户" in msg or "用户名" in msg:
            raise CredentialsError(msg)

        raise LoginRejected(msg or f"登录被拒绝（code={code}）")