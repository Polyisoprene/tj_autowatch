"""TUI 测试：配置、计划、课程勾选、进度渲染。"""

from __future__ import annotations

import asyncio
import json

import pytest
from textual.widgets import DataTable, Input, Label

from auto_watch.domain.course import Chapter, Course, CourseBrief, Section, TrainPlan
from auto_watch.domain.events import EventKind, ProgressEvent, StudyState, WatchProgress
from auto_watch.tui.app import AutoWatchApp, CoursePanel, PlanPanel, format_hms


def run(coro):
    return asyncio.run(coro)


def plan_2026(**kwargs):
    base = dict(
        id="p2026", name="2026年公需科目学习计划", year=2026, category="公需科目",
        must_hours=8, optional_hours=24, finished_must_hours=0, finished_optional_hours=0,
    )
    base.update(kwargs)
    return TrainPlan(**base)


def brief(cid, name, scores=3, secs=8227, pct=0, selected=True):
    return CourseBrief(
        course_id=cid, name=name, scores=scores,
        duration_seconds=secs, learn_percent=pct, selected=selected,
    )


def test_format_hms():
    assert format_hms(0) == "00:00"
    assert format_hms(313) == "05:13"
    assert format_hms(3725) == "1:02:05"
    assert format_hms(-1) == "00:00"


def test_train_plan_progress():
    plan = plan_2026(finished_must_hours=4, finished_optional_hours=8)
    assert plan.required_hours == 32
    assert plan.earned_hours == 12
    assert round(plan.progress_percent, 1) == 37.5


def test_course_brief_duration_text():
    assert brief("a", "x", secs=8227).duration_text == "2时17分"
    assert brief("a", "x", secs=3000).duration_text == "50分"


def test_course_brief_zero_duration():
    assert brief("a", "x", secs=0).duration_text == "0分"


def test_app_loads_config(tmp_path):
    cfg = tmp_path / "config.json"
    cfg.write_text('{"username": "u1", "password": "p1"}', encoding="utf-8")

    async def scenario():
        app = AutoWatchApp(config_path=str(cfg))
        async with app.run_test(size=(130, 46)) as pilot:
            await pilot.pause()
            assert app.query_one("#input-username", Input).value == "u1"
            assert app.query_one("#input-password", Input).password is True

    run(scenario())


def test_app_shows_plans(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(130, 46)) as pilot:
            await pilot.pause()
            app._show_plans([plan_2026(), plan_2026(id="p2025", year=2025, name="2025计划")])
            await pilot.pause()
            table = app.query_one("#plan-table", DataTable)
            assert table.row_count == 2
            assert "2026" in str(table.get_row_at(0)[0])

    run(scenario())


def test_app_shows_courses_in_tabs(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(130, 46)) as pilot:
            await pilot.pause()
            pending = [brief("c1", "未完成A", pct=17), brief("c2", "未完成B")]
            finished = [brief("c3", "已完成C", pct=100)]
            selectable = [brief("s1", "可选D", selected=False)]
            app._show_courses(plan_2026(), pending, finished, selectable)
            await pilot.pause()

            assert app.query_one("#table-pending", DataTable).row_count == 2
            assert app.query_one("#table-finished", DataTable).row_count == 1
            assert app.query_one("#table-selectable", DataTable).row_count == 1

    run(scenario())


def test_toggle_checkbox(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(130, 46)) as pilot:
            await pilot.pause()
            app._show_courses(plan_2026(), [brief("c1", "课程A"), brief("c2", "课程B")], [], [])
            await pilot.pause()
            panel = app.query_one(CoursePanel)
            table = app.query_one("#table-pending", DataTable)
            table.move_cursor(row=0)
            await pilot.pause()

            panel.toggle_current()
            await pilot.pause()
            assert table.get_row_at(0)[0] == "☑"
            assert len(panel.checked_courses()) == 1

            panel.toggle_current()
            await pilot.pause()
            assert table.get_row_at(0)[0] == "☐"
            assert len(panel.checked_courses()) == 0

    run(scenario())


def test_check_all(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(130, 46)) as pilot:
            await pilot.pause()
            app._show_courses(
                plan_2026(), [brief("c1", "A"), brief("c2", "B"), brief("c3", "C")], [], []
            )
            await pilot.pause()
            panel = app.query_one(CoursePanel)
            panel.check_all_pending()
            await pilot.pause()
            assert len(panel.checked_courses()) == 3

    run(scenario())


def test_selectable_cannot_be_toggled(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(130, 46)) as pilot:
            await pilot.pause()
            app._show_courses(plan_2026(), [], [], [brief("s1", "可选"), ])
            await pilot.pause()
            panel = app.query_one(CoursePanel)
            from textual.widgets import TabbedContent

            app.query_one(TabbedContent).active = "tab-selectable"
            await pilot.pause()
            message = panel.toggle_current()
            assert "加入计划" in message

    run(scenario())


def test_progress_event_rendering(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(130, 46)) as pilot:
            await pilot.pause()
            progress = WatchProgress(
                course_index=2, course_total=3, course_name="课程X",
                section_index=1, section_total=4, section_name="小节Y",
                position_seconds=313, duration_seconds=742, reports=11,
            )
            app._handle_event(ProgressEvent(kind=EventKind.SECTION_TICK, progress=progress))
            await pilot.pause()

            assert "2/3" in str(app.query_one("#watch-title", Label).content)
            assert "1/4" in str(app.query_one("#watch-section", Label).content)
            assert "05:13" in str(app.query_one("#watch-time", Label).content)

    run(scenario())


