"""StudyService 的行为测试（按真实节奏推进 + 事件广播）。"""

from __future__ import annotations

import pytest

from auto_watch.adapters.event_publishers import ListPublisher
from auto_watch.domain.course import Chapter, Course, CourseBrief, Section, TrainPlan
from auto_watch.domain.events import EventKind, StudyState
from auto_watch.domain.errors import PlaybackError
from auto_watch.domain.playback import PlaybackSession, RecordResult
from auto_watch.services.study_service import StudyService

PLAN = TrainPlan(id="p1", name="计划", year=2026)


def section(id_, total, studied):
    return Section(id=id_, name=id_, total_seconds=total, studied_seconds=studied)


class FakeRepository:
    def __init__(self, course, courses=None):
        self.course = course
        self._courses = courses or []

    def find_plan(self, plan_type, plan_name, year):
        return PLAN

    def list_plans(self, plan_type, year):
        return [PLAN]

    def list_courses(self, plan, *, finished):
        return [] if finished else self._courses

    def get_course(self, plan, course_id):
        return self.course


class FakePlayer:
    """open 返回真实进度；record 记录调用。"""

    def __init__(self, *, start=None, total=None, reject_at=None, rotate=True):
        self.start = start
        self.total = total
        self.reject_at = reject_at
        self.rotate = rotate
        self.records: list[int] = []
        self.tokens: list[str] = []

    def open(self, plan, course_id, section_):
        total = self.total if self.total is not None else section_.total_seconds
        start = section_.studied_seconds if self.start is None else self.start
        return PlaybackSession(token="tok-0001", start_seconds=start, total_seconds=total)

    def record(self, session, play_time):
        self.records.append(play_time)
        self.tokens.append(session.token)
        if self.reject_at is not None and play_time >= self.reject_at:
            return RecordResult(accepted=False, message="被拒绝")
        next_token = f"tok-{len(self.records):04d}" if self.rotate else session.token
        return RecordResult(accepted=True, next_token=next_token)

    def select_next(self, plan, course_id, section_):
        return None


class FakeTime:
    """模拟真实时钟：sleep 推进时间，clock 只读取。

    早期版本让 clock 每被读一次就前进 30 秒，这在实现只读一次 clock 时能用；
    但实现一旦读多次（比如睡醒后核对有没有睡够），时间就会飞涨，
    测出来的行为和真实系统完全不同。这里改成：clock 只读，sleep 才推进。
    """

    def __init__(self, step=30.0):
        self.step = step
        self.value = 0.0
        #: 每次 sleep 比要求少睡这么多秒，用来模拟调度器提前唤醒
        self.undersleep = 0.0

    def clock(self) -> float:
        return self.value

    def sleep(self, seconds: float) -> None:
        self.value += max(0.0, seconds - self.undersleep)


def build_course(sections):
    return Course(
        id="c1",
        name="课程",
        chapters=(Chapter(id="ch1", name="ch1", sections=tuple(sections)),),
    )


def build_service(repository, player, events=None, **kwargs):
    """构造服务，并把假时钟挂到返回值上供断言。"""
    kwargs.setdefault("step_seconds", 30)
    fake_time = FakeTime(step=kwargs.pop("step_seconds", 30))
    service = StudyService(
        repository,
        player,
        events or ListPublisher(),
        sleep=fake_time.sleep,
        clock=fake_time.clock,
        **kwargs,
    )
    service.fake_time = fake_time
    return service


def test_reports_from_start_to_total():
    course = build_course([section("s1", 90, 0)])
    player = FakePlayer()
    service = build_service(FakeRepository(course), player)

    report = service.study_course(PLAN, "c1")

    assert player.records == [30, 60, 90]
    assert report.sections[0].accepted == 3
    assert not report.failed_sections


def test_resumes_from_studied_seconds():
    course = build_course([section("s1", 90, 30)])
    player = FakePlayer()
    service = build_service(FakeRepository(course), player)

    service.study_course(PLAN, "c1")

    assert player.records == [60, 90]


def test_final_step_clamped_to_total():
    course = build_course([section("s1", 100, 0)])
    player = FakePlayer()
    service = build_service(FakeRepository(course), player)

    service.study_course(PLAN, "c1")

    assert player.records == [30, 60, 90, 100]


def test_server_token_always_adopted():
    course = build_course([section("s1", 60, 0)])
    player = FakePlayer(rotate=False)
    service = build_service(FakeRepository(course), player)

    service.study_course(PLAN, "c1")

    assert player.tokens == ["tok-0001", "tok-0001"]


