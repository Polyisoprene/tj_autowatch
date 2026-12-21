"""学习用例：按真实节奏逐节观看，并持续广播进度事件。

关键约束（实测得出的平台规则）：
    上报的进度增量不能超过真实流逝的时间，否则服务端返回 -2 进度记录异常。
    时间不能提前支取，也不能攒着一次用。
所以这里的循环每一步都会真实等待，而不是空转上报。

业务层只发事件，不关心谁在渲染（TUI / GUI / 日志都只是订阅者）。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from ..domain.course import Course, Section, TrainPlan
from ..domain.errors import DomainError, PlaybackError
from ..domain.events import EventKind, ProgressEvent, StudyState, WatchProgress
from ..domain.playback import PlaybackSession, RecordResult
from ..ports.course_repository import CourseRepository
from ..ports.event_publisher import EventPublisher
from ..ports.player import Player


@dataclass
class SectionProgress:
    """单个小节的执行结果。"""

    section: Section
    reported: int = 0
    accepted: int = 0
    failed: bool = False
    note: str = ""


@dataclass
class StudyReport:
    """一门课的执行汇总。"""

    course: Course
    sections: list[SectionProgress] = field(default_factory=list)

    @property
    def failed_sections(self) -> list[SectionProgress]:
        return [s for s in self.sections if s.failed]


@dataclass(frozen=True)
class _CourseContext:
    """当前课程的序号信息，避免用可变实例属性传递。"""

    index: int
    total: int


class StudyService:
    """逐节观看并上报。"""

    #: 上报步长（秒）。平台播放器每 30 秒左右报一次，这里保持一致。
    STEP_SECONDS = 30

    def __init__(
        self,
        repository: CourseRepository,
        player: Player,
        events: EventPublisher,
        *,
        step_seconds: int = STEP_SECONDS,
        max_reports_per_section: int = 5000,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if step_seconds < 1:
            raise ValueError("step_seconds 至少为 1")
        self._repository = repository
        self._player = player
        self._events = events
        self._step = step_seconds
        self._max_reports = max_reports_per_section
        self._sleep = sleep
        self._clock = clock
        self._stop = False

    # -- 控制 ------------------------------------------------------------ #

    def request_stop(self) -> None:
        """请求优雅停止（当前这一步走完就退出）。"""
        self._stop = True

    # -- 对外 ------------------------------------------------------------ #

    def study_course(
        self,
        plan: TrainPlan,
        course_id: str,
        *,
        course_context: _CourseContext | None = None,
    ) -> StudyReport:
        context = course_context or _CourseContext(index=0, total=0)
        course = self._repository.get_course(plan, course_id)
        report = StudyReport(course=course)

        pending = course.pending_sections()
        if not pending:
            self._emit(EventKind.NOTICE, "课程《" + course.name + "》已全部学完")
            return report

        self._emit(
            EventKind.COURSE_STARTED,
            "开始《" + course.name + "》，待学 " + str(len(pending)) + " 节",
        )

        for index, section in enumerate(pending, 1):
            if self._stop:
                break
            progress = SectionProgress(section=section)
            try:
                self._study_section(
                    plan, course_id, course, section, progress, index, len(pending), context
                )
            except DomainError as exc:
                progress.failed = True
                progress.note = str(exc)
                self._emit(EventKind.SECTION_FAILED, section.name + " 失败：" + str(exc))
            report.sections.append(progress)

        if self._stop:
            self._emit(EventKind.NOTICE, "已停止，《" + course.name + "》未学完")
        else:
            self._emit(EventKind.COURSE_FINISHED, "《" + course.name + "》结束")
        return report

    def study_all(self, plan: TrainPlan, *, limit: int | None = None) -> list[StudyReport]:
        courses = self._repository.list_courses(plan, finished=False)
        if limit is not None:
            courses = courses[:limit]
        if not courses:
            self._emit(EventKind.NOTICE, "计划《" + plan.name + "》下没有未完成的课程")
            return []

        total = len(courses)
        self._emit(EventKind.PLAN_STARTED, "计划《" + plan.name + "》共 " + str(total) + " 门")

        reports = []
        for index, brief in enumerate(courses, 1):
            if self._stop:
                break
            try:
                reports.append(
                    self.study_course(
                        plan, brief.course_id, course_context=_CourseContext(index=index, total=total)
                    )
                )
            except DomainError as exc:
                self._emit(EventKind.COURSE_FAILED, brief.name + " 整体失败：" + str(exc))

        self._emit(EventKind.ALL_FINISHED, "全部结束")
        return reports

    # -- 内部 ------------------------------------------------------------ #

    def _study_section(
        self,
        plan: TrainPlan,
        course_id: str,
        course: Course,
        section: Section,
        progress: SectionProgress,
        section_index: int,
        section_total: int,
        context: _CourseContext,
    ) -> None:
        session = self._player.open(plan, course_id, section)
        target = session.total_seconds
        current = max(0, session.start_seconds)

        def snapshot(reports: int = 0) -> WatchProgress:
            return WatchProgress(
                course_id=course_id,
                course_index=context.index,
                course_total=context.total,
                course_name=course.name,
                section_index=section_index,
                section_total=section_total,
                section_name=section.name,
                position_seconds=current,
                duration_seconds=target,
                reports=reports,
            )

        self._emit(EventKind.SECTION_STARTED, section.name, snapshot(), state=StudyState.OPENING)

        while current < target:
            if self._stop:
                progress.note = "已手动停止"
                self._emit(EventKind.NOTICE, "已停止", snapshot(progress.reported),
                           state=StudyState.STOPPED)
                return
            if progress.reported >= self._max_reports:
                raise PlaybackError("单个小节上报次数超过上限，已中止")

            # 关键：先真实等待一个步长，再上报，保证进度增量 <= 真实流逝时间。
            # 这段等待最长 30 秒，期间没有事件；所以必须先把 WAITING 状态发出去，
            # UI 才知道这是"在正常等待"而不是"卡死"。
            self._emit(
                EventKind.SECTION_TICK, "", snapshot(progress.reported),
                state=StudyState.WAITING, eta_seconds=self._step,
            )
            step_start = self._clock()
            self._sleep(self._step)
            elapsed = self._clock() - step_start

            advance = max(1, min(int(elapsed), target - current))
            current = min(current + advance, target)

            self._emit(
                EventKind.SECTION_TICK, "", snapshot(progress.reported),
                state=StudyState.REPORTING, eta_seconds=0,
            )
            result = self._record(session, current)
            progress.reported += 1

            if not result.accepted:
                self._emit(EventKind.SECTION_FAILED, "上报被拒绝", snapshot(progress.reported),
                           state=StudyState.FAILED)
                raise PlaybackError("上报被拒绝：" + (result.message or "未知原因"))

            progress.accepted += 1
            if result.next_token:
                session = session.advanced_to(current, result.next_token)

            self._emit(
                EventKind.SECTION_TICK, "", snapshot(progress.reported),
                state=StudyState.WAITING, eta_seconds=self._step,
            )

        self._emit(
            EventKind.SECTION_FINISHED, section.name + " 完成",
            snapshot(progress.reported), state=StudyState.FINISHED,
        )

    def _emit(
        self,
        kind: EventKind,
        message: str = "",
        progress: WatchProgress | None = None,
        state: StudyState = StudyState.IDLE,
        eta_seconds: int = 0,
    ) -> None:
        self._events.publish(
            ProgressEvent(
                kind=kind,
                message=message,
                progress=progress,
                state=state,
                eta_seconds=eta_seconds,
            )
        )

    def _record(self, session: PlaybackSession, play_time: int) -> RecordResult:
        return self._player.record(session, play_time)