"""学习进度事件。

业务层只负责"发事件"，不关心谁来渲染。
TUI、GUI、日志输出都只是不同的事件订阅者（观察者模式）。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class EventKind(str, Enum):
    """事件类型。"""

    PLAN_STARTED = "plan_started"
    COURSE_STARTED = "course_started"
    COURSE_FINISHED = "course_finished"
    SECTION_STARTED = "section_started"
    SECTION_TICK = "section_tick"
    SECTION_FINISHED = "section_finished"
    SECTION_FAILED = "section_failed"
    COURSE_FAILED = "course_failed"
    ALL_FINISHED = "all_finished"
    NOTICE = "notice"


class StudyState(str, Enum):
    """当前处于哪个阶段。

    UI 靠它区分「正常等待」和「卡住了」：
      - WAITING   正在等够真实时间，这是正常的长等待
      - REPORTING 正在发上报请求，通常很短
      - 若 WAITING 超出预计时间太久，UI 会标红提示可能卡住
    """

    IDLE = "idle"
    OPENING = "opening"
    WAITING = "waiting"
    REPORTING = "reporting"
    FINISHED = "finished"
    FAILED = "failed"
    STOPPED = "stopped"


@dataclass(frozen=True)
class WatchProgress:
    """当前观看位置的一次快照。

    这是 UI 真正需要的数据，其它一概不需要知道。
    """

    course_id: str = ""
    """课程 id，UI 用它定位要刷新的那一行。"""

    course_index: int = 0
    course_total: int = 0
    course_name: str = ""

    section_index: int = 0
    section_total: int = 0
    section_name: str = ""

    position_seconds: int = 0
    """已经上报到的位置（秒）。"""

    duration_seconds: int = 0
    """该小节视频总长（秒）。"""

    reports: int = 0
    """本小节已成功上报次数。"""

    @property
    def percent(self) -> float:
        if self.duration_seconds <= 0:
            return 0.0
        return min(100.0, self.position_seconds / self.duration_seconds * 100.0)

    @property
    def remaining_seconds(self) -> int:
        return max(0, self.duration_seconds - self.position_seconds)


@dataclass(frozen=True)
class ProgressEvent:
    """一条进度事件。"""

    kind: EventKind
    message: str = ""
    progress: WatchProgress | None = None

    state: StudyState = StudyState.IDLE
    """当前阶段。"""

    eta_seconds: int = 0
    """预计多少秒后会有下一次更新（WAITING 时用于倒计时）。"""