def test_token_rotation_followed():
    course = build_course([section("s1", 120, 0)])

    class RotatingPlayer(FakePlayer):
        def record(self, session, play_time):
            self.tokens.append(session.token)
            self.records.append(play_time)
            if len(self.records) == 1:
                return RecordResult(accepted=True, next_token="tok-NEW", rotated=True)
            return RecordResult(accepted=True, next_token=session.token)

    player = RotatingPlayer()
    service = build_service(FakeRepository(course), player)

    service.study_course(PLAN, "c1")

    assert player.tokens == ["tok-0001", "tok-NEW", "tok-NEW", "tok-NEW"]


def test_rejected_report_marks_section_failed():
    course = build_course([section("s1", 90, 0)])
    player = FakePlayer(reject_at=60)
    service = build_service(FakeRepository(course), player)

    report = service.study_course(PLAN, "c1")

    assert report.sections[0].failed
    assert "被拒绝" in report.sections[0].note


def test_completed_sections_skipped():
    course = build_course([section("s1", 90, 90), section("s2", 60, 0)])
    player = FakePlayer()
    service = build_service(FakeRepository(course), player)

    service.study_course(PLAN, "c1")

    assert player.records == [30, 60]


def test_max_reports_guard():
    course = build_course([section("s1", 100000, 0)])
    player = FakePlayer()
    service = build_service(FakeRepository(course), player, max_reports_per_section=3)

    report = service.study_course(PLAN, "c1")

    assert report.sections[0].failed
    assert len(player.records) == 3


def test_stop_requests_honoured():
    course = build_course([section("s1", 100000, 0)])
    player = FakePlayer()
    events = ListPublisher()

    class StoppingPlayer(FakePlayer):
        def record(self, session, play_time):
            result = super().record(session, play_time)
            if len(self.records) == 2:
                service.request_stop()
            return result

    player = StoppingPlayer()
    service = build_service(FakeRepository(course), player, events)

    report = service.study_course(PLAN, "c1")

    assert len(player.records) == 2
    assert report.sections[0].note == "已手动停止"


def test_emits_progress_events():
    course = build_course([section("s1", 60, 0)])
    player = FakePlayer()
    events = ListPublisher()
    service = build_service(FakeRepository(course), player, events)

    service.study_course(PLAN, "c1")

    kinds = [e.kind for e in events.events]
    assert EventKind.COURSE_STARTED in kinds
    assert EventKind.SECTION_STARTED in kinds
    assert EventKind.SECTION_FINISHED in kinds
    assert EventKind.COURSE_FINISHED in kinds

    ticks = [e for e in events.events if e.kind == EventKind.SECTION_TICK]
    # 60 秒分两步：
    #   第 1 步：等待前 WAITING、上报前 REPORTING、上报后（还没完）再发 WAITING
    #   第 2 步：等待前 WAITING、上报前 REPORTING —— 已经到终点，不再发收尾 WAITING
    assert len(ticks) == 5
    assert ticks[-1].progress.position_seconds == 60
    assert ticks[-1].progress.duration_seconds == 60
    assert ticks[-1].progress.percent == 100.0


def test_emits_waiting_state_before_sleep():
    """等待 30 秒期间必须有 WAITING 状态，否则 UI 分不清是等待还是卡死。"""
    course = build_course([section("s1", 60, 0)])
    events = ListPublisher()
    service = build_service(FakeRepository(course), FakePlayer(), events)

    service.study_course(PLAN, "c1")

    states = [e.state for e in events.events]
    assert StudyState.WAITING in states
    assert StudyState.REPORTING in states

    # 每个 WAITING 都要带上预计等待时间，供 UI 倒计时
    waiting = [e for e in events.events if e.state == StudyState.WAITING]
    assert all(e.eta_seconds == 30 for e in waiting)


def test_state_sequence_per_step_is_ordered():
    """一步之内：WAITING -> REPORTING -> WAITING。"""
    course = build_course([section("s1", 30, 0)])
    events = ListPublisher()
    service = build_service(FakeRepository(course), FakePlayer(), events)

    service.study_course(PLAN, "c1")

    tick_states = [e.state for e in events.events if e.kind == EventKind.SECTION_TICK]
    # 30 秒正好一步到位：等待 -> 上报，完成后不再补发 WAITING
    assert tick_states == [
        StudyState.WAITING,
        StudyState.REPORTING,
    ]


def test_finished_state_on_completion():
    course = build_course([section("s1", 30, 0)])
    events = ListPublisher()
    service = build_service(FakeRepository(course), FakePlayer(), events)

    service.study_course(PLAN, "c1")

    finished = [e for e in events.events if e.kind == EventKind.SECTION_FINISHED]
    assert finished and finished[0].state == StudyState.FINISHED


