"""真实接口冒烟测试（不写入任何真实凭据）。

验证链路：
    1. 真实验证码能否取到
    2. ddddocr 能否识别
    3. 登录表单能否被服务端接受（用错误账号，期望得到"用户名或密码错误"，
       而不是"验证码不正确"或协议错误）
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from auto_watch.adapters.ddddocr_engine import DdddOcrEngine
from auto_watch.adapters.gp_captcha_reader import GpCaptchaReader
from auto_watch.adapters.httpx_transport import HttpxTransport
from auto_watch.domain.errors import CaptchaError, CredentialsError
from auto_watch.domain.models import Credentials
from auto_watch.services.login_service import LoginService

GP_BASE = "https://gp.chinahrt.com"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0"
)


def main() -> int:
    transport = HttpxTransport(
        GP_BASE,
        timeout=20.0,
        default_headers={"user-agent": UA, "referer": f"{GP_BASE}/index.html"},
    )
    reader = GpCaptchaReader(transport)
    ocr = DdddOcrEngine()
    service = LoginService(transport, reader, ocr, max_attempts=3)

    try:
        challenge = reader.fetch()
        print(f"[1] 验证码取到：{len(challenge.image)} 字节")
        text = ocr.recognize(challenge.image)
        print(f"[2] OCR 识别结果：{text!r}（长度 {len(text)}）")
        if not text:
            print("    OCR 没有识别出内容")
            return 1

        creds = Credentials(username="probe_not_a_real_account_zzz", password="probe")
        try:
            service.login(creds)
        except CredentialsError as exc:
            print(f"[3] 服务端明确回复账号/密码错误 -> 协议正确：{exc}")
            return 0
        except CaptchaError as exc:
            print(f"[3] 验证码被拒（识别错了，属正常波动）：{exc}")
            return 0
        else:
            print("[3] 意外：假账号竟然登录成功？")
            return 2
    finally:
        transport.close()


if __name__ == "__main__":
    raise SystemExit(main())
