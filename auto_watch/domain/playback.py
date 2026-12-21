"""播放会话与上报结果的领域模型。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PlaybackSession:
    """打开一个播放页后拿到的会话信息。"""

    token: str
    """上报接口用的 take.token。"""

    start_seconds: int
    """服务端记录的已学秒数，上报从这里往后续。"""

    total_seconds: int
    """该小节视频总时长。"""

    @property
    def needs_report(self) -> bool:
        return self.start_seconds < self.total_seconds

    def advanced_to(self, seconds: int, token: str) -> "PlaybackSession":
        """进度推进后派生新会话（token 可能被服务端换掉）。"""
        return PlaybackSession(
            token=token,
            start_seconds=seconds,
            total_seconds=self.total_seconds,
        )


@dataclass(frozen=True)
class RecordResult:
    """一次上报的结果。"""

    accepted: bool
    """服务端是否接受了这次上报。"""

    next_token: str = ""
    """服务端下发的权威 token，下一次上报必须使用它。

    注意：它不是"可选的新 token"。token 仍然有效时服务端会原样回显；
    一旦旧 token 失效，这里就是唯一可用的新 token。
    """

    rotated: bool = False
    """本次是否真的换了 token（仅用于日志）。"""

    message: str = ""
