"""测试替身：实现端口协议的最小假对象。"""

from __future__ import annotations

from dataclasses import dataclass, field

from auto_watch.domain.models import CaptchaChallenge


@dataclass
class FakeResponse:
    payload: dict
    content: bytes = b""

    @property
    def status_code(self) -> int:
        return 200

    @property
    def text(self) -> str:
        return str(self.payload)

    def json(self) -> dict:
        return self.payload


@dataclass
class FakeTransport:
    """按顺序吐出预设响应，并记录收到的请求。"""

    post_responses: list[dict] = field(default_factory=list)
    get_content: bytes = b"fake-image-bytes"
    calls: list[tuple] = field(default_factory=list)

    def get(self, path, *, params=None, headers=None):
        self.calls.append(("get", path, params, headers))
        return FakeResponse(payload={}, content=self.get_content)

    def post_form(self, path, *, form, headers=None):
        self.calls.append(("post_form", path, form, headers))
        payload = self.post_responses.pop(0)
        return FakeResponse(payload=payload)

    def posts(self) -> list[dict]:
        return [c[2] for c in self.calls if c[0] == "post_form"]


class FakeCaptchaReader:
    def __init__(self, image: bytes = b"img") -> None:
        self.image = image
        self.count = 0

    def fetch(self) -> CaptchaChallenge:
        self.count += 1
        return CaptchaChallenge(image=self.image)


class FakeOcr:
    def __init__(self, results: list[str] | str = "abcd") -> None:
        self.results = [results] if isinstance(results, str) else list(results)
        self.count = 0

    def recognize(self, image: bytes) -> str:
        index = min(self.count, len(self.results) - 1)
        self.count += 1
        return self.results[index]