def test_save_config(tmp_path):
    cfg = tmp_path / "config.json"

    async def scenario():
        app = AutoWatchApp(config_path=str(cfg))
        async with app.run_test(size=(130, 46)) as pilot:
            await pilot.pause()
            app.query_one("#input-username", Input).value = "newuser"
            app.query_one("#input-password", Input).value = "newpass"
            await pilot.pause()
            app.action_save()
            await pilot.pause()

    run(scenario())

    payload = json.loads(cfg.read_text(encoding="utf-8"))
    assert payload["username"] == "newuser"
    assert payload["password"] == "newpass"


def test_save_rejects_empty(tmp_path):
    cfg = tmp_path / "config.json"

    async def scenario():
        app = AutoWatchApp(config_path=str(cfg))
        async with app.run_test(size=(130, 46)) as pilot:
            await pilot.pause()
            app.action_save()
            await pilot.pause()

    run(scenario())
    assert not cfg.exists()


def test_start_without_selection_shows_hint(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(130, 46)) as pilot:
            await pilot.pause()
            app.action_start()
            await pilot.pause()
            assert "勾选" in str(app.query_one("#status").content)

    run(scenario())

def test_all_panels_visible_at_common_size(tmp_path):
    """回归测试：课程面板曾被 #top 挤到屏幕外。"""
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(147, 40)) as pilot:
            await pilot.pause()
            app._show_courses(plan_2026(), [brief("c1", "A")], [], [])
            await pilot.pause()

            height = app.size.height
            for selector in ("#plan-table", "#table-pending", "#watch-title", "#status"):
                widget = app.query_one(selector)
                assert widget.region.height > 0, f"{selector} 高度为 0"
                assert widget.region.y + widget.region.height <= height, (
                    f"{selector} 超出屏幕（y={widget.region.y}, h={widget.region.height}）"
                )

    run(scenario())


def test_courses_panel_gets_real_height(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(147, 40)) as pilot:
            await pilot.pause()
            app._show_courses(plan_2026(), [brief("c1", "A"), brief("c2", "B")], [], [])
            await pilot.pause()
            assert app.query_one("#courses").size.height >= 8

    run(scenario())


def test_focus_moves_to_plan_table_after_login(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(147, 40)) as pilot:
            await pilot.pause()
            app._show_plans([plan_2026()])
            await pilot.pause()
            assert app.focused is not None
            assert app.focused.id == "plan-table"

    run(scenario())


def test_focus_moves_to_course_table_after_load(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(147, 40)) as pilot:
            await pilot.pause()
            app._show_courses(plan_2026(), [brief("c1", "A")], [], [])
            await pilot.pause()
            assert app.focused is not None
            assert app.focused.id == "table-pending"

    run(scenario())


def test_space_key_toggles_selection(tmp_path):
    """确保空格键真的能勾选（焦点在表格上时）。"""
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(147, 40)) as pilot:
            await pilot.pause()
            app._show_courses(plan_2026(), [brief("c1", "A"), brief("c2", "B")], [], [])
            await pilot.pause()
            app.query_one("#table-pending", DataTable).move_cursor(row=0)
            await pilot.pause()

            await pilot.press("space")
            await pilot.pause()

            panel = app.query_one(CoursePanel)
            assert len(panel.checked_courses()) == 1

    run(scenario())


def test_plan_progress_column_shows_hours(tmp_path):
    """计划表的学时列应显示 earned/required，而不是 0/0。"""
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(147, 40)) as pilot:
            await pilot.pause()
            app._show_plans([plan_2026(finished_must_hours=4, finished_optional_hours=0)])
            await pilot.pause()
            row = app.query_one("#plan-table", DataTable).get_row_at(0)
            assert row[3] == "4/32"

    run(scenario())

import pytest as _pytest


@_pytest.mark.parametrize(
    "size",
    [(141, 44), (120, 36), (100, 30), (100, 26), (80, 24), (70, 20)],
)
def test_layout_never_overflows(tmp_path, size):
    """布局必须自适应：任何终端尺寸下面板都不能超出屏幕。"""
    width, height = size

    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(width, height)) as pilot:
            await pilot.pause()
            app._show_courses(plan_2026(), [brief("c1", "A"), brief("c2", "B")], [], [])
            await pilot.pause()

            for selector in ("#top", "#courses", "#watch", "#status"):
                widget = app.query_one(selector)
                bottom = widget.region.y + widget.region.height
                assert bottom <= height, (
                    f"{size}: {selector} 底边 {bottom} 超出屏幕 {height}"
                )
                assert widget.region.height > 0, f"{size}: {selector} 高度为 0"

    run(scenario())


def test_narrow_screen_hides_account_panel(tmp_path):
    """窄屏应自动收起账号栏，把空间让给课程表。"""
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            assert app.query_one("#left").display is False

    run(scenario())


def test_wide_screen_shows_account_panel(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            assert app.query_one("#left").display is True

    run(scenario())


def test_short_screen_hides_watch_details(tmp_path):
    """矮屏应隐藏观看区的次要行，避免撑破布局。"""
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 20)) as pilot:
            await pilot.pause()
            assert app.query_one("#watch-meta").display is False
            assert app.query_one("#watch-section").display is False

    run(scenario())


