"""TUI：账号配置 + 计划选择 + 课程勾选 + 实时观看进度。

布局：
    ┌─ 账号 ────────────────┐┌─ 计划 ────────────────────────────┐
    │ 用户名 [________]     ││ ▸ 2026 公需科目  [0/32学时]       │
    │ 密码   [________]     ││   2025 公需科目  [8/8学时]        │
    │ [保存] [登录]         ││                                    │
    └───────────────────────┘└────────────────────────────────────┘
    ┌─ 课程（可多选） ───────────────────────────────────────────┐
    │ ☑ 党的二十届四中全会...  3学分 2时17分 17%                │
    │ ☐ 人工智能通识...        2学分 2时19分  0%                │
    │ ☐ [可选] DeepSeek...     1学分 0时54分                    │
    └────────────────────────────────────────────────────────────┘
    ┌─ 正在观看 ─────────────────────────────────────────────────┐
    │ 课程 1/3  党的二十届四中全会...                            │
    │ 小节 1/3  第一章...    ███████░░░░░ 45%  5:12 / 12:22     │
    └────────────────────────────────────────────────────────────┘

勾选后按 s 开始学习，q 退出。
"""

from __future__ import annotations

import queue
import threading
import time
from pathlib import Path

from textual.app import App, ComposeResult
from textual.containers import Grid, Horizontal, Vertical
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    ProgressBar,
    Static,
    TabbedContent,
    TabPane,
)

from ..adapters.event_publishers import MultiPublisher
from ..domain.course import CourseBrief, TrainPlan
from ..domain.errors import CaptchaError, CredentialsError
from ..domain.events import EventKind, ProgressEvent, StudyState, WatchProgress


def format_hms(seconds: int) -> str:
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_fee(course: CourseBrief) -> str:
    """价格显示：付费标红提示，免费显示「免费」。"""
    return course.fee_text