def test_stopped_state_on_request_stop():
    course = build_course([section("s1", 100000, 0)])
    events = ListPublisher()

    class StopAfterTwo(FakePlayer):
        def record(self, session, play_time):
            result = super().record(session, play_time)
            if len(self.records) == 2:
                service.request_stop()
            return result

    player = StopAfterTwo()
    service = build_service(FakeRepository(course), player, events)
    service.study_course(PLAN, "c1")

    states = [e.state for e in events.events]
    assert StudyState.STOPPED in states


def test_progress_carries_course_and_section_indices():
    course = build_course([section("s1", 30, 0), section("s2", 30, 0)])
    events = ListPublisher()
    service = build_service(FakeRepository(course), FakePlayer(), events)

    service.study_course(PLAN, "c1")

    started = [e for e in events.events if e.kind == EventKind.SECTION_STARTED]
    assert [e.progress.section_index for e in started] == [1, 2]
    assert all(e.progress.section_total == 2 for e in started)


def test_step_seconds_must_be_positive():
    with pytest.raises(ValueError):
        StudyService(
            FakeRepository(build_course([])),
            FakePlayer(),
            ListPublisher(),
            step_seconds=0,
        )

# --------------------------------------------------------------------------- #
# 最后一步不能空等：剩余不足一个步长时只等剩余时长
# --------------------------------------------------------------------------- #


def test_final_step_waits_only_remaining_time():
    """视频总长不是步长整数倍时，最后一步只等剩余时长。

    真实现象：2738 秒的视频，已到 2730 秒时只剩 8 秒，
    早期实现仍睡满 30 秒只报 +8 秒，白等 22 秒。
    """
    course = build_course([section("s1", 68, 0)])
    service = build_service(FakeRepository(course), FakePlayer(), step_seconds=30)

    service.study_course(PLAN, "c1")

    # 30 + 30 + 8 = 68
    assert service.fake_time.value == pytest.approx(68.0, abs=0.5), (
        f"总等待 {service.fake_time.value}s，应约 68s"
    )


def test_pending_while_loop_waits_exact_remainder():
    """循环里每次等待时长不超过剩余时长。"""
    waits = []

    class RecordingTime(FakeTime):
        def sleep(self, seconds):
            waits.append(seconds)
            super().sleep(seconds)

    course = build_course([section("s1", 95, 0)])
    fake = RecordingTime(step=30)
    service = StudyService(
        FakeRepository(course),
        FakePlayer(),
        ListPublisher(),
        step_seconds=30,
        sleep=fake.sleep,
        clock=fake.clock,
    )

    service.study_course(PLAN, "c1")

    # 30 + 30 + 30 + 5
    assert waits == [30, 30, 30, 5], waits
    assert sum(waits) == 95


def test_no_extra_wait_when_total_is_multiple_of_step():
    """总时长正好是步长整数倍时，不应该多等。"""
    course = build_course([section("s1", 60, 0)])
    service = build_service(FakeRepository(course), FakePlayer(), step_seconds=30)

    service.study_course(PLAN, "c1")

    assert service.fake_time.value == pytest.approx(60.0, abs=0.5)


def test_short_section_waits_exactly_its_length():
    """比步长还短的小节，只等它自身的时长。"""
    course = build_course([section("s1", 5, 0)])
    service = build_service(FakeRepository(course), FakePlayer(), step_seconds=30)

    service.study_course(PLAN, "c1")

    assert service.fake_time.value == pytest.approx(5.0, abs=0.2)


def test_resume_mid_section_waits_only_remainder():
    """从中间续播时，也只等剩余时长。"""
    course = build_course([section("s1", 100, 70)])
    service = build_service(FakeRepository(course), FakePlayer(), step_seconds=30)

    service.study_course(PLAN, "c1")

    # 剩余 30，整好一步
    assert service.fake_time.value == pytest.approx(30.0, abs=0.5)


def test_early_wakeup_does_not_loop_forever():
    """sleep 提前醒来时不能死循环，也不能让进度落后太多。

    早期实现在 advance 为 0 时 continue，current 不动 -> 无限循环。
    """
    class EarlyTime(FakeTime):
        def sleep(self, seconds):
            # 每次只睡要求时长的 90%
            self.value += seconds * 0.9

    course = build_course([section("s1", 32, 0)])
    fake = EarlyTime(step=30)
    service = StudyService(
        FakeRepository(course),
        FakePlayer(),
        ListPublisher(),
        step_seconds=30,
        sleep=fake.sleep,
        clock=fake.clock,
    )

    report = service.study_course(PLAN, "c1")

    assert not report.failed_sections, "不应失败"
    assert report.sections[0].accepted >= 2
    # 不该跑很多轮（死循环会让它爆掉）
    assert len(service._player.records) < 10