def test_tall_screen_shows_all_watch_details(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            assert app.query_one("#watch-meta").display is True
            assert app.query_one("#watch-section").display is True

    run(scenario())


def test_courses_get_growth_on_taller_screen(tmp_path):
    """更高的终端应该给课程表更多行。"""
    async def scenario():
        small = AutoWatchApp(config_path=str(tmp_path / "a.json"))
        async with small.run_test(size=(120, 26)) as pilot:
            await pilot.pause()
            small._show_courses(plan_2026(), [brief("c1", "A")], [], [])
            await pilot.pause()
            small_h = small.query_one("#courses").region.height

        large = AutoWatchApp(config_path=str(tmp_path / "b.json"))
        async with large.run_test(size=(120, 44)) as pilot:
            await pilot.pause()
            large._show_courses(plan_2026(), [brief("c1", "A")], [], [])
            await pilot.pause()
            large_h = large.query_one("#courses").region.height

        assert large_h > small_h, f"高屏 {large_h} 应大于矮屏 {small_h}"

    run(scenario())

@_pytest.mark.parametrize("size", [(141, 44), (120, 36), (100, 30), (100, 26), (80, 24)])
def test_buttons_not_clipped_by_panel(tmp_path, size):
    """按钮的底边不能被 #left 的下边框吃掉（layout-checker 报告的问题）。"""
    width, height = size

    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(width, height)) as pilot:
            await pilot.pause()
            left = app.query_one("#left")
            if not left.display:
                return
            left_region = left.region
            for selector in ("#btn-save", "#btn-login"):
                region = app.query_one(selector).region
                bottom = region.y + region.height
                assert bottom <= left_region.y + left_region.height, (
                    f"{size}: {selector} 底边 {bottom} 超出 #left 底边 "
                    f"{left_region.y + left_region.height}（按钮会被裁）"
                )

    run(scenario())


@_pytest.mark.parametrize("size", [(141, 44), (120, 36), (100, 30), (100, 26), (80, 24)])
def test_inputs_not_clipped(tmp_path, size):
    """密码框必须完整显示（三行都在面板内）。"""
    width, height = size

    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(width, height)) as pilot:
            await pilot.pause()
            left = app.query_one("#left")
            if not left.display:
                # 窄屏收起账号栏，输入框不显示是预期行为
                return
            left_region = left.region
            for selector in ("#input-username", "#input-password"):
                region = app.query_one(selector).region
                assert region.height == 3, f"{size}: {selector} 高度 {region.height} != 3"
                assert region.y + region.height <= left_region.y + left_region.height

    run(scenario())


@_pytest.mark.parametrize("size", [(141, 44), (120, 36), (100, 30), (100, 26), (80, 24), (70, 20)])
def test_no_virtual_canvas_overflow(tmp_path, size):
    """虚拟画布不能大于实际屏幕，否则出现滚动条/内容出屏。"""
    width, height = size

    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(width, height)) as pilot:
            await pilot.pause()
            virtual_w, virtual_h = app.screen.virtual_size
            assert virtual_w <= width, f"{size}: 虚拟宽 {virtual_w} > 屏幕宽 {width}"
            assert virtual_h <= height, f"{size}: 虚拟高 {virtual_h} > 屏幕高 {height}"

    run(scenario())


@_pytest.mark.parametrize("size", [(141, 44), (120, 36), (100, 30), (100, 26), (80, 24)])
def test_status_bar_stays_on_screen(tmp_path, size):
    """状态栏不能被挤到屏幕外，也不能和 Footer 重叠。"""
    width, height = size

    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(width, height)) as pilot:
            await pilot.pause()
            status = app.query_one("#status").region
            footer = app.query_one("Footer").region
            assert status.y < height, f"{size}: 状态栏 y={status.y} 出屏（屏高 {height}）"
            assert status.y != footer.y, f"{size}: 状态栏与 Footer 重叠于 y={status.y}"

    run(scenario())


@_pytest.mark.parametrize("size", [(141, 44), (120, 36), (100, 30)])
def test_no_blank_below_plan_table(tmp_path, size):
    """计划表下方不应有大片空白（改动前的 #top 会预留 40% 高度）。"""
    width, height = size

    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(width, height)) as pilot:
            await pilot.pause()
            plans = [
                TrainPlan(id=f"p{i}", name=f"计划{i}", year=2026 - i, category="公需科目")
                for i in range(5)
            ]
            app._show_plans(plans)
            await pilot.pause()

            right = app.query_one("#right").region
            table = app.query_one("#plan-table").region
            blank = (right.y + right.height) - (table.y + table.height)
            assert blank <= 2, (
                f"{size}: 计划表下方空白 {blank} 行（#right 底 {right.y+right.height}，"
                f"表格底 {table.y+table.height}）"
            )

    run(scenario())

# --------------------------------------------------------------------------- #
# 学习时长解析与学时计算（code-reviewer 报告的 S1-1）
# --------------------------------------------------------------------------- #


def test_parse_duration_formats():
    from auto_watch.adapters.gp_course_api import parse_duration

    assert parse_duration("02:17:07") == 2 * 3600 + 17 * 60 + 7
    assert parse_duration("01:39:31") == 1 * 3600 + 39 * 60 + 31
    assert parse_duration("45:00") == 45 * 60
    assert parse_duration("") == 0
    assert parse_duration(None) == 0
    assert parse_duration("-") == 0
    assert parse_duration("abc") == 0


