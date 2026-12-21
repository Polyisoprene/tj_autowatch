"""领域层：纯业务模型与规则，不 import 任何第三方库。"""

from .course import Chapter, Course, CourseBrief, Section, TrainPlan
from .errors import (
    ApiError,
    CaptchaError,
    CourseNotFound,
    CredentialsError,
    DomainError,
    LoginRejected,
    ManualActionRequired,
    PlanNotFound,
    PlaybackError,
    RecordRejected,
    SessionInvalid,
)
from .models import CaptchaChallenge, Credentials, Session
from .events import EventKind, ProgressEvent, StudyState, WatchProgress
from .playback import PlaybackSession, RecordResult

__all__ = [
    "ApiError",
    "CaptchaChallenge",
    "CaptchaError",
    "Chapter",
    "Course",
    "CourseBrief",
    "CourseNotFound",
    "Credentials",
    "CredentialsError",
    "DomainError",
    "LoginRejected",
    "ManualActionRequired",
    "PlanNotFound",
    "PlaybackError",
    "PlaybackSession",
    "RecordRejected",
    "RecordResult",
    "Section",
    "StudyState",
    "Session",
    "SessionInvalid",
    "TrainPlan",
]