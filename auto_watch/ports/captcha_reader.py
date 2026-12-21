"""验证码读取端口：负责拿到一张新的验证码图片。"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..domain.models import CaptchaChallenge


@runtime_checkable
class CaptchaReader(Protocol):
    def fetch(self) -> CaptchaChallenge:
        """取一张新的验证码。每次调用都应该是全新的（服务端一次性有效）。"""
        ...