def format_hours(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return f"{value:.1f}"


class ConfigForm(Static):
    """账号输入。"""

    def compose(self) -> ComposeResult:
        yield Label("账号", classes="title")
        with Horizontal(classes="row"):
            yield Label("用户名", classes="field")
            yield Input(placeholder="用户名", id="input-username")
        with Horizontal(classes="row"):
            yield Label("密码", classes="field")
            yield Input(placeholder="密码", password=True, id="input-password")
        with Grid(classes="buttons"):
            yield Button("保存", id="btn-save")
            yield Button("登录", id="btn-login", variant="success")

    def load_values(self, username: str, password: str) -> None:
        self.query_one("#input-username", Input).value = username
        self.query_one("#input-password", Input).value = password

    def read_values(self) -> tuple[str, str]:
        return (
            self.query_one("#input-username", Input).value.strip(),
            self.query_one("#input-password", Input).value,
        )


class PlanPanel(Static):
    """计划列表，选中后加载课程。"""

    def compose(self) -> ComposeResult:
        yield Label("计划", classes="title")
        yield DataTable(id="plan-table", cursor_type="row", zebra_stripes=True)

    def on_mount(self) -> None:
        table = self.query_one("#plan-table", DataTable)
        table.add_columns("年份", "分类", "计划名称", "学时进度")

    def load_plans(self, plans: list[TrainPlan]) -> None:
        table = self.query_one("#plan-table", DataTable)
        table.clear()
        self._plans = plans
        for plan in plans:
            progress = f"{format_hours(plan.earned_hours)}/{format_hours(plan.required_hours)}"
            table.add_row(
                str(plan.year or ""),
                plan.category or "",
                plan.name,
                progress,
                key=plan.id,
            )

    _plans: list[TrainPlan] = []

    def selected_plan(self) -> TrainPlan | None:
        table = self.query_one("#plan-table", DataTable)
        if table.cursor_row is None or not self._plans:
            return None
        index = table.cursor_row
        if 0 <= index < len(self._plans):
            return self._plans[index]
        return None


class CoursePanel(Static):
    """课程列表，可多选。"""

    def compose(self) -> ComposeResult:
        yield Label("课程（空格勾选）", classes="title")
        with TabbedContent():
            with TabPane("未完成", id="tab-pending"):
                yield DataTable(id="table-pending", cursor_type="row", zebra_stripes=True)
            with TabPane("已完成", id="tab-finished"):
                yield DataTable(id="table-finished", cursor_type="row", zebra_stripes=True)
            with TabPane("可选的课", id="tab-selectable"):
                yield DataTable(id="table-selectable", cursor_type="row", zebra_stripes=True)

    def on_mount(self) -> None:
        for table_id in ("#table-pending", "#table-finished"):
            table = self.query_one(table_id, DataTable)
            table.add_columns("", "课程名称", "学时", "时长", "进度", "考试", "教师")
        self.query_one("#table-selectable", DataTable).add_columns(
            "", "课程名称", "学时", "时长", "费用", "考试", "教师"
        )

        self._pending: list[CourseBrief] = []
        self._finished: list[CourseBrief] = []
        self._selectable: list[CourseBrief] = []
        self._checked: set[str] = set()

    _pending: list[CourseBrief] = []
    _finished: list[CourseBrief] = []
    _selectable: list[CourseBrief] = []
    _checked: set[str] = set()
    plan_id: str = ""
    """当前课程列表属于哪个计划；用于防止「计划已切换但课程没重载」的错配。"""

    def load(
        self,
        pending: list[CourseBrief],
        finished: list[CourseBrief],
        selectable: list[CourseBrief],
        plan_id: str = "",
    ) -> None:
        self.plan_id = plan_id
        self._pending = pending
        self._finished = finished
        self._selectable = selectable

        table = self.query_one("#table-pending", DataTable)
        table.clear()
        for course in pending:
            table.add_row(*self._row_cells(course, "☑" if course.course_id in self._checked else "☐"),
                          key=course.course_id)

        table = self.query_one("#table-finished", DataTable)
        table.clear()
        for course in finished:
            table.add_row(*self._row_cells(course, "✔", percent_note="100%"),
                          key=course.course_id)

        table = self.query_one("#table-selectable", DataTable)
        table.clear()
        for course in selectable:
            # 付费课程用 🔒 标记，提示需要先付费
            mark = "🔒" if course.is_paid else "＋"
            table.add_row(*self._row_cells(course, mark, percent_note=course.fee_text),
                          key=course.course_id)

        # 标签页上显示数量，一眼能看出「学完的挪走了」
        self._update_tab_labels()

    def update_course_progress(
        self, course_id: str, studied: int, total: int
    ) -> bool:
        """更新单门课程的真实进度（小节已学 / 总时长）。

        课程学完后要把它从「未完成」挪到「已完成」，
        否则会出现「显示 100% 却还留在未完成」的怪现象。
        返回是否真的更新了。
        """
        if total <= 0:
            return False

        for index, old in enumerate(self._pending):
            if old.course_id != course_id:
                continue

            new = CourseBrief(
                course_id=old.course_id,
                name=old.name,
                learn_percent=old.learn_percent,
                scores=old.scores,
                duration_seconds=old.duration_seconds,
                studied_seconds=studied,
                total_seconds=total,
                selected=old.selected,
                teacher=old.teacher,
                class_fee=old.class_fee,
                requires_exam=old.requires_exam,
            )

            if new.real_percent >= 100.0:
                self._move_to_finished(new)
            else:
                table = self.query_one("#table-pending", DataTable)
                try:
                    # 第 5 列（索引 4）是「进度」
                    table.update_cell_at((index, 4), new.progress_text)
                except Exception:
                    return False
                self._pending[index] = new
            return True
        return False

    def _move_to_finished(self, course: CourseBrief) -> None:
        """把学完的课程从未完成移到已完成，并刷新角标。"""
        self._pending = [c for c in self._pending if c.course_id != course.course_id]
        self._finished = [course] + [
            c for c in self._finished if c.course_id != course.course_id
        ]
        self._checked.discard(course.course_id)
        self._refresh_pending()
        self._refresh_finished()

    def replace_pending(self, briefs: list[CourseBrief]) -> int:
        """用新的课程数据替换未完成列表，但保留光标与勾选。

        只更新进度列、不改行顺序，避免光标跳动。
        """
        table = self.query_one("#table-pending", DataTable)
        incoming = {b.course_id: b for b in briefs}
        updated = 0

        for index, old in enumerate(self._pending):
            new = incoming.get(old.course_id)
            if new is None:
                continue
            try:
                table.update_cell_at((index, 4), new.progress_text)
                updated += 1
            except Exception:
                pass
            self._pending[index] = new

        return updated

    @staticmethod
    def _row_cells(course: CourseBrief, mark: str, percent_note: str | None = None) -> list:
        """生成一行表格内容。

        已选课程显示学习进度；可选课程显示费用（percent_note 传入）。
        """
        percent = percent_note if percent_note is not None else course.progress_text
        return [
            mark,
            course.name,
            format_hours(course.scores),
            course.duration_text,
            percent,
            "需考试" if course.requires_exam else "—",
            course.teacher,
        ]

    def _active_table_id(self) -> str:
        """当前激活标签页对应的表格选择器。"""
        active = self.query_one(TabbedContent).active
        return {
            "tab-pending": "#table-pending",
            "tab-finished": "#table-finished",
            "tab-selectable": "#table-selectable",
        }.get(active or "", "#table-pending")

    def focus_active_table(self) -> None:
        """把焦点交给当前标签页的表格（切页后调用）。"""
        try:
            table = self.query_one(self._active_table_id(), DataTable)
            table.focus()
        except Exception:
            pass

    def toggle_current(self) -> str:
        """勾选/取消当前行，返回提示信息。"""
        active = self.query_one(TabbedContent).active
        if active == "tab-selectable":
            return "可选课程需要先「加入计划」（按 a）"

        table_id = self._active_table_id()
        table = self.query_one(table_id, DataTable)
        courses = self._pending if active == "tab-pending" else self._finished
        if table.cursor_row is None or not courses:
            return ""
        index = table.cursor_row
        if not (0 <= index < len(courses)):
            return ""
        course = courses[index]
        if active == "tab-finished":
            return "该课程已完成"
        if course.course_id in self._checked:
            self._checked.discard(course.course_id)
            mark = "☐"
        else:
            self._checked.add(course.course_id)
            mark = "☑"
        # 整表重绘，避免依赖 ColumnKey
        self._refresh_pending()
        return f"{mark} {course.name}"

    def _refresh_pending(self) -> None:
        """按当前 _checked 重绘未完成课程表（保留光标位置）。"""
        table = self.query_one("#table-pending", DataTable)
        row = table.cursor_row
        table.clear()
        for course in self._pending:
            table.add_row(*self._row_cells(course, "☑" if course.course_id in self._checked else "☐"),
                          key=course.course_id)
        if row is not None and table.row_count:
            table.move_cursor(row=min(row, table.row_count - 1))
        self._update_tab_labels()

    def _refresh_finished(self) -> None:
        """重绘已完成课程表（保留光标位置）。"""
        table = self.query_one("#table-finished", DataTable)
        row = table.cursor_row
        table.clear()
        for course in self._finished:
            table.add_row(*self._row_cells(course, "✔", percent_note="100%"),
                          key=course.course_id)
        if row is not None and table.row_count:
            table.move_cursor(row=min(row, table.row_count - 1))
        self._update_tab_labels()

    def _update_tab_labels(self) -> None:
        """让标签页上的数量跟着变，用户能立刻看到课程被挪走了。"""
        labels = {
            "tab-pending": f"未完成 {len(self._pending)}",
            "tab-finished": f"已完成 {len(self._finished)}",
            "tab-selectable": f"可选的课 {len(self._selectable)}",
        }
        try:
            tabs = self.query_one(TabbedContent)
            for tab_id, label in labels.items():
                tab = tabs.get_tab(tab_id)
                if tab is not None:
                    tab.label = label
        except Exception:
            # 标签页结构变化不应影响主流程
            pass

    def current_selectable(self) -> CourseBrief | None:
        """取「可选的课」里当前光标所在课程。

        以聚焦的表格或激活标签页为准，避免用户明明点了可选页却被拒绝。
        """
        if not self._selectable:
            return None
        focused = self.app.focused
        on_selectable_table = (
            isinstance(focused, DataTable) and focused.id == "table-selectable"
        )
        active = self.query_one(TabbedContent).active
        if not on_selectable_table and active != "tab-selectable":
            return None
        table = self.query_one("#table-selectable", DataTable)
        index = table.cursor_row
        if index is None:
            return self._selectable[0] if self._selectable else None
        if 0 <= index < len(self._selectable):
            return self._selectable[index]
        return None

    def checked_courses(self) -> list[CourseBrief]:
        return [c for c in self._pending if c.course_id in self._checked]

    def clear_checks(self) -> None:
        self._checked.clear()

    def check_all_pending(self) -> None:
        for course in self._pending:
            self._checked.add(course.course_id)
        self._refresh_pending()


class WatchPanel(Static):
    """实时观看进度。

    除了进度条，还必须有「活动指示」：
    进度条每 30 秒才动一次，中间这段时间光看进度条无法判断是
    「正常等待」「正在上报」还是「已经卡死」。
    所以这里由 UI 自己的时钟驱动一个状态行 + 倒计时，不依赖上报事件。
    """

    #: 超过这个倍数的预计等待时间就标红，提示可能卡住
    STALL_FACTOR = 1.8

    def compose(self) -> ComposeResult:
        yield Label("尚未开始", id="watch-title")
        yield Label("", id="watch-section")
        yield Label("", id="watch-state")
        yield ProgressBar(total=100, show_eta=False, id="watch-bar")
        yield Label("", id="watch-time")
        yield Label("", id="watch-meta")

    #: 可注入的时钟，测试用假时钟避免依赖真实时间
    clock = staticmethod(time.monotonic)

    def on_mount(self) -> None:
        self._state: StudyState = StudyState.IDLE
        self._last_event_at: float = 0.0
        self._eta: int = 0
        self._frame: int = 0
        self.set_interval(0.25, self._tick)

    # -- 外部更新 -------------------------------------------------------- #

    def update_progress(self, progress: WatchProgress | None) -> None:
        if progress is None:
            return
        self.query_one("#watch-title", Label).update(
            f"课程 {progress.course_index}/{progress.course_total}  {progress.course_name}"
            if progress.course_total > 1
            else (progress.course_name or "—")
        )
        self.query_one("#watch-section", Label).update(
            f"小节 {progress.section_index}/{progress.section_total}  {progress.section_name}"
        )
        self.query_one("#watch-bar", ProgressBar).update(progress=progress.percent)
        self.query_one("#watch-time", Label).update(
            f"{format_hms(progress.position_seconds)} / {format_hms(progress.duration_seconds)}"
            f"    剩余 {format_hms(progress.remaining_seconds)}"
        )
        self.query_one("#watch-meta", Label).update(
            f"已上报 {progress.reports} 次    本小节共 {format_hms(progress.duration_seconds)}"
        )

    def update_state(self, state: StudyState, eta_seconds: int = 0) -> None:
        """收到状态事件时调用（记录时间点，由 _tick 负责渲染）。"""
        self._state = state
        self._eta = eta_seconds
        self._last_event_at = self.clock()
        self._render_state()

    # -- 内部：由 UI 时钟驱动 -------------------------------------------- #

    def _tick(self) -> None:
        self._frame += 1
        self._render_state()

    def _spinner(self) -> str:
        frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
        return frames[self._frame % len(frames)]

    def _elapsed(self) -> float:
        if self._last_event_at <= 0:
            return 0.0
        return self.clock() - self._last_event_at

    def _render_state(self) -> None:
        try:
            label = self.query_one("#watch-state", Label)
        except Exception:
            return

        state = self._state
        elapsed = self._elapsed()

        if state == StudyState.IDLE:
            label.update("")
            return

        if state == StudyState.WAITING:
            # 关键指标：已经等了多久 / 预计还要等多久
            remaining = max(0, self._eta - int(elapsed))
            if remaining > 0 and elapsed <= self._eta * self.STALL_FACTOR:
                label.update(
                    f"[green]{self._spinner()} 正在学习[/green]"
                    f"  下次同步 {remaining}s 后（已等待 {int(elapsed)}s）"
                )
            else:
                # 超过预计时间太多，或倒计时该到却没有任何新事件
                label.update(
                    f"[bold red]⚠ 可能卡住[/bold red]"
                    f"  已 {int(elapsed)}s 没有进展（预计 {self._eta}s）"
                )
            return

        if state == StudyState.REPORTING:
            label.update(f"[cyan]{self._spinner()} 正在上报学时…[/cyan]")
            return

        if state == StudyState.OPENING:
            label.update(f"[cyan]{self._spinner()} 正在打开播放页…[/cyan]")
            return

        if state == StudyState.FINISHED:
            label.update("[green]✔ 本节已完成[/green]")
            return

        if state == StudyState.FAILED:
            label.update("[bold red]✘ 上报失败，已停止[/bold red]")
            return

        if state == StudyState.STOPPED:
            label.update("[yellow]■ 已手动停止[/yellow]")
            return

class _StatusMessage:
    """后台线程要显示一条状态消息。"""

    __slots__ = ("text",)

    def __init__(self, text: str) -> None:
        self.text = text


class _CourseProgress:
    """后台线程查到的单门课程真实进度。"""

    __slots__ = ("course_id", "studied", "total")

    def __init__(self, course, *, studied: int, total: int) -> None:
        self.course_id = course.id
        self.studied = studied
        self.total = total


class AutoWatchApp(App):
    """主界面。"""

    def __init__(self, *args, **kwargs) -> None:
        from .. import __version__

        super().__init__(*args, **kwargs)
        self.TITLE = f"AutoWatch {__version__}"

    CSS = """
    Screen { layout: vertical; overflow: hidden; }

    /* 上区：按内容高度（计划表最多 8 行），剩余空间全给课程区 */
    /* 上区可以被压缩（矮屏时优先牺牲它） */
    #top { height: auto; max-height: 12; min-height: 0; }
    #left { width: 34; border: round $primary; padding: 0 1; height: auto; max-height: 12; }
    #left Horizontal { width: 100%; height: auto; }
    #right { width: 1fr; border: round $accent; margin-left: 1; padding: 0 1; height: auto; max-height: 12; }
    #plan-table { height: auto; max-height: 8; min-height: 2; }

    /* 课程区吃掉剩余空间，保底高度由 _apply_compact 按屏幕高度动态设置
       （内容构成：边框2 + 标题1 + 标签栏2 + 表头1 + N行课程）。
       默认保底 9 行 = 可见 3 行课程；矮屏时下调，避免顶出屏幕。 */
    #courses { height: 1fr; min-height: 9; border: round $success; margin-top: 1; padding: 0 1; }

    /* 观看区按内容高度，最多 6 行 */
    /* 观看区同样可压缩，但活动指示行始终保留 */
    #watch { height: auto; max-height: 8; min-height: 0; border: round $warning; margin-top: 1; padding: 0 1; overflow: hidden; }

    .title { text-style: bold; color: $accent; }

    /* 每行 = Label + Input，Input 自带边框需要 3 行 */
    .row { height: 3; }
    .field { width: 7; height: 3; content-align: right middle; padding-right: 1; }
    .row Input { width: 1fr; height: 3; }

    /* 按钮行：Grid 两列等分，宽度绑定父容器，不会撑破 */
    .buttons { height: 3; width: 100%; grid-size: 2 1; grid-columns: 1fr 1fr; grid-gutter: 0 1; }
    .buttons Button { width: 100%; height: 3; margin: 0; }

    DataTable { height: 1fr; }

    #watch-title { text-style: bold; }
    #watch-state { height: 1; }
    #watch-section { color: $text-muted; }
    #watch-time { text-style: bold; }
    #watch-meta { color: $text-muted; }
    #status { color: $text-muted; height: 1; }
    """

    BINDINGS = [
        ("q", "quit", "退出"),
        ("tab", "focus_next", "下一区"),
        ("shift+tab", "focus_previous", "上一区"),
        ("space", "toggle", "勾选"),
        ("a", "add_course", "加入计划"),
        ("s", "start", "开始学习"),
        ("x", "stop", "停止"),
        ("c", "check_all", "全选未完成"),
        ("l", "login", "登录"),
    ]

    def __init__(self, config_path: str = "config.json") -> None:
        super().__init__()
        self.config_path = Path(config_path)
        self._repository = None
        self._player = None
        self._transport = None
        self._service = None
        self._worker: threading.Thread | None = None
        self._status = ""
        # 后台线程 -> UI 线程的事件队列（不触碰 textual 内部锁）
        self._event_queue: queue.Queue = queue.Queue()
        self._refresh_inflight = False
        self._current_plan: TrainPlan | None = None

    # -- 布局 ------------------------------------------------------------ #

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="top"):
            with Vertical(id="left"):
                yield ConfigForm()
            with Vertical(id="right"):
                yield PlanPanel()
        with Vertical(id="courses"):
            yield CoursePanel()
        with Vertical(id="watch"):
            yield WatchPanel()
        yield Static("", id="status")
        yield Footer()

    def on_resize(self, event) -> None:
        """根据终端尺寸自适应：窄屏收起账号栏，矮屏隐藏次要信息。"""
        self._apply_compact(event.size)

    def _apply_compact(self, size) -> None:
        width, height = size.width, size.height
        # 窄屏（<100 列）收起账号栏，把空间让给课程表
        try:
            self.query_one("#left").display = width >= 100
        except Exception:
            pass
        # ---- 高度预算 ----
        # 固定开销：Header 1 + Footer 1 + status 1 = 3
        # 上区(top) 与观看区(watch) 都可压缩，课程区(courses) 优先保底。
        # 目标：先满足课程区保底，再用剩下的分给上区和观看区。
        # 固定开销：Header 1 + Footer 1 + status 1 + 两个 margin-top = 5
        available = max(6, height - 5)

        # 课程区保底（含边框2 + 标题1 + 标签2 + 表头1 = 6 行固定开销）
        if available >= 26:
            course_min = 10      # 4 行课程
        elif available >= 20:
            course_min = 9       # 3 行课程
        elif available >= 16:
            course_min = 8       # 2 行课程
        else:
            course_min = 7       # 1 行课程
        course_min = min(course_min, available - 6)

        # 观看区：边框2 + 标题1 + 状态1 + 进度条1 = 5 行最小
        watch_min = 5
        # 上区取剩下的，下限 4 行（边框2 + 标题1 + 一行内容）
        top_budget = available - course_min - watch_min
        top_budget = max(4, min(12, top_budget))

        try:
            self.query_one("#top").styles.max_height = top_budget
        except Exception:
            pass
        try:
            self.query_one("#courses").styles.min_height = course_min
        except Exception:
            pass
        try:
            self.query_one("#watch").styles.max_height = (
                available - course_min - top_budget
            )
        except Exception:
            pass

        # 观看区按优先级裁减内容，避免矮屏被内容撑破。
        # 注意 #watch-state（活动指示）优先保留——它决定用户能否判断
        # 是在学习还是卡住了，比小节名重要。
        #   高 >= 30: 全部显示
        #   26-29   : 去掉 meta
        #   22-25   : 再去掉 section
        #   < 22    : 只留标题 + 状态 + 进度条
        for selector, threshold in (
            ("#watch-meta", 31),
            ("#watch-section", 28),
            ("#watch-time", 24),
        ):
            try:
                self.query_one(selector).display = height >= threshold
            except Exception:
                pass

    def on_mount(self) -> None:
        # 每 100ms 消费一次后台线程投递的进度事件
        self.set_interval(0.1, self._drain_events)
        self._apply_compact(self.size)
        config = self._load_config()
        if config:
            self.query_one(ConfigForm).load_values(
                config.credentials.username, config.credentials.password
            )
            self._set_status("已读取配置，点「登录」加载计划")
        else:
            self._set_status("请填写用户名和密码后点「保存」")

    def _set_status(self, message: str) -> None:
        self._status = message
        try:
            self.query_one("#status", Static).update(message)
        except Exception:
            pass

    # -- 事件订阅（后台线程 -> UI） -------------------------------------- #

    def publish(self, event: ProgressEvent) -> None:
        """作为 EventPublisher 被业务层调用（可能来自后台线程）。

        实现要点：后台线程只往 queue.Queue 塞一个对象，绝不触碰 textual
        的内部锁。call_from_thread 会阻塞到 UI 处理完，post_message 在
        跨线程时也可能卡住数秒，都会拖死学习线程。
        """
        if threading.current_thread() is threading.main_thread():
            self._handle_event(event)
            return
        self._event_queue.put_nowait(event)

    def _drain_events(self) -> None:
        """由 UI 线程定时器调用，消费后台线程投递的消息。"""
        while True:
            try:
                item = self._event_queue.get_nowait()
            except queue.Empty:
                return
            try:
                if isinstance(item, _CourseProgress):
                    self.query_one(CoursePanel).update_course_progress(
                        item.course_id, item.studied, item.total
                    )
                elif isinstance(item, _StatusMessage):
                    self._set_status(item.text)
                else:
                    self._handle_event(item)
            except Exception:
                pass

    def _handle_event(self, event: ProgressEvent) -> None:
        panel = self.query_one(WatchPanel)
        if event.progress is not None:
            panel.update_progress(event.progress)
            # 每次上报都刷新课程表里对应课程的进度
            self._refresh_course_progress(event.progress)
        # 状态与进度分开处理：即使没有新进度，也要更新「是否在活动」
        panel.update_state(event.state, event.eta_seconds)
        if event.message:
            self._set_status(event.message)
        if event.kind == EventKind.ALL_FINISHED:
            self._worker = None
            self._set_status("全部结束")

    def _refresh_course_progress(self, progress: WatchProgress) -> None:
        """每次上报后刷新课程表的进度列。

        做法：后台线程向服务端拉一次未完成课程列表（服务端返回的
        learnPercent 才是准确值），拿到后只更新「进度」这一列。
        不重建表格，所以光标、滚动、勾选都不会丢。

        上报间隔是 30 秒，所以这里最多每 30 秒发一次请求，开销可接受。
        上一次刷新还没完成时直接跳过，避免请求堆积。
        """
        if not progress.course_id:
            return
        if self._refresh_inflight:
            return

        self._refresh_inflight = True

        def worker():
            try:
                plan = self._current_plan
                repository = self._repository
                if plan is None or repository is None:
                    return
                # 列表接口的 learnPercent 只有 0/100，必须查详情才能拿到
                # 小节级真实进度。这里只查当前这门课，避免每次上报都
                # 把所有课程详情拉一遍。
                course = repository.get_course(plan, progress.course_id)
                total = course.total_seconds
                if total > 0:
                    self._event_queue.put_nowait(
                        _CourseProgress(
                            course,
                            studied=course.studied_seconds,
                            total=total,
                        )
                    )
            except Exception:
                pass
            finally:
                self._refresh_inflight = False

        self._refresh_inflight = True
        threading.Thread(target=worker, daemon=True).start()

    # -- 配置 ------------------------------------------------------------ #

    def _load_config(self):
        from ..config import AppConfig

        return AppConfig.try_from_file(self.config_path)

    def _build_config(self):
        from dataclasses import replace

        from ..config import AppConfig
        from ..domain.models import Credentials

        username, password = self.query_one(ConfigForm).read_values()
        if not username.strip():
            self._set_status("用户名不能为空")
            return None
        if not password:
            self._set_status("密码不能为空")
            return None
        base = self._load_config()
        if base is None:
            base = AppConfig(credentials=Credentials(username=username, password=password))
        return replace(base).with_credentials(username, password)

    # -- 动作 ------------------------------------------------------------ #

    def action_save(self) -> None:
        config = self._build_config()
        if config is None:
            return
        config.save(self.config_path)
        self._set_status(f"配置已保存到 {self.config_path}")

    def action_login(self) -> None:
        config = self._build_config()
        if config is None:
            return
        config.save(self.config_path)
        self._set_status("正在登录...")
        self._worker = threading.Thread(target=self._do_login, args=(config,), daemon=True)
        self._worker.start()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-save":
            self.action_save()
        elif event.button.id == "btn-login":
            self.action_login()

    def action_toggle(self) -> None:
        panel = self.query_one(CoursePanel)
        # 焦点可能停在标签栏或输入框，先归位到当前页表格
        focused = self.focused
        if not isinstance(focused, DataTable) or focused.id not in (
            "table-pending", "table-finished", "table-selectable"
        ):
            panel.focus_active_table()
        message = panel.toggle_current()
        if message:
            self._set_status(message)

    def action_check_all(self) -> None:
        self.query_one(CoursePanel).check_all_pending()
        self._set_status("已勾选全部未完成课程")

    def action_add_course(self) -> None:
        panel = self.query_one(CoursePanel)
        course = panel.current_selectable()
        if course is None:
            self._set_status("请在「可选的课」标签页选中一门课再按 a")
            return

        # 付费课程不能直接加入：平台要求先下单支付
        if course.is_paid:
            self._set_status(
                f"「{course.name[:20]}」需要付费 {course.fee_text}，无法直接加入。"
                f"请在网页端下单购买后再学习"
            )
            return

        plan = self.query_one(PlanPanel).selected_plan()
        if plan is None or self._repository is None:
            self._set_status("请先登录并选择一个计划")
            return
        self._set_status(f"正在加入：{course.name}")
        self._worker = threading.Thread(
            target=self._do_select_course, args=(plan, course), daemon=True
        )
        self._worker.start()

    def action_start(self) -> None:
        panel = self.query_one(CoursePanel)
        checked = panel.checked_courses()
        if not checked:
            self._set_status("还没有勾选课程。在「未完成」里按空格勾选，或按 c 全选")
            return
        plan = self.query_one(PlanPanel).selected_plan()

        # 防御（不依赖登录）：课程列表必须属于当前选中的计划，否则会把
        # A 计划的课程挂到 B 计划的 trainplanId 上报，造成错误记录。
        loaded_plan_id = panel.plan_id
        if plan is not None and loaded_plan_id and loaded_plan_id != plan.id:
            self._set_status(
                "计划已切换，课程列表还是上一个计划的。请先回车重新加载课程"
            )
            return

        if plan is None or self._repository is None:
            self._set_status("请先登录并选择一个计划")
            return

        if self._worker and self._worker.is_alive():
            self._set_status("任务进行中，按 x 停止")
            return
        self._worker = threading.Thread(
            target=self._do_study, args=(plan, checked), daemon=True
        )
        self._worker.start()

    def on_unmount(self) -> None:
        """退出时释放连接池，避免句柄泄漏。"""
        transport = self._transport
        self._transport = None
        if transport is not None:
            try:
                transport.close()
            except Exception:
                pass

    def action_stop(self) -> None:
        if self._service is not None:
            self._service.request_stop()
            self._set_status("已请求停止，当前步结束后退出")

    # -- 后台任务 -------------------------------------------------------- #

    def _do_login(self, config) -> None:
        from ..__main__ import build_transport, login_and_build

        def report(record) -> None:
            # 验证码会重试，把过程显示出来，别让用户以为是密码错
            self._post_status(
                f"验证码第 {record.index} 次未通过，正在换图重试…"
            )

        try:
            self._transport = build_transport()
            _token, repository, player = login_and_build(
                config, self._transport, ocr_engine="template", on_attempt=report
            )
            self._repository = repository
            self._player = player
            plans = repository.list_all_plans()
            # 列表接口不返回必修/选修学时，逐个补全（失败不影响主流程）
            enriched = []
            for plan in plans:
                try:
                    enriched.append(repository.plan_progress(plan))
                except Exception:
                    enriched.append(plan)
            self.call_from_thread(self._show_plans, enriched)
        except CaptchaError as exc:
            self._post_status(
                f"登录失败：验证码连续多次没通过（不是密码问题）。{exc}"
            )
        except CredentialsError as exc:
            self._post_status(f"登录失败：账号或密码不正确（{exc}）")
        except Exception as exc:
            self._post_status(f"登录失败：{exc}")
        finally:
            self._worker = None

    def _post_status(self, message: str) -> None:
        """从工作线程安全地更新状态栏。

        直接用 call_from_thread 在部分环境下会阻塞，
        统一走事件队列由 UI 定时器消费。
        """
        self._event_queue.put_nowait(_StatusMessage(message))

    def _show_plans(self, plans: list[TrainPlan]) -> None:
        self.query_one(PlanPanel).load_plans(plans)
        # 焦点移到计划表，让方向键/回车立刻可用
        table = self.query_one("#plan-table", DataTable)
        table.focus()
        if table.row_count:
            table.move_cursor(row=0)
        self._set_status(f"登录成功，共 {len(plans)} 个计划。选中计划后按回车加载课程")

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id != "plan-table":
            return
        plan = self.query_one(PlanPanel).selected_plan()
        if plan is None or self._repository is None:
            return
        self._set_status(f"正在加载《{plan.name}》的课程...")
        self._worker = threading.Thread(target=self._do_load_courses, args=(plan,), daemon=True)
        self._worker.start()

    def _do_load_courses(self, plan: TrainPlan) -> None:
        try:
            # 补全必修/选修学时（列表接口不返回这些字段）
            plan = self._repository.plan_progress(plan)
            pending = self._repository.list_courses(
                plan, finished=False, with_progress=True
            )
            finished = self._repository.list_courses(plan, finished=True)
            selectable = self._repository.list_selectable(plan)
            self.call_from_thread(self._show_courses, plan, pending, finished, selectable)
        except Exception as exc:
            self.call_from_thread(self._set_status, f"加载课程失败：{exc}")
        finally:
            self._worker = None

    def _show_courses(self, plan, pending, finished, selectable) -> None:
        self._current_plan = plan
        self.query_one(CoursePanel).load(pending, finished, selectable, plan_id=plan.id)
        # 焦点移到未完成课程表
        try:
            self.query_one("#table-pending", DataTable).focus()
        except Exception:
            pass
        self._set_status(
            f"《{plan.name}》未完成 {len(pending)} 门，已完成 {len(finished)} 门，"
            f"可选 {len(selectable)} 门"
        )

    def _do_select_course(self, plan: TrainPlan, course: CourseBrief) -> None:
        try:
            ok, reason = self._repository.select_course(plan, course.course_id)
            if ok:
                self.call_from_thread(self._set_status, f"已加入：{course.name}，正在刷新...")
                pending = self._repository.list_courses(
                    plan, finished=False, with_progress=True
                )
                finished = self._repository.list_courses(plan, finished=True)
                selectable = self._repository.list_selectable(plan)
                self.call_from_thread(self._show_courses, plan, pending, finished, selectable)
            else:
                self.call_from_thread(
                    self._set_status, f"加入失败：{course.name}（{reason}）"
                )
        except Exception as exc:
            self.call_from_thread(self._set_status, f"加入失败：{exc}")
        finally:
            self._worker = None

    def _do_study(self, plan: TrainPlan, courses: list[CourseBrief]) -> None:
        from ..services.study_service import StudyService

        try:
            service = StudyService(
                repository=self._repository,
                player=self._player,
                events=MultiPublisher([self]),
                step_seconds=30,
            )
            self._service = service
            total = len(courses)
            for index, course in enumerate(courses, 1):
                if service._stop:
                    break
                self.call_from_thread(
                    self._set_status, f"[{index}/{total}] 开始学习：{course.name}"
                )
                try:
                    service.study_course(plan, course.course_id)
                except Exception as exc:
                    self.call_from_thread(self._set_status, f"{course.name} 失败：{exc}")
            self.call_from_thread(self._set_status, "学习结束")
        except Exception as exc:
            self.call_from_thread(self._set_status, f"学习出错：{exc}")
        finally:
            self._worker = None
            self._service = None