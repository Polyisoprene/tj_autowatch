

# --------------------------------------------------------------------------- #
# 网络异常必须转成 NetworkError，不能抛原始 traceback
# --------------------------------------------------------------------------- #


def test_transport_wraps_connect_error():
    """连不上服务器 -> NetworkError，而不是 httpx.ConnectError。"""
    import httpx
    import pytest as _pytest

    from auto_watch.adapters.httpx_transport import HttpxTransport
    from auto_watch.domain.errors import NetworkError

    def boom(request):
        raise httpx.ConnectError("connection refused", request=request)

    client = httpx.Client(
        transport=httpx.MockTransport(boom),
        base_url="https://example.com",
    )
    transport = HttpxTransport("https://example.com", client=client)

    with _pytest.raises(NetworkError) as info:
        transport.get("/x")

    assert "连接不上" in str(info.value)


def test_transport_wraps_timeout():
    """超时 -> NetworkError，提示里要提到网络。"""
    import httpx
    import pytest as _pytest

    from auto_watch.adapters.httpx_transport import HttpxTransport
    from auto_watch.domain.errors import NetworkError

    def boom(request):
        raise httpx.ConnectTimeout("timed out", request=request)

    client = httpx.Client(transport=httpx.MockTransport(boom))
    transport = HttpxTransport("https://example.com", client=client)

    with _pytest.raises(NetworkError) as info:
        transport.get("/x")

    text = str(info.value)
    assert "超时" in text
    assert "网络" in text or "代理" in text


def test_transport_wraps_http_status_error():
    """5xx 响应 -> NetworkError，不能当成业务错误。"""
    import httpx
    import pytest as _pytest

    from auto_watch.adapters.httpx_transport import HttpxTransport
    from auto_watch.domain.errors import NetworkError

    def server_error(request):
        return httpx.Response(503, text="unavailable")

    client = httpx.Client(
        transport=httpx.MockTransport(server_error),
        base_url="https://example.com",
    )
    transport = HttpxTransport("https://example.com", client=client)

    with _pytest.raises(NetworkError) as info:
        transport.get("/x")

    assert "503" in str(info.value)


def test_network_error_is_domain_error():
    """NetworkError 必须是 DomainError，这样上层统一兜底能接住。"""
    from auto_watch.domain.errors import DomainError, NetworkError

    assert issubclass(NetworkError, DomainError)


def test_main_returns_code_4_on_network_error(capsys):
    """任何子命令遇到网络错误都应返回 4，而不是抛 traceback。"""
    from auto_watch import __main__ as entry
    from auto_watch.domain.errors import NetworkError

    def fake_login(args):
        raise NetworkError("连接不上服务器")

    original = entry.cmd_login
    entry.cmd_login = fake_login
    try:
        code = entry.main(["login", "-c", "/tmp/nonexistent_config.json"])
    finally:
        entry.cmd_login = original

    assert code == 4
    err = capsys.readouterr().err
    assert "网络" in err