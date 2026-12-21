"""领域模型。

全部用不可变数据结构（frozen dataclass），避免状态被隐式修改。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Credentials:
    """登录凭据。"""

    username: str
    password: str

    def __post_init__(self) -> None:
        if not self.username.strip():
            raise ValueError("用户名不能为空")
        if not self.password:
            raise ValueError("密码不能为空")


@dataclass(frozen=True)
class CaptchaChallenge:
    """一次图形验证码挑战。"""

    image: bytes
    """验证码图片原始字节。"""

    @property
    def is_empty(self) -> bool:
        return not self.image


@dataclass(frozen=True)
class Session:
    """一次成功登录后的会话。"""

    token: str
    """服务端下发的 jwtToken，后续请求放在 hrttoken 头里。"""

    def __post_init__(self) -> None:
        if not self.token:
            raise ValueError("token 不能为空")
