"""验证：验证码始终失败时的提示是否准确、是否说明「不是密码问题」。

用一个永远返回错误验证码的假 OCR 驱动，走完整登录流程。
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from auto_watch.__main__ import build_transport
from auto_watch.adapters.gp_captcha_reader import GpCaptchaReader
from auto_watch.config import AppConfig
from auto_watch.domain.errors import CaptchaError, CredentialsError
from auto_watch.services.login_service import LoginService

cfg = AppConfig.from_file("config.json")


class AlwaysWrongOcr:
    """始终返回一个格式合法但不正确的验证码。"""

    def __init__(self):
        self.calls = 0

    def recognize(self, image: bytes) -> str:
        self.calls += 1
        return "00000"


class EmptyOcr:
    """始终识别不出结果（模拟图片异常）。"""

    def recognize(self, image: bytes) -> str:
        return ""


def run(title, ocr, max_attempts=4):
    print()
    print("=" * 64)
    print(title)
    print("=" * 64)
    transport = build_transport()
    records = []

    def report(r):
        records.append(r)
        print(f"  [尝试 {r.index}] {r.reason}")

    service = LoginService(
        transport=transport,
        captcha_reader=GpCaptchaReader(transport),
        ocr=ocr,
        platform_id=cfg.platform_id,
        max_attempts=max_attempts,
        on_attempt=report,
    )

    try:
        service.login(cfg.credentials)
        print("  意外成功")
        return None
    except CaptchaError as exc:
        print()
        print(f"  抛出 CaptchaError（归类正确）")
        print(f"  提示文案：{exc}")
        return exc
    except CredentialsError as exc:
        print(f"  ✗ 错误！把验证码失败当成账号问题：{exc}")
        return exc
    except Exception as exc:
        print(f"  ? 意外: {type(exc).__name__}: {exc}")
        return exc
    finally:
        transport.close()


e1 = run("场景 3：验证码始终错误（格式合法但服务端不认）", AlwaysWrongOcr(), 4)
assert isinstance(e1, CaptchaError), "应归为 CaptchaError"
text = str(e1)
checks = {
    "说明是验证码问题": "验证码" in text,
    "说明账号密码未受影响": "账号密码未验证" in text or "不是" in text,
    "给出后续建议": "重试" in text or "ddddocr" in text,
}
print()
for k, v in checks.items():
    print(f"  {'✓' if v else '✗'} {k}")

e2 = run("场景 4：验证码识别不出结果（图片异常）", EmptyOcr(), 3)
assert isinstance(e2, CaptchaError)
print()
print("=" * 64)
print("总结")
print("=" * 64)
print("  验证码失败 -> CaptchaError:", isinstance(e1, CaptchaError) and isinstance(e2, CaptchaError))
print("  文案说明不是密码问题:", "账号密码未验证" in str(e1))
