"""课程领域模型与完成判定规则。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator


@dataclass(frozen=True)
class Section:
    """一个小节（一个视频）。"""

    id: str
    name: str
    total_seconds: int
    studied_seconds: int
    status_text: str = ""

    @property
    def is_completed(self) -> bool:
        if self.status_text == "已学完":
            return True
        return self.total_seconds > 0 and self.studied_seconds >= self.total_seconds

    @property
    def remaining_seconds(self) -> int:
        return max(0, self.total_seconds - self.studied_seconds)


@dataclass(frozen=True)
class Chapter:
    id: str
    name: str
    sections: tuple[Section, ...]


@dataclass(frozen=True)
class Course:
    id: str
    name: str
    chapters: tuple[Chapter, ...]

    def iter_sections(self) -> Iterator[Section]:
        for chapter in self.chapters:
            yield from chapter.sections

    @property
    def sections(self) -> tuple[Section, ...]:
        return tuple(self.iter_sections())

    def pending_sections(self) -> tuple[Section, ...]:
        return tuple(s for s in self.iter_sections() if not s.is_completed)

    def is_finished(self) -> bool:
        return not self.pending_sections()

    @property
    def total_seconds(self) -> int:
        return sum(s.total_seconds for s in self.iter_sections())

    @property
    def studied_seconds(self) -> int:
        return sum(s.studied_seconds for s in self.iter_sections())

    @property
    def percent(self) -> float:
        if self.total_seconds <= 0:
            return 0.0
        return min(100.0, self.studied_seconds / self.total_seconds * 100)


@dataclass(frozen=True)
class TrainPlan:
    """培训计划。"""

    id: str
    name: str
    year: int | None = None
    category: str = ""
    """分类名，例如「公需科目」。"""

    must_hours: float = 0.0
    """必修要求学时。"""

    optional_hours: float = 0.0
    """选修要求学时。"""

    finished_must_hours: float = 0.0
    finished_optional_hours: float = 0.0

    @property
    def is_active(self) -> bool:
        return True

    @property
    def required_hours(self) -> float:
        return self.must_hours + self.optional_hours

    @property
    def earned_hours(self) -> float:
        return self.finished_must_hours + self.finished_optional_hours

    @property
    def progress_percent(self) -> float:
        if self.required_hours <= 0:
            return 0.0
        return min(100.0, self.earned_hours / self.required_hours * 100)


@dataclass(frozen=True)
class CourseBrief:
    """课程列表里的一条。

    区分两种来源：
      - 已选课程（selected_course）：selected=True，可以学习
      - 可选课程（ableSelect_course）：selected=False，需要先选课
    """

    course_id: str
    name: str
    learn_percent: float = 0.0
    """服务端 learnPercent 字段。

    注意：这个字段只有 0 和 100 两个值，是「是否学完」的开关，
    不是连续的学习百分比。真正的进度要用 studied_seconds / 总时长。
    """

    scores: float = 0.0
    """该课程折算的学时。"""

    duration_seconds: int = 0

    studied_seconds: int = 0
    """已学秒数（各小节累加）。0 表示还没查过详情。"""

    total_seconds: int = 0
    """所有小节总时长（秒）。0 表示还没查过详情。"""
    selected: bool = True
    teacher: str = ""
    class_fee: float = 0.0
    """课程费用（元）。>0 表示选这门课要付费。"""

    requires_exam: bool = False
    """学完后是否还要考试。"""

    @property
    def is_finished(self) -> bool:
        return self.learn_percent >= 100

    @property
    def real_percent(self) -> float:
        """真实学习进度。

        优先用小节级数据（准确、连续）；没有详情时退回 learnPercent
        （只有 0/100，但至少能判断是否学完）。
        """
        if self.total_seconds > 0:
            return min(100.0, self.studied_seconds / self.total_seconds * 100.0)
        return self.learn_percent

    @property
    def has_detail(self) -> bool:
        """是否已经查过课程详情（有细粒度进度）。"""
        return self.total_seconds > 0

    @property
    def progress_text(self) -> str:
        """界面用的进度文字。

        有详情时显示百分比 + 已完成小节数，让人知道颗粒度。
        """
        if not self.has_detail:
            return f"{self.learn_percent:.0f}%"
        return f"{self.real_percent:.1f}%"

    @property
    def is_paid(self) -> bool:
        """是否需要付费才能加入计划。

        平台规则：必修课添加免费；选修课需要缴费（5-25 元/门）。
        """
        return self.class_fee > 0

    @property
    def fee_text(self) -> str:
        if not self.is_paid:
            return "免费"
        whole = self.class_fee
        if whole == int(whole):
            return f"{int(whole)}元"
        return f"{whole:.2f}元"

    @property
    def duration_text(self) -> str:
        total = max(0, self.duration_seconds)
        minutes = total // 60
        if minutes >= 60:
            return f"{minutes // 60}时{minutes % 60:02d}分"
        return f"{minutes}分"