def test_to_plan_reads_snake_case_hours():
    """trainplan/list 返回的是 min_must / max_opt，不是 minMust / maxOpt。

    读错字段名会让学时恒为 0，计划表显示 0/0。
    """
    from auto_watch.adapters.gp_course_api import GpCourseApi

    item = {
        "id": "p1",
        "name": "2026 计划",
        "year": "2026",
        "publishType": "公需科目",
        "min_must": "8.00",
        "max_opt": "0.00",
        "assess_value": "32.00",
        "finishMustHours": "4.0",
        "finishOptHours": "6.0",
    }
    plan = GpCourseApi._to_plan(item)

    assert plan.must_hours == 8.0
    # max_opt 是 0，选修应由 assess_value - min_must 推导
    assert plan.optional_hours == 24.0
    assert plan.required_hours == 32.0
    assert plan.finished_must_hours == 4.0
    assert plan.finished_optional_hours == 6.0
    assert plan.earned_hours == 10.0


def test_to_plan_prefers_explicit_max_opt():
    from auto_watch.adapters.gp_course_api import GpCourseApi

    item = {"id": "p", "name": "x", "year": "2026",
            "min_must": "8", "max_opt": "24", "assess_value": "32"}
    assert GpCourseApi._to_plan(item).optional_hours == 24.0


def test_to_plan_handles_camel_case():
    from auto_watch.adapters.gp_course_api import GpCourseApi

    item = {"id": "p", "name": "x", "year": "2026",
            "minMust": "8", "maxOpt": "24"}
    plan = GpCourseApi._to_plan(item)
    assert plan.must_hours == 8.0
    assert plan.optional_hours == 24.0


def test_to_plan_missing_fields_is_zero_not_crash():
    from auto_watch.adapters.gp_course_api import GpCourseApi

    plan = GpCourseApi._to_plan({"id": "p", "name": "x"})
    assert plan.must_hours == 0.0
    assert plan.optional_hours == 0.0
    assert plan.progress_percent == 0.0


# --------------------------------------------------------------------------- #
# TUI：计划与课程错配防护（code-reviewer 报告的 S1-2）
# --------------------------------------------------------------------------- #


def test_start_blocked_when_plan_switched(tmp_path):
    """课程属于计划A，却选中计划B 时按 s，必须拦住。"""
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            plan_a = plan_2026(id="planA", name="计划A")
            plan_b = plan_2026(id="planB", name="计划B", year=2025)
            app._show_plans([plan_a, plan_b])
            await pilot.pause()

            app._show_courses(plan_a, [brief("cA", "A课")], [], [])
            await pilot.pause()
            app.query_one(CoursePanel).check_all_pending()

            # 把光标移到 B（只看不加载）
            app.query_one("#plan-table", DataTable).move_cursor(row=1)
            await pilot.pause()

            app.action_start()
            await pilot.pause()

            status = str(app.query_one("#status").content)
            assert "计划已切换" in status, f"未拦住错配，状态是：{status}"

    run(scenario())


def test_start_allowed_when_plan_matches(tmp_path):
    """计划一致时不应误报；没有勾选课程时提示勾选。"""
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            plan = plan_2026()
            app._show_plans([plan])
            await pilot.pause()
            app._show_courses(plan, [brief("c1", "课")], [], [])
            await pilot.pause()
            app.action_start()
            await pilot.pause()
            status = str(app.query_one("#status").content)
            assert "勾选" in status

    run(scenario())


