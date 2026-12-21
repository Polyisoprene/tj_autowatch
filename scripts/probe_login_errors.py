"""实测：验证码错 vs 账号密码错，服务端分别返回什么。

这决定了能否准确告诉用户失败原因。
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from auto_watch.__main__ import build_login_service, build_transport
from auto_watch.adapters.gp_captcha_reader import GpCaptchaReader
from auto_watch.adapters.template_ocr import TemplateOcr
from auto_watch.config import AppConfig
from auto_watch.services.login_service import md5_hex

cfg = AppConfig.from_file("config.json")
transport = build_transport()
reader = GpCaptchaReader(transport)
ocr = TemplateOcr()
client = transport._client


def attempt(user, password, captcha):
    r = client.post(
        "/gp6/system/manager/login/valid",
        data={
            "from": 1,
            "userName": user,
            "password": md5_hex(password),
            "captcha": captcha,
            "platformId": "",
        },
        headers={"hrt-random": str(int(time.time() * 1000)),
                 "x-requested-with": "XMLHttpRequest"},
    )
    return r.json()


def show(tag, payload):
    code = payload.get("code")
    msg = payload.get("msg")
    data = payload.get("data")
    if isinstance(data, str) and len(data) > 40:
        data = data[:40] + "..."
    print(f"  {tag}")
    print(f"    code={code!r}  msg={msg!r}  data={data!r}")
    return code, msg


print("=" * 60)
print("场景 1：验证码故意填错（账号密码正确）")
print("=" * 60)
for bad in ("00000", "zzzzz", "xxxxx"):
    p = attempt(cfg.credentials.username, cfg.credentials.password, bad)
    show(f"captcha={bad!r}", p)
    time.sleep(0.3)

print()
print("=" * 60)
print("场景 2：密码故意填错（验证码用真实识别的）")
print("=" * 60)
for i in range(3):
    ch = reader.fetch()
    code = ocr.recognize(ch.image)
    p = attempt(cfg.credentials.username, "definitely_wrong_pw_123", code)
    show(f"正确验证码={code!r} + 错误密码", p)
    time.sleep(0.5)

print()
print("=" * 60)
print("场景 3：用户名不存在（验证码正确）")
print("=" * 60)
for i in range(2):
    ch = reader.fetch()
    code = ocr.recognize(ch.image)
    p = attempt("no_such_user_zzz_999", cfg.credentials.password, code)
    show(f"正确验证码={code!r} + 不存在的用户", p)
    time.sleep(0.5)

print()
print("=" * 60)
print("场景 4：验证码为空 / 缺字段")
print("=" * 60)
for bad in ("", "1"):
    p = attempt(cfg.credentials.username, cfg.credentials.password, bad)
    show(f"captcha={bad!r}", p)
    time.sleep(0.3)

transport.close()
