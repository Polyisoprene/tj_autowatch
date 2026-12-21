"""从 gp 主站取验证码的读取器。"""

from __future__ import annotations

import time

from ..domain.models import CaptchaChallenge
from ..ports.http_transport import HttpTransport


class GpCaptchaReader:
    """实现 CaptchaReader 协议。

    验证码接口是无状态的：每次 GET 都返回一张新的 JPEG，
    不需要先建立会话，所以这里不需要处理 cookie。
    """

    CAPTCHA_PATH = "/gp6/system/manager/kaptcha"

    def __init__(self, transport: HttpTransport) -> None:
        self._transport = transport

    def fetch(self) -> CaptchaChallenge:
        now = str(int(time.time() * 1000))
        response = self._transport.get(
            self.CAPTCHA_PATH,
            params={"d": now},
            headers={"hrt-random": now},
        )
        return CaptchaChallenge(image=response.content)