def test_course_panel_records_plan_id(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app._show_courses(plan_2026(id="XYZ"), [brief("c1", "课")], [], [])
            await pilot.pause()
            assert app.query_one(CoursePanel).plan_id == "XYZ"

    run(scenario())


# --------------------------------------------------------------------------- #
# 跨线程事件投递不能阻塞（code-reviewer 报告的 S1-3）
# --------------------------------------------------------------------------- #


def test_publish_from_thread_does_not_block(tmp_path):
    """后台线程 publish 不应阻塞（曾用 call_from_thread 会死等 UI）。"""
    import threading
    import time

    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()

            done = threading.Event()

            def worker():
                app.publish(
                    ProgressEvent(
                        kind=EventKind.SECTION_TICK,
                        progress=WatchProgress(position_seconds=10, duration_seconds=100),
                    )
                )
                done.set()

            thread = threading.Thread(target=worker, daemon=True)
            start = time.monotonic()
            thread.start()
            thread.join(timeout=3)
            elapsed = time.monotonic() - start

            assert done.is_set(), "publish 阻塞了后台线程"
            assert elapsed < 2, f"publish 耗时 {elapsed:.1f}s，疑似阻塞"
            await pilot.pause()

    run(scenario())

# --------------------------------------------------------------------------- #
# 付费课程与考试标记
# --------------------------------------------------------------------------- #


def test_course_brief_paid_detection():
    assert CourseBrief(course_id="a", name="x", class_fee=15.0).is_paid
    assert not CourseBrief(course_id="a", name="x", class_fee=0.0).is_paid


def test_course_brief_fee_text():
    assert CourseBrief(course_id="a", name="x", class_fee=0.0).fee_text == "免费"
    assert CourseBrief(course_id="a", name="x", class_fee=15.0).fee_text == "15元"
    assert CourseBrief(course_id="a", name="x", class_fee=12.5).fee_text == "12.50元"


def test_to_brief_reads_fee_and_exam():
    from auto_watch.adapters.gp_course_api import GpCourseApi

    item = {
        "courseId": "c1",
        "courseName": "某课",
        "scores": "3.00",
        "duration": "02:17:07",
        "classFee": "15.00",
        "enableExam": "1",
    }
    brief = GpCourseApi._to_brief(item, selected=False)
    assert brief.class_fee == 15.0
    assert brief.is_paid
    assert brief.requires_exam


def test_to_brief_free_course():
    from auto_watch.adapters.gp_course_api import GpCourseApi

    item = {"courseId": "c", "courseName": "免费课", "scores": "3",
            "classFee": "0.00", "enableExam": "0"}
    brief = GpCourseApi._to_brief(item, selected=True)
    assert not brief.is_paid
    assert not brief.requires_exam


def test_selectable_table_shows_fee_and_lock(tmp_path):
    """可选课程表要显示费用，付费课用 🔒 标记。"""
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            paid = brief("s1", "付费课", selected=False)
            paid = CourseBrief(course_id="s1", name="付费课", scores=3,
                               duration_seconds=8000, selected=False,
                               class_fee=15.0, requires_exam=True)
            free = CourseBrief(course_id="s2", name="免费课", scores=3,
                               duration_seconds=8000, selected=False, class_fee=0.0)
            app._show_courses(plan_2026(), [], [], [paid, free])
            await pilot.pause()

            table = app.query_one("#table-selectable", DataTable)
            row_paid = [str(c) for c in table.get_row_at(0)]
            row_free = [str(c) for c in table.get_row_at(1)]

            assert row_paid[0] == "🔒", f"付费课应显示锁标记，实际 {row_paid[0]}"
            assert "15元" in row_paid[4]
            assert row_paid[5] == "需考试"
            assert row_free[0] == "＋"
            assert row_free[4] == "免费"

    run(scenario())


def test_paid_course_cannot_be_added(tmp_path):
    """付费课程按 a 必须被拦住，不能发起选课请求。"""
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            paid = CourseBrief(course_id="s1", name="付费课", scores=3,
                               duration_seconds=8000, selected=False, class_fee=15.0)
            app._show_courses(plan_2026(), [], [], [paid])
            await pilot.pause()

            from textual.widgets import TabbedContent

            app.query_one(TabbedContent).active = "tab-selectable"
            app.query_one("#table-selectable", DataTable).focus()
            app.query_one("#table-selectable", DataTable).move_cursor(row=0)
            await pilot.pause()

            app.action_add_course()
            await pilot.pause()

            status = str(app.query_one("#status").content)
            assert "需要付费" in status, f"付费课未被拦住，状态：{status}"
            assert "15元" in status

    run(scenario())


def test_pending_table_shows_exam_flag(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            course = CourseBrief(course_id="c1", name="必修课", scores=3,
                                 duration_seconds=8000, requires_exam=True)
            app._show_courses(plan_2026(), [course], [], [])
            await pilot.pause()
            row = [str(c) for c in app.query_one("#table-pending", DataTable).get_row_at(0)]
            assert row[5] == "需考试"
            assert row[0] == "☐"

    run(scenario())

# --------------------------------------------------------------------------- #
# 活动指示器：区分「正在学习」「正在上报」「卡住」
# --------------------------------------------------------------------------- #


def _state_text(app):
    from textual.widgets import Label

    return str(app.query_one("#watch-state", Label).content)


@_pytest.mark.parametrize(
    "state,expect",
    [
        (StudyState.OPENING, "打开播放页"),
        (StudyState.REPORTING, "正在上报"),
        (StudyState.FINISHED, "已完成"),
        (StudyState.FAILED, "上报失败"),
        (StudyState.STOPPED, "已手动停止"),
    ],
)
def test_state_indicator_text(tmp_path, state, expect):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app._handle_event(
                ProgressEvent(kind=EventKind.SECTION_TICK, state=state)
            )
            await pilot.pause()
            assert expect in _state_text(app)

    run(scenario())


def test_waiting_shows_countdown(tmp_path):
    """等待时必须显示倒计时，让人知道还要等多久。"""
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app._handle_event(
                ProgressEvent(
                    kind=EventKind.SECTION_TICK,
                    state=StudyState.WAITING,
                    eta_seconds=30,
                )
            )
            await pilot.pause()
            text = _state_text(app)
            assert "正在学习" in text
            assert "30s" in text
            assert "green" in text

    run(scenario())


def test_countdown_decreases_over_time(tmp_path):
    """倒计时必须随时间递减，证明指示器是活的。

    用 panel.clock 注入假时钟：只影响 WatchPanel，不碰全局 time，
    否则会破坏 textual 的事件循环定时器（曾导致测试卡死）。
    """
    async def scenario():
        from auto_watch.tui.app import WatchPanel

        fake_now = {"value": 5000.0}

        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            panel = app.query_one(WatchPanel)
            panel.clock = lambda: fake_now["value"]

            panel.update_state(StudyState.WAITING, eta_seconds=30)
            await pilot.pause()
            first = _state_text(app)

            fake_now["value"] += 20.0
            panel._render_state()
            await pilot.pause()
            later = _state_text(app)

            assert "30s" in first, f"初始倒计时不对：{first}"
            assert "10s" in later, f"倒计时没递减：{later}"

    run(scenario())


def test_stall_detection_turns_red(tmp_path):
    """等待远超预计时间时，必须提示可能卡住。"""
    async def scenario():
        from auto_watch.tui.app import WatchPanel

        fake_now = {"value": 1000.0}

        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            panel = app.query_one(WatchPanel)
            panel.clock = lambda: fake_now["value"]

            panel.update_state(StudyState.WAITING, eta_seconds=5)
            await pilot.pause()

            # 前进 60 秒，远超 eta * STALL_FACTOR(1.8)
            fake_now["value"] += 60.0
            panel._render_state()
            await pilot.pause()

            text = _state_text(app)
            assert "可能卡住" in text, f"未触发卡住提示：{text}"
            assert "red" in text

    run(scenario())


def test_idle_shows_nothing(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            assert _state_text(app) == ""

    run(scenario())


def test_watch_panel_has_state_label(tmp_path):
    async def scenario():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            from textual.widgets import Label

            label = app.query_one("#watch-state", Label)
            assert label is not None
            # 状态行必须在进度条上方，紧挨小节名
            bar = app.query_one("#watch-bar")
            assert label.region.y < bar.region.y

    run(scenario())

# --------------------------------------------------------------------------- #
# 窗口尺寸变化：课程框不能被压缩到看不见内容，也不能溢出
# --------------------------------------------------------------------------- #


@_pytest.mark.parametrize(
    "sizes",
    [
        [(141, 44), (100, 30), (100, 26), (80, 24), (141, 44)],
        [(141, 50), (120, 38), (100, 26), (141, 44)],
        [(100, 26), (80, 24), (70, 20)],
    ],
)
def test_resize_keeps_course_rows_visible(tmp_path, sizes):
    """拉动窗口后，课程表必须始终能看到至少一行课程（不能被压成 0）。"""
    async def real():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=sizes[0]) as pilot:
            await pilot.pause()
            courses = [brief(f"c{i:02d}", f"课程{i:02d}") for i in range(20)]
            app._show_courses(plan_2026(), courses, [], [])
            await pilot.pause()

            for width, height in sizes:
                await pilot.resize_terminal(width, height)
                await pilot.pause()
                await asyncio.sleep(0.05)
                await pilot.pause()

                table = app.query_one("#table-pending", DataTable)
                visible = table.size.height - 1  # 去掉表头
                assert visible >= 1, (
                    f"{width}x{height}: 课程表只能显示 {visible} 行"
                )

    run(real())


@_pytest.mark.parametrize(
    "sizes",
    [
        [(141, 44), (120, 38), (100, 30), (100, 26), (80, 24)],
        [(100, 30), (141, 50), (100, 26), (141, 44)],
    ],
)
def test_resize_never_overflows(tmp_path, sizes):
    """任意拉动窗口后都不能出现虚拟画布大于屏幕（否则出滚动条/内容出屏）。"""
    async def real():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=sizes[0]) as pilot:
            await pilot.pause()
            courses = [brief(f"c{i:02d}", f"课程{i:02d}") for i in range(20)]
            app._show_courses(plan_2026(), courses, [], [])
            await pilot.pause()

            for width, height in sizes:
                await pilot.resize_terminal(width, height)
                await pilot.pause()
                await asyncio.sleep(0.05)
                await pilot.pause()

                vw, vh = app.screen.virtual_size
                assert vw <= width, f"{width}x{height}: 虚拟宽 {vw} 溢出"
                assert vh <= height, f"{width}x{height}: 虚拟高 {vh} 溢出"

    run(real())


def test_resize_preserves_selection_and_cursor(tmp_path):
    """调整窗口不能丢失已勾选的课程和光标位置。"""
    async def real():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            courses = [brief(f"c{i:02d}", f"课程{i:02d}") for i in range(20)]
            app._show_courses(plan_2026(), courses, [], [])
            await pilot.pause()

            table = app.query_one("#table-pending", DataTable)
            table.move_cursor(row=10)
            await pilot.pause()
            app.action_toggle()
            table.move_cursor(row=12)
            await pilot.pause()
            app.action_toggle()
            await pilot.pause()

            checked_before = len(app.query_one(CoursePanel).checked_courses())

            for width, height in [(100, 30), (80, 24), (141, 44)]:
                await pilot.resize_terminal(width, height)
                await pilot.pause()
                await asyncio.sleep(0.05)
                await pilot.pause()

                assert len(app.query_one(CoursePanel).checked_courses()) == checked_before, (
                    f"{width}x{height}: 勾选丢失"
                )
                assert table.cursor_row == 12, (
                    f"{width}x{height}: 光标从 12 变成 {table.cursor_row}"
                )

    run(real())


@_pytest.mark.parametrize("height", [44, 34, 30, 26, 22, 20])
def test_minimum_course_rows_by_height(tmp_path, height):
    """高屏至少 3~5 行，矮屏至少 1 行，绝不出现 0 行。"""
    async def real():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(120, height)) as pilot:
            await pilot.pause()
            courses = [brief(f"c{i:02d}", f"课程{i:02d}") for i in range(20)]
            app._show_courses(plan_2026(), courses, [], [])
            await pilot.pause()

            table = app.query_one("#table-pending", DataTable)
            visible = table.size.height - 1
            assert visible >= 1, f"高度 {height}: 只能显示 {visible} 行"
            if height >= 30:
                assert visible >= 3, f"高度 {height}: 只显示 {visible} 行，应至少 3 行"

    run(real())

