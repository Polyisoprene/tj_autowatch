"""播放器端口：负责打开播放页、解析上报会话、提交学时。"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..domain.course import Section, TrainPlan
from ..domain.playback import PlaybackSession, RecordResult


@runtime_checkable
class Player(Protocol):
    def open(self, plan: TrainPlan, course_id: str, section: Section) -> PlaybackSession:
        """打开某小节的播放页，返回可用于上报的会话。"""
        ...

    def record(self, session: PlaybackSession, play_time: int) -> RecordResult:
        """上报一次学时，返回服务端结果与轮换后的 token。"""
        ...

    def select_next(self, plan: TrainPlan, course_id: str, section: Section) -> str | None:
        """询问服务端下一小节 id（部分课程用它决定顺序）。"""
        ...
