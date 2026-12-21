"""基于 httpx 的传输适配器。

这是整个项目里唯一直接接触 httpx 的地方（依赖倒置：
业务依赖 HttpTransport 协议，这里提供实现）。
"""

from __future__ import annotations

import httpx


class HttpxResponse:
    """把 httpx.Response 收窄成 HttpResponse 协议要求的形状。"""

    __slots__ = ("_response",)

    def __init__(self, response: httpx.Response) -> None:
        self._response = response

    @property
    def status_code(self) -> int:
        return self._response.status_code

    @property
    def content(self) -> bytes:
        return self._response.content

    @property
    def text(self) -> str:
        return self._response.text

    def json(self) -> dict:
        try:
            payload = self._response.json()
        except ValueError as exc:  # 非 JSON 响应
            raise ValueError(f"响应不是合法 JSON：{self._response.text[:200]}") from exc
        if not isinstance(payload, dict):
            raise ValueError(f"响应 JSON 不是对象：{payload!r}")
        return payload


class HttpxTransport:
    """实现 HttpTransport 协议。

    大部分接口和基地址同源；学时上报在另一个域名，
    所以这里允许传入绝对 URL。
    """

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 20.0,
        default_headers: dict | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._owns_client = client is None
        self._client = client or httpx.Client(
            base_url=base_url,
            timeout=timeout,
            follow_redirects=True,
            headers=default_headers or {},
        )

    def get(
        self,
        path: str,
        *,
        params: dict | None = None,
        headers: dict | None = None,
    ) -> HttpxResponse:
        response = self._client.get(path, params=params, headers=headers or {})
        response.raise_for_status()
        return HttpxResponse(response)

    def post_form(
        self,
        path: str,
        *,
        form: dict,
        headers: dict | None = None,
    ) -> HttpxResponse:
        response = self._client.post(path, data=form, headers=headers or {})
        response.raise_for_status()
        return HttpxResponse(response)

    def post_raw(
        self,
        path: str,
        *,
        body: bytes,
        content_type: str,
        headers: dict | None = None,
    ) -> HttpxResponse:
        merged = {"content-type": content_type, **(headers or {})}
        response = self._client.post(path, content=body, headers=merged)
        response.raise_for_status()
        return HttpxResponse(response)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "HttpxTransport":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
