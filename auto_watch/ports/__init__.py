"""端口层：抽象接口，声明业务需要的能力，不关心怎么实现。"""

from .captcha_reader import CaptchaReader
from .course_repository import CourseRepository
from .http_transport import HttpResponse, HttpTransport
from .ocr_engine import OcrEngine
from .player import Player

__all__ = [
    "CaptchaReader",
    "CourseRepository",
    "HttpResponse",
    "HttpTransport",
    "OcrEngine",
    "Player",
]
