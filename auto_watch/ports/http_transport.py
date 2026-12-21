"""HTTP 传输端口。

抽象掉"用什么库发请求"。业务只依赖这个协议，
换成 requests / aiohttp / 测试替身都不用改业务代码。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class HttpResponse(Protocol):
    """响应只暴露业务真正需要的三样东西。"""

    @property
    def status_code(self) -> int: ...

    @property
    def content(self) -> bytes: ...

    @property
    def text(self) -> str: ...

    def json(self) -> dict: ...


@runtime_checkable
class HttpTransport(Protocol):
    """一个最小的 HTTP 客户端能力集合。

    只包含本工具真正用到的三种请求形态：
      - get       : 查询类接口
      - post_form : 登录 / 会话校验（x-www-form-urlencoded）
      - post_raw  : 学时上报（text/html + 自定义编码 body）
    """

    def get(
        self,
        path: str,
        *,
        params: dict | None = None,
        headers: dict | None = None,
    ) -> HttpResponse:
        """发 GET 请求。path 可以是相对基地址的路径，也可以是绝对 URL。"""
        ...

    def post_form(
        self,
        path: str,
        *,
        form: dict,
        headers: dict | None = None,
    ) -> HttpResponse:
        """发 application/x-www-form-urlencoded 的 POST。"""
        ...

    def post_raw(
        self,
        path: str,
        *,
        body: bytes,
        content_type: str,
        headers: dict | None = None,
    ) -> HttpResponse:
        """发原始 body 的 POST（上报接口要求 text/html 内容类型）。"""
        ...
