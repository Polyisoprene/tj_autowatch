"""课程数据仓库端口：只读查询 + 可选课程库。"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..domain.course import Course, CourseBrief, TrainPlan


@runtime_checkable
class CourseRepository(Protocol):
    # -- 计划 ------------------------------------------------------------ #

    def list_all_plans(self, *, finished: bool = False) -> list[TrainPlan]:
        """列出账号下【所有】计划（不限分类/年份）。"""
        ...

    def list_plans(self, plan_type: str, year: int) -> list[TrainPlan]:
        """按分类 + 年份列出计划。"""
        ...

    def find_plan(self, plan_type: str, plan_name: str, year: int) -> TrainPlan | None:
        ...

    # -- 已选课程 -------------------------------------------------------- #

    def list_courses(self, plan: TrainPlan, *, finished: bool) -> list[CourseBrief]:
        """列出计划下【已选】的课程。"""
        ...

    def get_course(self, plan: TrainPlan, course_id: str) -> Course:
        ...

    # -- 可选课程库 ------------------------------------------------------ #

    def list_selectable(self, plan: TrainPlan) -> list[CourseBrief]:
        """列出计划下【还可以选】的课程。"""
        ...

    def plan_progress(self, plan: TrainPlan) -> TrainPlan:
        """补全计划的必修/选修学时（列表接口不返回完整字段）。"""
        ...

    def select_course(self, plan: TrainPlan, course_id: str) -> tuple[bool, str]:
        """把一门可选课程加入计划。返回 (是否成功, 失败原因)。

        付费课程不能直接加入，需要走支付流程。
        """
        ...