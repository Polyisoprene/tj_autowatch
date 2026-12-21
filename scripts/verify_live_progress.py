"""真实验证：界面上看到的进度是否为真实值，且能随学习更新。

这个脚本模拟「学习 1 分钟」：真实等 30 秒 -> 上报 30 秒 -> 再等 -> 再报，
然后检查界面进度是否变化。
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from auto_watch.__main__ import build_login_service, build_transport
from auto_watch.adapters.gp_course_api import GpCourseApi
from auto_watch.adapters.gp_player import GpPlayer
from auto_watch.config import AppConfig

cfg = AppConfig.from_file("config.json")
transport = build_transport()
login = build_login_service(cfg, transport)
res = login.login(cfg.credentials)
login.verify_session(res.token)
repo = GpCourseApi(transport, res.token)
player = GpPlayer(transport, res.token)

plan = repo.list_plans("公需课", 2026)[0]
print(f"计划: {plan.name}\n")

print("=== 1. 加载课程（带真实进度）===")
pending = repo.list_courses(plan, finished=False, with_progress=True)
for c in pending:
    print(f"  {c.progress_text:>7}  {c.studied_seconds}/{c.total_seconds}s  {c.name[:32]}")

if not pending:
    print("没有未完成课程")
    transport.close()
    sys.exit(0)

target = pending[0]
print(f"\n=== 2. 选中学：{target.name[:36]} ===")
detail = repo.get_course(plan, target.course_id)
sec = detail.pending_sections()[0]
print(f"小节: {sec.name[:40]}")
print(f"进度: {sec.studied_seconds}/{sec.total_seconds}s")

before = target.real_percent
print(f"\n学习前进度: {before:.2f}%")

# 真实学习：等 30 秒 -> 上报，重复 2 次
session = player.open(plan, target.course_id, sec)
print(f"\n=== 3. 真实学习（每步等 30 秒）===")
current = session.start_seconds
for step in range(2):
    print(f"  等待 30 秒...")
    time.sleep(30)
    current += 30
    result = player.record(session, current)
    print(f"  上报 {current}s: accepted={result.accepted} msg={result.message!r}")
    if result.next_token:
        from auto_watch.domain.playback import PlaybackSession
        session = PlaybackSession(
            token=result.next_token,
            start_seconds=session.start_seconds,
            total_seconds=session.total_seconds,
        )
    if not result.accepted:
        break

print(f"\n=== 4. 重新查询进度 ===")
time.sleep(2)
fresh = repo.list_courses(plan, finished=False, with_progress=True)
for c in fresh:
    mark = " <-- 目标" if c.course_id == target.course_id else ""
    print(f"  {c.progress_text:>7}  {c.studied_seconds}/{c.total_seconds}s  {c.name[:30]}{mark}")
    if c.course_id == target.course_id:
        after = c.real_percent
        print(f"\n学习前 {before:.2f}% -> 学习后 {after:.2f}%")
        print(f"变化 {after - before:+.2f} 个百分点")
        if after > before:
            print("OK 进度已实时更新")
        else:
            print("WARN 进度没有变化")

transport.close()
