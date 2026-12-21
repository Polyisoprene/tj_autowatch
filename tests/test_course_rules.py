"""课程完成判定：覆盖原 a.py 里的两个 bug。"""

from __future__ import annotations

from auto_watch.domain.course import Chapter, Course, Section


def make_section(id_, total, studied, status=""):
    return Section(id=id_, name=id_, total_seconds=total, studied_seconds=studied, status_text=status)


def test_section_completed_by_duration():
    assert make_section("a", 600, 600).is_completed
    assert not make_section("a", 600, 599).is_completed


def test_section_completed_by_status_text():
    assert make_section("a", 600, 0, "已学完").is_completed


def test_zero_total_is_not_completed():
    """total=0 不能被当成已完成（否则会跳过真实内容）。"""
    assert not make_section("a", 0, 0).is_completed


def test_remaining_seconds_never_negative():
    assert make_section("a", 600, 700).remaining_seconds == 0
    assert make_section("a", 600, 100).remaining_seconds == 500


def test_course_pending_sections_collects_all():
    """原 a.py 的 get_watch_list 只返回第一个未完成小节。"""
    course = Course(
        id="c1",
        name="c1",
        chapters=(
            Chapter(id="ch1", name="ch1", sections=(
                make_section("s1", 600, 60),
                make_section("s2", 600, 0),
            )),
            Chapter(id="ch2", name="ch2", sections=(
                make_section("s3", 600, 600),
            )),
        ),
    )
    assert [s.id for s in course.pending_sections()] == ["s1", "s2"]


def test_course_not_finished_even_if_last_section_done():
    """原 a.py 的 bug：最后一节学完就认为整门课结束。"""
    course = Course(
        id="c1",
        name="c1",
        chapters=(
            Chapter(id="ch1", name="ch1", sections=(
                make_section("s1", 600, 60),      # 未完成
                make_section("s2", 600, 600),     # 最后一节已完成
            )),
        ),
    )
    assert not course.is_finished()
    assert [s.id for s in course.pending_sections()] == ["s1"]


def test_course_finished():
    course = Course(
        id="c1",
        name="c1",
        chapters=(Chapter(id="ch1", name="ch1", sections=(make_section("s1", 600, 600),)),),
    )
    assert course.is_finished()


def test_sections_flatten_order_across_chapters():
    course = Course(
        id="c1",
        name="c1",
        chapters=(
            Chapter(id="ch1", name="ch1", sections=(make_section("a", 1, 1),)),
            Chapter(id="ch2", name="ch2", sections=(make_section("b", 1, 1), make_section("c", 1, 1))),
        ),
    )
    assert [s.id for s in course.sections] == ["a", "b", "c"]
