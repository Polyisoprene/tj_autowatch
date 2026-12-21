"""播放器适配器：打开播放页、解析上报会话、提交学时。

协议来源（逐行复刻自播放器 hrtplayer.min.js + 真实请求验证）：
    1. GET  /gp6/lms/stu/course/playVideo  -> playUrl（带加密 param）
    2. GET  playUrl                        -> HTML 里含 take: { token: "<32 hex>" }
                                                和 lastPlayTime / duration
    3. POST https://videoadmin.chinahrt.com/videoPlay/takeRecordByToken
             body = base60(JSON({token,time,timestamp,signature}))
             Content-Type: text/html;charset=UTF-8
         -> {"code":"0","status":0,"message":"成功","data":"<下一个 token>"}
"""

from __future__ import annotations

import re
import uuid

from ..domain.course import Section, TrainPlan
from ..domain.errors import PlaybackError, RecordRejected
from ..domain.playback import PlaybackSession, RecordResult
from ..ports.http_transport import HttpTransport
from . import study_signature

PLATFORM_ID = 77

#: 上报接口在另一个域名上，所以要走绝对 URL
RECORD_URL = "https://videoadmin.chinahrt.com/videoPlay/takeRecordByToken"
RECORD_CONTENT_TYPE = "text/html;charset=UTF-8"

_TOKEN_PATTERNS = (
    re.compile(r"take:\s*\{\s*token:\s*['\"]([a-fA-F0-9]{32})['\"]"),
    re.compile(r"token:\s*['\"]([a-fA-F0-9]{32})['\"]"),
)
_LAST_PLAY = re.compile(r"lastPlayTime\s*=\s*([0-9.]+)")
_DURATION = re.compile(r"(?:duration|totalTime)\s*[=:]\s*['\"]?([0-9.]+)")


class GpPlayer:
    """实现 Player 协议。"""

    PLAY_VIDEO = "/gp6/lms/stu/course/playVideo"
    NEXT_SECTION = "/gp6/lms/stu/course/getNextSection"

    def __init__(self, transport: HttpTransport, token: str) -> None:
        self._transport = transport
        self._token = token

    # -- 内部 ------------------------------------------------------------ #

    @staticmethod
    def _unwrap(payload: dict) -> dict:
        if str(payload.get("code")) != "0":
            raise PlaybackError(
                str(payload.get("msg") or payload.get("message") or "code=" + str(payload.get("code")))
            )
        return payload.get("data") or {}

    @staticmethod
    def _parse_int(pattern: re.Pattern[str], html: str) -> int:
        match = pattern.search(html)
        if not match:
            return 0
        try:
            return int(float(match.group(1)))
        except ValueError:
            return 0

    @staticmethod
    def _extract_token(html: str) -> str:
        for pattern in _TOKEN_PATTERNS:
            match = pattern.search(html)
            if match:
                return match.group(1)
        raise PlaybackError("播放页里没有找到上报 token（页面结构可能变了）")

    def _play_url(self, plan: TrainPlan, course_id: str, section: Section) -> str:
        data = self._unwrap(
            self._transport.get(
                self.PLAY_VIDEO,
                params={
                    "courseId": course_id,
                    "sectionId": section.id,
                    "trainplanId": plan.id,
                    "playType": "VUE",
                    "t": str(uuid.uuid4()),
                },
                headers={"hrttoken": self._token},
            ).json()
        )
        play_url = data.get("playUrl")
        if not play_url:
            raise PlaybackError("playVideo 没有返回 playUrl")
        return str(play_url)

    # -- 协议实现 -------------------------------------------------------- #

    def open(self, plan: TrainPlan, course_id: str, section: Section) -> PlaybackSession:
        play_url = self._play_url(plan, course_id, section)
        html = self._transport.get(play_url).text
        if "loginSys" in html or 'id="loginbtn"' in html:
            raise PlaybackError("播放页要求重新登录，当前会话可能已过期")

        token = self._extract_token(html)
        start = self._parse_int(_LAST_PLAY, html) or section.studied_seconds
        duration = self._parse_int(_DURATION, html) or section.total_seconds
        if duration <= 0:
            raise PlaybackError("播放页里没有解析出视频总时长")
        return PlaybackSession(token=token, start_seconds=start, total_seconds=duration)

    def record(self, session: PlaybackSession, play_time: int) -> RecordResult:
        body = study_signature.build_body(session.token, play_time)
        payload = self._transport.post_raw(
            RECORD_URL,
            body=body,
            content_type=RECORD_CONTENT_TYPE,
            headers={
                "origin": "https://videoadmin.chinahrt.com",
                "referer": "https://videoadmin.chinahrt.com/",
                "x-requested-with": "XMLHttpRequest",
            },
        ).json()

        if str(payload.get("code")) != "0":
            return RecordResult(
                accepted=False,
                message=str(payload.get("message") or payload.get("msg") or payload),
            )

        # 响应的 data 是服务端下发的「权威 token」：
        #   - 当前 token 仍然有效 -> 原样回显
        #   - 当前 token 已失效   -> 返回一个全新的 token
        # 所以下一次上报必须无条件使用 data，而不是只在"看起来变了"时才更新。
        data = payload.get("data")
        next_token = str(data) if isinstance(data, str) and data else session.token
        return RecordResult(
            accepted=True,
            next_token=next_token,
            rotated=next_token != session.token,
            message=str(payload.get("message") or ""),
        )

    def select_next(self, plan: TrainPlan, course_id: str, section: Section) -> str | None:
        try:
            data = self._unwrap(
                self._transport.post_form(
                    self.NEXT_SECTION,
                    form={
                        "trainplanId": plan.id,
                        "courseId": course_id,
                        "curSectionId": section.id,
                    },
                    headers={"hrttoken": self._token},
                ).json()
            )
        except PlaybackError:
            return None
        next_id = data.get("nextSectionId")
        if not next_id or str(next_id) == "-1":
            return None
        return str(next_id)