# --------------------------------------------------------------------------- #
# 每次上报后自动刷新课程进度
# --------------------------------------------------------------------------- #


class _ProgressRepo:
    """每次 get_course 返回递增的真实进度。"""

    def __init__(self, step_seconds=600):
        self.calls = 0
        self.step_seconds = step_seconds

    def get_course(self, plan, course_id):
        self.calls += 1
        studied = min(8000, 1000 + self.calls * self.step_seconds)
        return Course(
            id=course_id,
            name="课程一",
            chapters=(
                Chapter(
                    id="ch1", name="第一章",
                    sections=(
                        Section(id="s1", name="第1节",
                                total_seconds=8000, studied_seconds=studied),
                    ),
                ),
            ),
        )

    def list_courses(self, plan, *, finished, with_progress=False):
        return [
            CourseBrief(course_id="c1", name="课程一", scores=3,
                        duration_seconds=8000, learn_percent=0.0),
            CourseBrief(course_id="c2", name="课程二", scores=3,
                        duration_seconds=8000, learn_percent=0.0),
        ]

    def plan_progress(self, plan):
        return plan


def _progress_event(course_id="c1", position=100):
    return ProgressEvent(
        kind=EventKind.SECTION_TICK,
        progress=WatchProgress(
            course_id=course_id, course_index=1, course_total=2,
            course_name="课程一", section_index=1, section_total=3,
            section_name="第1节", position_seconds=position,
            duration_seconds=8000, reports=1,
        ),
        state=StudyState.WAITING,
        eta_seconds=30,
    )


