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
class LoginResult:
    """登录结果。"""

    token: str
    attempts: int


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
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts 至少为 1")
        self._transport = transport
        self._captcha_reader = captcha_reader
        self._ocr = ocr
        self._platform_id = platform_id
        self._max_attempts = max_attempts

    def login(self, credentials: Credentials) -> LoginResult:
        """执行登录，成功返回 token；失败抛领域异常。"""
        last_error: Exception | None = None

        for attempt in range(1, self._max_attempts + 1):
            challenge = self._captcha_reader.fetch()
            code = self._ocr.recognize(challenge.image)
            if not code:
                last_error = CaptchaError("验证码识别结果为空")
                continue

            try:
                return self._submit(credentials, code, attempt)
            except CaptchaError as exc:
                # 验证码错：换一张重试，这是唯一值得重试的失败
                last_error = exc
                continue

        raise last_error or CaptchaError(f"连续 {self._max_attempts} 次登录失败")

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

        # 验证码类错误可以重试，其它错误重试没有意义
        if "验证码" in msg or "captcha" in msg.lower():
            raise CaptchaError(msg or "验证码不正确")

        if "密码" in msg or "账号" in msg or "用户" in msg:
            raise CredentialsError(msg)

        raise LoginRejected(msg or f"登录被拒绝（code={code}）")
