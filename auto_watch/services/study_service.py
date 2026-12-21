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

            # 平台规则：上报的增量不能超过真实流逝时间。
            # 所以必须先等够时间再上报，而不是先报再等。
            #
            # 两个关键细节：
            #   1. 最后一步不能睡满 30 秒
            #      视频 2738s、已到 2730s 时只剩 8s，若仍睡 30s 只报 +8s，
            #      就白等 22 秒。等待时长取 min(步长, 剩余时长)。
            #   2. 必须累计真实等待时间，不能每轮重新计时
            #      sleep 普遍会提前几毫秒醒来，若每轮独立取整，
            #      累计误差会让进度一直落后，最后多跑一轮。
            #      这里记住「本轮目标位置」，用墙钟算实际睡了多少，
            #      不够就补睡，补到 int 增量能前进为止。
            remaining = target - current
            wait_seconds = min(self._step, remaining)

            # 等待期间没有事件，必须先把 WAITING 状态发出去，
            # UI 才知道这是"在正常等待"而不是"卡死"。
            self._emit(
                EventKind.SECTION_TICK, "", snapshot(progress.reported),
                state=StudyState.WAITING, eta_seconds=wait_seconds,
            )

            elapsed = self._sleep_enough(wait_seconds)

            # 增量取「真实流逝时间」向下取整，但至少 1 秒、至多剩余时长。
            #
            # 为什么用 round 而不是 int：
            #   平台只禁止「报得比真实时间多」。sleep(30) 通常只差几毫秒，
            #   round 得到 30 是准确的；而 int 在偶发提前唤醒时得到 29，
            #   会让进度持续落后，最后多跑一轮白等 30 秒。
            #   每轮几毫秒的误差，round 不会累积。
            advance = max(1, min(int(round(elapsed)), remaining))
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

            if current < target:
                self._emit(
                    EventKind.SECTION_TICK, "", snapshot(progress.reported),
                    state=StudyState.WAITING,
                    eta_seconds=min(self._step, target - current),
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

    def _sleep_enough(self, wait_seconds: float) -> float:
        """睡满指定秒数，返回真实流逝时间。

        真实 sleep 常提前几毫秒醒来，这里补一次差额即可。
        补睡上限 3 次，避免时钟异常时无限循环。
        不强求「凑够整秒」——调用方用 round 计算增量，
        几毫秒的抖动不会造成偏差累积。
        """
        start = self._clock()
        self._sleep(wait_seconds)

        for _ in range(3):
            elapsed = self._clock() - start
            if elapsed >= wait_seconds:
                break
            self._sleep(wait_seconds - elapsed)

        return self._clock() - start

    def _record(self, session: PlaybackSession, play_time: int) -> RecordResult:
        return self._player.record(session, play_time)