def test_progress_updates_after_report(tmp_path):
    """每次上报后，课程表里的进度列必须跟着变。"""
    async def real():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            app._repository = _ProgressRepo()
            app._show_courses(
                plan_2026(),
                [brief("c1", "课程一"), brief("c2", "课程二")],
                [], [],
            )
            await pilot.pause()

            table = app.query_one("#table-pending", DataTable)
            before = str(table.get_row_at(0)[4])

            app._handle_event(_progress_event())
            # 等后台线程查详情 + UI 消费队列
            for _ in range(60):
                await asyncio.sleep(0.05)
                await pilot.pause()
                if str(table.get_row_at(0)[4]) != before:
                    break

            after = str(table.get_row_at(0)[4])
            assert after != before, f"进度没更新，仍是 {after}"
            assert "%" in after

    run(real())


def test_progress_refresh_keeps_cursor_and_checks(tmp_path):
    """刷新进度不能丢失光标位置和已勾选状态。"""
    async def real():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            app._repository = _ProgressRepo()
            app._show_courses(
                plan_2026(),
                [brief("c1", "课程一"), brief("c2", "课程二"), brief("c3", "课程三")],
                [], [],
            )
            await pilot.pause()

            table = app.query_one("#table-pending", DataTable)
            table.move_cursor(row=1)
            await pilot.pause()
            app.action_toggle()
            table.move_cursor(row=2)
            await pilot.pause()

            app._handle_event(_progress_event())
            # 等后台刷新线程把结果放进队列，再让 UI 消费
            for _ in range(50):
                await asyncio.sleep(0.02)
                if not app._refresh_inflight and app._event_queue.empty():
                    break
                await pilot.pause()
            await pilot.pause()

            assert table.cursor_row == 2, f"光标丢了：{table.cursor_row}"
            assert len(app.query_one(CoursePanel).checked_courses()) == 1

    run(real())


def test_refresh_skipped_when_inflight(tmp_path):
    """上一次刷新没完成时不应再发请求（避免请求堆积）。"""
    async def real():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            repo = _ProgressRepo()
            app._repository = repo
            app._show_courses(plan_2026(), [brief("c1", "课程一")], [], [])
            await pilot.pause()

            app._refresh_inflight = True
            app._handle_event(_progress_event())
            await asyncio.sleep(0.3)
            await pilot.pause()
            assert repo.calls == 0, "inflight 为真时不应再拉取"

    run(real())


def test_update_course_progress_changes_only_progress(tmp_path):
    """增量刷新只改进度列，其它列保持原值。"""
    async def real():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            app._show_courses(
                plan_2026(),
                [CourseBrief(course_id="c1", name="课程一", scores=3,
                             duration_seconds=8000, learn_percent=0.0,
                             teacher="某老师", requires_exam=True)],
                [], [],
            )
            await pilot.pause()

            panel = app.query_one(CoursePanel)
            table = app.query_one("#table-pending", DataTable)
            before = [str(c) for c in table.get_row_at(0)]

            # 小节级进度：已学 3360 / 总 8000 = 42%
            panel.update_course_progress("c1", studied=3360, total=8000)
            await pilot.pause()
            after = [str(c) for c in table.get_row_at(0)]

            assert after[4] == "42.0%", after[4]
            assert after[1] == before[1]   # 名称
            assert after[5] == before[5]   # 考试标记
            assert after[6] == before[6]   # 教师

    run(real())


def test_real_percent_prefers_section_data():
    """有小节数据时用真实进度，没有时退回 learnPercent。"""
    no_detail = CourseBrief(course_id="c1", name="x", learn_percent=0.0)
    assert no_detail.progress_text == "0%"
    assert not no_detail.has_detail

    finished_flag = CourseBrief(course_id="c2", name="y", learn_percent=100.0)
    assert finished_flag.progress_text == "100%"

    with_detail = CourseBrief(
        course_id="c3", name="z", learn_percent=0.0,
        studied_seconds=330, total_seconds=8378,
    )
    assert with_detail.has_detail
    assert abs(with_detail.real_percent - 3.938) < 0.01
    assert with_detail.progress_text == "3.9%"


def test_update_course_progress_ignores_zero_total(tmp_path):
    """总时长为 0 时不应更新，避免除零和错误显示。"""
    async def real():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            app._show_courses(plan_2026(), [brief("c1", "课程一")], [], [])
            await pilot.pause()

            panel = app.query_one(CoursePanel)
            table = app.query_one("#table-pending", DataTable)
            before = str(table.get_row_at(0)[4])

            assert panel.update_course_progress("c1", studied=10, total=0) is False
            await pilot.pause()
            assert str(table.get_row_at(0)[4]) == before

    run(real())


