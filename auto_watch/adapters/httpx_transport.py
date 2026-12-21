"""基于 httpx 的传输适配器。

这是整个项目里唯一直接接触 httpx 的地方（依赖倒置：
业务依赖 HttpTransport 协议，这里提供实现）。
"""

from __future__ import annotations

import httpx

from ..domain.errors import NetworkError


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

    def _send(self, action: str, *args, **kwargs) -> HttpxResponse:
        """统一执行请求，把网络层异常翻译成领域异常。

        httpx 的 ConnectTimeout / ConnectError 等如果直接冒出去，
        用户看到的是一大段 traceback，还以为是账号出了问题。
        这里统一转成 NetworkError，CLI 就能给一句人话提示。
        """
        try:
            response = self._client.request(action, *args, **kwargs)
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise NetworkError(
                f"请求超时（{type(exc).__name__}）。"
                "请检查网络，或在代理环境下确认代理可用。"
            ) from exc
        except httpx.ConnectError as exc:
            raise NetworkError(
                "连接不上服务器。请检查网络是否正常、是否需要代理。"
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise NetworkError(
                f"服务器返回异常状态码 {exc.response.status_code}，请稍后重试。"
            ) from exc
        except httpx.HTTPError as exc:
            raise NetworkError(f"网络请求失败：{type(exc).__name__}") from exc
        return HttpxResponse(response)

    def get(
        self,
        path: str,
        *,
        params: dict | None = None,
        headers: dict | None = None,
    ) -> HttpxResponse:
        return self._send("GET", path, params=params, headers=headers or {})

    def post_form(
        self,
        path: str,
        *,
        form: dict,
        headers: dict | None = None,
    ) -> HttpxResponse:
        return self._send("POST", path, data=form, headers=headers or {})

    def post_raw(
        self,
        path: str,
        *,
        body: bytes,
        content_type: str,
        headers: dict | None = None,
    ) -> HttpxResponse:
        merged = {"content-type": content_type, **(headers or {})}
        return self._send("POST", path, content=body, headers=merged)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "HttpxTransport":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()