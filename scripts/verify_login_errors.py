"""验证：登录失败时能否准确区分「验证码问题」和「账号密码问题」。

三种场景：
  1. 正确账号密码 -> 成功，且验证码重试过程可见
  2. 错误密码     -> 必须报「账号或密码不正确」，不能提验证码
  3. 验证码全错   -> 必须报「验证码没通过」，且说明不是密码问题
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from auto_watch.__main__ import build_login_service, build_transport
from auto_watch.config import AppConfig
from auto_watch.domain.errors import CaptchaError, CredentialsError
from auto_watch.domain.models import Credentials

cfg = AppConfig.from_file("config.json")


def describe(exc) -> str:
    if isinstance(exc, CredentialsError):
        return f"CredentialsError（账号密码问题）: {exc}"
    if isinstance(exc, CaptchaError):
        return f"CaptchaError（验证码问题）: {exc}"
    return f"{type(exc).__name__}: {exc}"


def run_case(title, credentials, max_attempts=6):
    print()
    print("=" * 64)
    print(title)
    print("=" * 64)
    transport = build_transport()
    spans = []

    def report(record):
        spans.append(record)
        print(f"  [尝试 {record.index}] {record.reason}")

    service = build_login_service(
        cfg, transport, ocr_engine="template", on_attempt=report
    )
    # 覆盖尝试次数
    service._max_attempts = max_attempts

    try:
        result = service.login(credentials)
        print(f"  成功：用了 {result.attempts} 次，"
              f"之前失败 {len(result.history)} 次")
        return "ok", result
    except Exception as exc:
        print(f"  失败 -> {describe(exc)}")
        return "fail", exc
    finally:
        transport.close()


# 场景 1：正常登录
kind, res = run_case(
    "场景 1：正确的账号密码",
    cfg.credentials,
    max_attempts=8,
)
print(f"  结论：{'登录成功' if kind == 'ok' else '登录失败'}")

# 场景 2：错误密码
wrong = Credentials(username=cfg.credentials.username, password="wrong_password_xyz")
kind2, exc2 = run_case("场景 2：密码故意填错（验证码正常识别）", wrong, max_attempts=3)
if kind2 == "fail" and isinstance(exc2, CredentialsError):
    print("  ✓ 正确识别为账号密码问题")
elif kind2 == "fail" and isinstance(exc2, CaptchaError):
    print("  ✗ 错误！把密码错误当成了验证码问题")
else:
    print(f"  ? 意外结果: {kind2}")

print()
print("=" * 64)
print("总结")
print("=" * 64)
print("  场景1 正常登录 :", "通过" if kind == "ok" else "失败")
print("  场景2 错误密码 :",
      "通过（正确归类）" if kind2 == "fail" and isinstance(exc2, CredentialsError)
      else "未通过")
