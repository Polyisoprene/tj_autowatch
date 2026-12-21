"""gp 主站的课程数据适配器。

接口来自前端 bundle 与真实请求验证：
    GET  /gp6/lms/stu/trainplan/list                         计划列表
    GET  /gp6/lms/stu/trainplan/trainplanClassifys           计划分类树
    GET  /gp6/lms/stu/trainplanCourseHandle/selected_course  已选课程
    GET  /gp6/lms/stu/trainplanCourseHandle/ableSelect_course 可选课程库
    POST /gp6/lms/stu/trainplanCourseHandle/selectCourse     选课
    GET  /gp6/lms/stu/course/courseDetail                    课程详情
"""

from __future__ import annotations

import uuid

from ..domain.course import Chapter, Course, CourseBrief, Section, TrainPlan
from ..domain.errors import ApiError, CourseNotFound
from ..ports.http_transport import HttpTransport

PLAN_TYPES = {
    "公需课": "77_8",
    "专业课": "77_11",
    "职业资格": "77_25",
}

PLATFORM_ID = 77


def _to_int(value: object, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _to_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def parse_duration(text: object) -> int:
    """'02:29:20' 或 '01:39:31' -> 秒。"""
    parts_text = str(text or "").strip()
    if not parts_text or parts_text in ("None", "-"):
        return 0
    pieces = parts_text.split(":")
    try:
        numbers = [int(p) for p in pieces]
    except ValueError:
        return 0
    if len(numbers) == 3:
        return numbers[0] * 3600 + numbers[1] * 60 + numbers[2]
    if len(numbers) == 2:
        return numbers[0] * 60 + numbers[1]
    if len(numbers) == 1:
        return numbers[0]
    return 0


class GpCourseApi:
    """实现 CourseRepository 协议。"""

    PLAN_LIST = "/gp6/lms/stu/trainplan/list"
    PLAN_CLASSIFY = "/gp6/lms/stu/trainplan/trainplanClassifys"
    SELECTED = "/gp6/lms/stu/trainplanCourseHandle/selected_course"
    ABLE_SELECT = "/gp6/lms/stu/trainplanCourseHandle/ableSelect_course"
    SELECT_COURSE = "/gp6/lms/stu/trainplanCourseHandle/selectCourse"
    COURSE_DETAIL = "/gp6/lms/stu/course/courseDetail"

    def __init__(self, transport: HttpTransport, token: str) -> None:
        self._transport = transport
        self._token = token

    # -- 内部 ------------------------------------------------------------ #

    def _headers(self) -> dict:
        return {"hrttoken": self._token}

    @staticmethod
    def _unwrap(payload: dict) -> dict:
        if str(payload.get("code")) != "0":
            raise ApiError(
                str(payload.get("msg") or payload.get("message") or "code=" + str(payload.get("code")))
            )
        return payload.get("data") or {}

    def _get(self, path: str, params: dict) -> dict:
        return self._unwrap(
            self._transport.get(
                path, params={**params, "t": str(uuid.uuid4())}, headers=self._headers()
            ).json()
        )

    @staticmethod
    def _plan_type_key(plan_type: str) -> str:
        key = plan_type.strip()
        if key not in PLAN_TYPES:
            raise ValueError("未知的课程类型 " + repr(plan_type) + "，可选：" + "、".join(PLAN_TYPES))
        return PLAN_TYPES[key]

    @staticmethod
    def _first(item: dict, *keys: str) -> object:
        """按顺序取第一个存在的键，兼容 camelCase / snake_case 两种命名。"""
        for key in keys:
            value = item.get(key)
            if value is not None and value != "":
                return value
        return None

    @classmethod
    def _to_plan(cls, item: dict, category: str = "") -> TrainPlan:
        """把列表接口的一条记录转成 TrainPlan。

        注意：trainplan/list 返回的是 snake_case（min_must / max_opt），
        而 planProgressVo 用的是 camelCase（mustAssess / optAssess）。
        这里两种都兼容，否则学时恒为 0。
        """
        return TrainPlan(
            id=str(item.get("id")),
            name=str(item.get("name") or ""),
            year=_to_int(cls._first(item, "year")) or None,
            category=category
            or str(
                cls._first(item, "publishType", "qualificationType", "publish_type") or ""
            ),
            must_hours=_to_float(
                cls._first(item, "min_must", "minMust", "mustAssess")
            ),
            # 列表接口的 max_opt 常为 0，真正的总要求是 assess_value；
            # 选修 = assess_value - min_must（实测 2026: 32 - 8 = 24）
            optional_hours=max(
                0.0,
                _to_float(cls._first(item, "max_opt", "maxOpt", "optAssess"))
                or (
                    _to_float(cls._first(item, "assess_value", "assessValue"))
                    - _to_float(cls._first(item, "min_must", "minMust", "mustAssess"))
                ),
            ),
            finished_must_hours=_to_float(
                cls._first(item, "finishMustHours", "finish_must_hours")
            ),
            finished_optional_hours=_to_float(
                cls._first(item, "finishOptHours", "finish_opt_hours")
            ),
        )

    @staticmethod
    def _to_brief(item: dict, *, selected: bool) -> CourseBrief:
        return CourseBrief(
            course_id=str(item.get("courseId")),
            name=str(item.get("courseName") or ""),
            learn_percent=_to_float(item.get("learnPercent")),
            scores=_to_float(item.get("scores")),
            duration_seconds=parse_duration(item.get("duration")),
            selected=selected,
            teacher=str(item.get("teacherName") or ""),
            class_fee=_to_float(item.get("classFee")),
            # enableExam=1 表示这门课学完还要考试
            requires_exam=str(item.get("enableExam")) == "1",
        )

    # -- 计划 ------------------------------------------------------------ #

    def list_all_plans(self, *, finished: bool = False) -> list[TrainPlan]:
        """空参数查询，拿到账号下所有计划（不限分类与年份）。"""
        data = self._get(
            self.PLAN_LIST,
            {
                "isFinish": 1 if finished else 0,
                "pageSize": 100,
                "curPage": 1,
                "trainplanType": "",
                "trainplanTypeId": "",
                "year": "",
                "sortIsYear": 0,
                "planName": "",
                "platformId": PLATFORM_ID,
            },
        )
        return [self._to_plan(item) for item in data.get("listData") or []]

    def list_plans(self, plan_type: str, year: int) -> list[TrainPlan]:
        data = self._get(
            self.PLAN_LIST,
            {
                "isFinish": 0,
                "pageSize": 100,
                "curPage": 1,
                "trainplanType": self._plan_type_key(plan_type),
                "trainplanTypeId": "",
                "year": year,
                "sortIsYear": 0,
                "planName": "",
                "platformId": PLATFORM_ID,
            },
        )
        return [self._to_plan(item) for item in data.get("listData") or []]

    def find_plan(self, plan_type: str, plan_name: str, year: int) -> TrainPlan | None:
        for plan in self.list_plans(plan_type, year):
            if plan.name == plan_name:
                return plan
        return None

    def plan_progress(self, plan: TrainPlan) -> TrainPlan:
        """用课程页的 planProgressVo 校准必修/选修学时。

        只有在拿到的值确实优于现有值时才覆盖，避免把已有的正确学时清零。
        """
        try:
            data = self._get(
                self.SELECTED,
                {
                    "trainplanId": plan.id,
                    "platformId": PLATFORM_ID,
                    "curPage": 1,
                    "pageSize": 1,
                    "selectCourseClassId": "",
                    "classType": "",
                    "learnFinish": 0,
                    "sortField": 1,
                    "sortType": "DESC",
                },
            )
        except (ApiError, AttributeError):
            return plan
        if not isinstance(data, dict):
            return plan
        progress = data.get("planProgressVo") or {}
        if not isinstance(progress, dict) or not progress:
            return plan
        from dataclasses import replace

        return replace(
            plan,
            must_hours=_to_float(progress.get("mustAssess"), plan.must_hours),
            optional_hours=_to_float(progress.get("optAssess"), plan.optional_hours),
            finished_must_hours=_to_float(progress.get("finishMustHours"), plan.finished_must_hours),
            finished_optional_hours=_to_float(
                progress.get("finishOptHours"), plan.finished_optional_hours
            ),
        )

    # -- 已选课程 -------------------------------------------------------- #

    def list_courses(
        self, plan: TrainPlan, *, finished: bool, with_progress: bool = False
    ) -> list[CourseBrief]:
        """列出计划下的课程。

        with_progress=True 时额外查每门课的详情，回填小节级进度。
        列表接口的 learnPercent 只有 0/100，无法显示真实进度，
        所以要看进度必须走详情（每门课一次请求）。
        """
        briefs: list[CourseBrief] = []
        page = 1
        page_size = 50
        total = None
        while True:
            data = self._get(
                self.SELECTED,
                {
                    "trainplanId": plan.id,
                    "platformId": PLATFORM_ID,
                    "curPage": page,
                    "pageSize": page_size,
                    "selectCourseClassId": "",
                    "classType": "",
                    "learnFinish": 1 if finished else 0,
                    "sortField": 1,
                    "sortType": "DESC",
                },
            )
            items = data.get("courseStudyList") or []
            if total is None:
                total = _to_int(data.get("totalCount"))
            for item in items:
                briefs.append(self._to_brief(item, selected=True))
            if not items or page * page_size >= (total or 0):
                break
            page += 1

        if with_progress:
            briefs = [self._fill_progress(plan, b) for b in briefs]
        return briefs

    def _fill_progress(self, plan: TrainPlan, brief: CourseBrief) -> CourseBrief:
        """查课程详情，回填小节级真实进度。

        详情接口失败时原样返回，不影响列表展示。
        """
        try:
            course = self.get_course(plan, brief.course_id)
        except Exception:
            return brief
        total = course.total_seconds
        if total <= 0:
            return brief
        return CourseBrief(
            course_id=brief.course_id,
            name=brief.name,
            learn_percent=brief.learn_percent,
            scores=brief.scores,
            duration_seconds=brief.duration_seconds,
            studied_seconds=course.studied_seconds,
            total_seconds=total,
            selected=brief.selected,
            teacher=brief.teacher,
            class_fee=brief.class_fee,
            requires_exam=brief.requires_exam,
        )

    def get_course(self, plan: TrainPlan, course_id: str) -> Course:
        data = self._get(
            self.COURSE_DETAIL,
            {"courseId": course_id, "trainplanId": plan.id, "platformId": PLATFORM_ID},
        )
        raw_course = data.get("course") or {}
        if not raw_course:
            raise CourseNotFound("课程 " + course_id + " 没有详情数据")

        chapters = []
        for raw_chapter in raw_course.get("chapter_list") or []:
            sections = []
            for raw_section in raw_chapter.get("section_list") or []:
                sections.append(
                    Section(
                        id=str(raw_section.get("id")),
                        name=str(raw_section.get("name") or ""),
                        total_seconds=_to_int(raw_section.get("total_time")),
                        studied_seconds=_to_int(raw_section.get("study_time")),
                        status_text=str(raw_section.get("study_status") or ""),
                    )
                )
            chapters.append(
                Chapter(
                    id=str(raw_chapter.get("id")),
                    name=str(raw_chapter.get("name") or ""),
                    sections=tuple(sections),
                )
            )
        return Course(
            id=course_id,
            name=str(raw_course.get("name") or raw_course.get("course_name") or course_id),
            chapters=tuple(chapters),
        )

    # -- 可选课程库 ------------------------------------------------------ #

    def list_selectable(self, plan: TrainPlan) -> list[CourseBrief]:
        brief: list[CourseBrief] = []
        page = 1
        page_size = 50
        total = None
        while True:
            body = self._transport.get(
                self.ABLE_SELECT,
                params={
                    "selectStatus": 1,
                    "trainplanId": plan.id,
                    "platformId": PLATFORM_ID,
                    "curPage": page,
                    "pageSize": page_size,
                    "courseName": "",
                    "minScores": "",
                    "maxScores": "",
                    "sortField": "1",
                    "sortType": "desc",
                    "selectCourseClassId": "",
                    "notShowPlanCountInfo": True,
                    "t": str(uuid.uuid4()),
                },
                headers=self._headers(),
            ).json()
            data = body.get("data")
            if isinstance(data, list):
                # 该平台返回的是分类列表，需要逐个分类再查
                return self._list_selectable_by_types(plan, data)
            data = self._unwrap(body)
            items = data.get("courseStudyList") or []
            if total is None:
                total = _to_int(data.get("totalCount"))
            for item in items:
                brief.append(self._to_brief(item, selected=False))
            if not items or page * page_size >= (total or 0):
                break
            page += 1
        return brief

    def _list_selectable_by_types(self, plan: TrainPlan, types: list[dict]) -> list[CourseBrief]:
        """平台按分类返回时，逐个分类拉取。"""
        collected: list[CourseBrief] = []
        seen = set()
        for node in types:
            for brief in self._fetch_selectable_page(plan, str(node.get("id") or "")):
                if brief.course_id in seen:
                    continue
                seen.add(brief.course_id)
                collected.append(brief)
        return collected

    def _fetch_selectable_page(self, plan: TrainPlan, class_id: str) -> list[CourseBrief]:
        result: list[CourseBrief] = []
        page = 1
        total = None
        while True:
            data = self._unwrap(
                self._transport.get(
                    self.ABLE_SELECT,
                    params={
                        "selectStatus": 1,
                        "trainplanId": plan.id,
                        "platformId": PLATFORM_ID,
                        "curPage": page,
                        "pageSize": 50,
                        "courseName": "",
                        "minScores": "",
                        "maxScores": "",
                        "sortField": "1",
                        "sortType": "desc",
                        "selectCourseClassId": class_id,
                        "notShowPlanCountInfo": True,
                        "t": str(uuid.uuid4()),
                    },
                    headers=self._headers(),
                ).json()
            )
            items = data.get("courseStudyList") or []
            if total is None:
                total = _to_int(data.get("totalCount"))
            for item in items:
                result.append(self._to_brief(item, selected=False))
            if not items or page * 50 >= (total or 0):
                break
            page += 1
        return result

    def select_course(self, plan: TrainPlan, course_id: str) -> tuple[bool, str]:
        """把课程加入计划。返回 (是否成功, 失败原因)。

        注意：付费课程不能直接加进来，需要走下单支付流程。
        """
        payload = self._transport.post_form(
            self.SELECT_COURSE,
            form={
                "courseId": course_id,
                "trainplanId": plan.id,
                "select_course_flag": "",
                "ifPeriodHint": "1",
            },
            headers=self._headers(),
        ).json()
        if str(payload.get("code")) == "0":
            return True, ""
        message = str(
            payload.get("msg") or payload.get("message") or f"code={payload.get('code')}"
        )
        return False, message