def test_progress_event_carries_course_id(tmp_path):
    """进度事件必须带 course_id，否则 UI 无法定位要刷新的行。"""
    from auto_watch.services.study_service import StudyService

    course = Course(
        id="c1", name="课程",
        chapters=(Chapter(id="ch", name="ch", sections=(
            Section(id="s1", name="s1", total_seconds=30, studied_seconds=0),
        )),),
    )

    class Repo:
        def get_course(self, plan, cid):
            return course

        def list_courses(self, plan, *, finished):
            return []

        def find_plan(self, *a):
            return None

        def list_plans(self, *a):
            return []

    class Player:
        def open(self, plan, cid, sec):
            from auto_watch.domain.playback import PlaybackSession

            return PlaybackSession(token="tok-0001", start_seconds=0, total_seconds=30)

        def record(self, session, play_time):
            from auto_watch.domain.playback import RecordResult

            return RecordResult(accepted=True, next_token=session.token)

        def select_next(self, *a):
            return None

    from auto_watch.adapters.event_publishers import ListPublisher
    from auto_watch.domain.course import TrainPlan

    events = ListPublisher()
    service = StudyService(
        Repo(), Player(), events,
        step_seconds=30, sleep=lambda _s: None,
        clock=lambda: 30.0,
    )
    service.study_course(TrainPlan(id="p", name="计划"), "c1")

    with_progress = [e for e in events.events if e.progress is not None]
    assert with_progress, "没有进度事件"
    assert all(e.progress.course_id == "c1" for e in with_progress)

# --------------------------------------------------------------------------- #
# 学完的课程必须从未完成挪到已完成
# --------------------------------------------------------------------------- #


def test_finished_course_moves_to_finished_tab(tmp_path):
    """进度到 100% 时，课程要从未完成移到已完成。

    真实现象：截图里「人工智能通识」显示 100.0%，
    却仍然留在「未完成」标签页，用户以为没学完。
    """
    async def real():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            app._show_courses(
                plan_2026(),
                [
                    brief("c1", "课程一"),
                    brief("c2", "课程二"),
                ],
                [],
                [],
            )
            await pilot.pause()

            panel = app.query_one(CoursePanel)
            assert len(panel._pending) == 2
            assert len(panel._finished) == 0

            # 课程一学完：8227/8227
            panel.update_course_progress("c1", studied=8227, total=8227)
            await pilot.pause()

            assert len(panel._pending) == 1, "学完的应从未完成移除"
            assert len(panel._finished) == 1, "学完的应进入已完成"
            assert panel._pending[0].course_id == "c2"
            assert panel._finished[0].course_id == "c1"

            # 未完成表里不该再有 c1
            table = app.query_one("#table-pending", DataTable)
            assert table.row_count == 1

            # 已完成表里应该有
            finished = app.query_one("#table-finished", DataTable)
            assert finished.row_count == 1

    run(real())


def test_partial_progress_stays_pending(tmp_path):
    """没学完的课程不能被误挪走。"""
    async def real():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            app._show_courses(plan_2026(), [brief("c1", "课程一")], [], [])
            await pilot.pause()

            panel = app.query_one(CoursePanel)
            panel.update_course_progress("c1", studied=210, total=8166)
            await pilot.pause()

            assert len(panel._pending) == 1, "没学完不该被挪走"
            assert len(panel._finished) == 0
            assert abs(panel._pending[0].real_percent - 2.57) < 0.1

    run(real())


def test_finished_course_removed_from_checked(tmp_path):
    """学完后要从勾选集合里去掉，避免下次学习还带着它。"""
    async def real():
        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            app._show_courses(plan_2026(), [brief("c1", "课程一")], [], [])
            await pilot.pause()

            panel = app.query_one(CoursePanel)
            table = app.query_one("#table-pending", DataTable)
            table.move_cursor(row=0)
            await pilot.pause()
            app.action_toggle()
            await pilot.pause()
            assert any(c.course_id == "c1" for c in panel.checked_courses())
            assert "c1" in panel._checked

            panel.update_course_progress("c1", studied=100, total=100)
            await pilot.pause()

            assert "c1" not in panel._checked, "学完的应从勾选里去掉"
            assert not any(c.course_id == "c1" for c in panel.checked_courses())

    run(real())


def test_tab_labels_show_counts(tmp_path):
    """标签页要显示数量，让人看到课程被挪走了。"""
    async def real():
        from textual.widgets import TabbedContent

        app = AutoWatchApp(config_path=str(tmp_path / "none.json"))
        async with app.run_test(size=(141, 44)) as pilot:
            await pilot.pause()
            app._show_courses(
                plan_2026(),
                [brief("c1", "课程一"), brief("c2", "课程二")],
                [brief("c3", "课程三")],
                [],
            )
            await pilot.pause()

            tabs = app.query_one(TabbedContent)
            assert "2" in str(tabs.get_tab("tab-pending").label.plain)
            assert "1" in str(tabs.get_tab("tab-finished").label.plain)

            panel = app.query_one(CoursePanel)
            panel.update_course_progress("c1", studied=500, total=500)
            await pilot.pause()

            assert "1" in str(tabs.get_tab("tab-pending").label.plain)
            assert "2" in str(tabs.get_tab("tab-finished").label.plain)

    run(real())
