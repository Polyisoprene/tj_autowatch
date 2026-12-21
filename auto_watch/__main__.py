"""命令行入口。

子命令：
    init     交互式生成配置文件
    login    验证登录
    plans    列出某年份的培训计划
    courses  列出计划下的课程
    study    自动学习（默认先只预览，加 --yes 才真正提交）
"""

from __future__ import annotations

import argparse
import stat
import sys
from dataclasses import replace
from pathlib import Path

from .adapters.gp_captcha_reader import GpCaptchaReader
from .adapters.gp_course_api import GpCourseApi
from .adapters.gp_player import GpPlayer
from .adapters.httpx_transport import HttpxTransport
from .config import AppConfig
from .domain.errors import (
    CaptchaError,
    CredentialsError,
    DomainError,
    NetworkError,
)
from .services.login_service import LoginService
from .services.study_service import StudyService

GP_BASE = "https://gp.chinahrt.com"


class _CliPublisher:
    """把进度事件打印到终端的发布者。"""

    def publish(self, event) -> None:
        from .domain.events import EventKind

        if event.progress is not None and event.kind == EventKind.SECTION_TICK:
            p = event.progress
            print(
                f"  [{p.section_index}/{p.section_total}] {p.section_name[:24]} "
                f"{p.percent:5.1f}%  {p.position_seconds}/{p.duration_seconds}s",
                flush=True,
            )
        elif event.message:
            print(event.message, flush=True)
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0"
)


# --------------------------------------------------------------------------- #
# 组合根
# --------------------------------------------------------------------------- #


def build_transport() -> HttpxTransport:
    return HttpxTransport(
        GP_BASE,
        timeout=25.0,
        default_headers={
            "user-agent": UA,
            "accept-language": "zh-CN,zh;q=0.9",
            "referer": GP_BASE + "/index.html",
        },
    )


def build_ocr(engine: str = "template"):
    """构造 OCR 引擎。

    默认用内置的模板匹配（零依赖、毫秒级、单次准确率约 77%，
    配合重试成功率 99.9%）。装了 ddddocr 也可以切过去用。
    """
    if engine == "ddddocr":
        from .adapters.ddddocr_engine import DdddOcrEngine

        return DdddOcrEngine()
    from .adapters.template_ocr import TemplateOcr

    return TemplateOcr()


def build_login_service(
    config: AppConfig,
    transport: HttpxTransport,
    ocr_engine: str = "template",
    on_attempt=None,
) -> LoginService:
    return LoginService(
        transport=transport,
        captcha_reader=GpCaptchaReader(transport),
        ocr=build_ocr(ocr_engine),
        platform_id=config.platform_id,
        max_attempts=config.max_login_attempts,
        on_attempt=on_attempt,
    )


def login_and_build(
    config: AppConfig,
    transport: HttpxTransport,
    ocr_engine: str = "template",
    on_attempt=None,
):
    """登录并返回 (token, 课程仓库, 播放器)。"""
    service = build_login_service(config, transport, ocr_engine, on_attempt)
    result = service.login(config.credentials)
    service.verify_session(result.token)
    return result.token, GpCourseApi(transport, result.token), GpPlayer(transport, result.token)


# --------------------------------------------------------------------------- #
# 配置
# --------------------------------------------------------------------------- #


def load_config_or_hint(path: Path) -> AppConfig | None:
    if not path.exists():
        print("找不到配置文件 " + str(path), file=sys.stderr)
        print("先运行：  python -m auto_watch init", file=sys.stderr)
        return None
    try:
        return AppConfig.from_file(path)
    except ValueError as exc:
        print("配置文件有问题：" + str(exc), file=sys.stderr)
        print("可以运行 python -m auto_watch init -f 重新生成。", file=sys.stderr)
        return None


def _restrict_permissions(path: Path) -> None:
    try:
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def _resolve_plan(config: AppConfig, repository, args) -> str | None:
    """按配置（可被命令行覆盖）找到计划，失败时打印提示。"""
    plan_type = getattr(args, "plan_type", None) or config.plan_type
    year = getattr(args, "year", None) or config.plan_year
    plan_name = config.plan_name

    if not plan_name:
        plans = repository.list_plans(plan_type, year)
        if not plans:
            print("没有找到计划（类型 " + plan_type + "，年份 " + str(year) + "）", file=sys.stderr)
            return None
        print("配置里没有 plan_name，可用计划：")
        for plan in plans:
            print("  " + str(plan.year) + "  " + plan.name)
        return None

    plan = repository.find_plan(plan_type, plan_name, year)
    if plan is None:
        print("没有找到计划《" + plan_name + "》（类型 " + plan_type + "，年份 "
              + str(year) + "）", file=sys.stderr)
        print("用 python -m auto_watch plans 查看可用计划。", file=sys.stderr)
        return None
    return plan


# --------------------------------------------------------------------------- #
# 子命令
# --------------------------------------------------------------------------- #


def cmd_init(args: argparse.Namespace) -> int:
    import getpass
    import json

    path = Path(args.config)
    if path.exists() and not args.force:
        print(str(path) + " 已存在。要覆盖请加 -f/--force。")
        return 1

    print("请填写登录信息：")
    try:
        username = input("  用户名: ").strip()
        password = getpass.getpass("  密码（输入不显示）: ")
    except (EOFError, KeyboardInterrupt):
        print("\n已取消")
        return 130

    if not username or not password:
        print("用户名和密码都不能为空。")
        return 1

    payload = {
        "username": username,
        "password": password,
        "platform_id": args.platform_id or "",
        "max_login_attempts": 6,
        "plan_type": args.plan_type,
        "plan_name": args.plan_name or "",
        "plan_year": args.plan_year,
        "study_step_seconds": 30,
        "study_pause_seconds": 0.2,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _restrict_permissions(path)
    print("已写入 " + str(path) + "（权限 600）")
    print("下一步：  python -m auto_watch plans")
    return 0


def cmd_login(args: argparse.Namespace) -> int:
    config = load_config_or_hint(Path(args.config))
    if config is None:
        return 1
    transport = build_transport()

    def report(record) -> None:
        # 验证码失败会重试，要让用户看到过程，而不是最后才知道
        print(
            f"  第 {record.index} 次尝试失败：{record.reason}",
            file=sys.stderr,
        )

    try:
        token, _, _ = login_and_build(
            config,
            transport,
            ocr_engine=getattr(args, "ocr", "template"),
            on_attempt=report,
        )
        print("登录成功，会话校验通过")
        print("token 前 12 位: " + token[:12] + "...（已省略）")
        return 0
    except NetworkError as exc:
        print("登录失败：网络问题", file=sys.stderr)
        print(f"  原因：{exc}", file=sys.stderr)
        print("  提示：这不是账号或验证码的问题，请检查网络连接。", file=sys.stderr)
        return 4
    except CaptchaError as exc:
        print("登录失败：验证码始终没通过", file=sys.stderr)
        print(f"  原因：{exc}", file=sys.stderr)
        print("  提示：账号密码本身没有问题，只是验证码识别失败。", file=sys.stderr)
        print("        重试一次通常就能成功；反复失败可加 --ocr ddddocr。", file=sys.stderr)
        return 2
    except CredentialsError as exc:
        print("登录失败：账号或密码不正确", file=sys.stderr)
        print(f"  服务端返回：{exc}", file=sys.stderr)
        print("  提示：这不是验证码问题，请检查用户名和密码。", file=sys.stderr)
        return 3
    except DomainError as exc:
        print("登录失败：" + str(exc), file=sys.stderr)
        return 1
    finally:
        transport.close()


def cmd_tui(args: argparse.Namespace) -> int:
    from .tui.app import AutoWatchApp

    AutoWatchApp(config_path=args.config).run()
    return 0


def cmd_plans(args: argparse.Namespace) -> int:
    config = load_config_or_hint(Path(args.config))
    if config is None:
        return 1
    transport = build_transport()
    try:
        _, repository, _ = login_and_build(config, transport)
        plan_type = args.plan_type or config.plan_type
        if args.year:
            years = [args.year]
        else:
            years = [config.plan_year, config.plan_year - 1, config.plan_year - 2]
        for year in years:
            plans = repository.list_plans(plan_type, year)
            for plan in plans:
                print(str(plan.year) + "  " + plan.name)
                print("      id = " + plan.id)
        return 0
    except DomainError as exc:
        print("查询失败：" + str(exc), file=sys.stderr)
        return 1
    finally:
        transport.close()


def cmd_courses(args: argparse.Namespace) -> int:
    config = load_config_or_hint(Path(args.config))
    if config is None:
        return 1
    transport = build_transport()
    try:
        _, repository, _ = login_and_build(config, transport)

        plan_type = args.plan_type or config.plan_type
        year = args.year or config.plan_year
        plan = None
        if config.plan_name:
            plan = repository.find_plan(plan_type, config.plan_name, year)
        if plan is None:
            plans = repository.list_plans(plan_type, year)
            if not plans:
                print("没有找到任何计划", file=sys.stderr)
                return 1
            plan = plans[0]
            print("（未指定 plan_name，使用第一个计划）")

        print("计划：" + plan.name)
        for finished in (False, True):
            courses = repository.list_courses(
                plan, finished=finished, with_progress=getattr(args, "progress", False)
            )
            label = "已完成" if finished else "未完成"
            print("\n" + label + "课程 " + str(len(courses)) + " 门：")
            for course in courses:
                print("  [" + str(course.learn_percent) + "%] " + course.name)
                print("        id = " + course.course_id)
        return 0
    except DomainError as exc:
        print("查询失败：" + str(exc), file=sys.stderr)
        return 1
    finally:
        transport.close()


def cmd_study(args: argparse.Namespace) -> int:
    config = load_config_or_hint(Path(args.config))
    if config is None:
        return 1
    transport = build_transport()
    try:
        _, repository, player = login_and_build(config, transport)

        plan_type = args.plan_type or config.plan_type
        year = args.year or config.plan_year
        plan = None
        if config.plan_name:
            plan = repository.find_plan(plan_type, config.plan_name, year)
        if plan is None:
            plans = repository.list_plans(plan_type, year)
            if not plans:
                print("没有找到任何计划", file=sys.stderr)
                return 1
            plan = plans[0]
            print("（未指定 plan_name，使用第一个计划）")

        print("计划：" + plan.name)

        if not args.yes:
            courses = repository.list_courses(plan, finished=False)
            print("\n将学习 " + str(len(courses)) + " 门未完成课程：")
            for course in courses:
                print("  - " + course.name)
            if courses:
                print("\n这会真实提交学时记录。确认请加 --yes")
            return 0

        service = StudyService(
            repository=repository,
            player=player,
            events=_CliPublisher(),
            step_seconds=config.study_step_seconds,
        )
        reports = service.study_all(plan, limit=args.limit)
        failed = sum(len(r.failed_sections) for r in reports)
        print("\n完成。" + ("有 " + str(failed) + " 个失败小节" if failed else "全部成功"))
        return 0 if failed == 0 else 2
    except DomainError as exc:
        print("学习失败：" + str(exc), file=sys.stderr)
        return 1
    finally:
        transport.close()


# --------------------------------------------------------------------------- #
# 参数解析
# --------------------------------------------------------------------------- #


def _add_plan_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--plan-type", default=None, help="公需课 / 专业课 / 职业资格")
    parser.add_argument("--year", type=int, default=None, help="计划年份")


def build_parser() -> argparse.ArgumentParser:
    from . import __version__

    parser = argparse.ArgumentParser(prog="auto_watch")
    parser.add_argument(
        "-V", "--version", action="version",
        version=f"auto_watch {__version__}",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="交互式生成配置文件")
    init.add_argument("-c", "--config", default="config.json")
    init.add_argument("-f", "--force", action="store_true", help="覆盖已存在的文件")
    init.add_argument("--platform-id", default="")
    init.add_argument("--plan-type", default="公需课")
    init.add_argument("--plan-name", default="")
    init.add_argument("--plan-year", type=int, default=2026)
    init.set_defaults(func=cmd_init)

    login = sub.add_parser("login", help="验证登录")
    login.add_argument("-c", "--config", default="config.json")
    login.add_argument(
        "--ocr",
        choices=("template", "ddddocr"),
        default="template",
        help="验证码识别引擎（template 内置零依赖，ddddocr 需额外安装）",
    )
    login.set_defaults(func=cmd_login)

    tui = sub.add_parser("tui", help="打开图形界面（配置账号 + 实时观看进度）")
    tui.add_argument("-c", "--config", default="config.json")
    tui.set_defaults(func=cmd_tui)

    plans = sub.add_parser("plans", help="列出培训计划")
    plans.add_argument("-c", "--config", default="config.json")
    _add_plan_args(plans)
    plans.set_defaults(func=cmd_plans)

    courses = sub.add_parser("courses", help="列出计划下的课程")
    courses.add_argument("-c", "--config", default="config.json")
    courses.add_argument(
        "-p", "--progress", action="store_true",
        help="查询每门课的真实进度（逐门查详情，较慢）",
    )
    _add_plan_args(courses)
    courses.set_defaults(func=cmd_courses)

    study = sub.add_parser("study", help="自动学习未完成课程")
    study.add_argument("-c", "--config", default="config.json")
    study.add_argument("--limit", type=int, default=None, help="最多学几门课")
    study.add_argument("--yes", action="store_true", help="确认真正提交学时")
    _add_plan_args(study)
    study.set_defaults(func=cmd_study)

    return parser


def _force_utf8() -> None:
    """UTF-8 输出 + 把 Windows 控制台也切到 UTF-8。

    只改程序输出是不够的：Windows 控制台默认 GBK，会把 UTF-8 字节
    按 GBK 解码成「涓枃娴嬭瘯」。必须同时切换控制台代码页。
    """
    import sys

    if sys.platform == "win32":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            kernel32.SetConsoleOutputCP(65001)
            kernel32.SetConsoleCP(65001)
        except Exception:
            pass

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def main(argv: list[str] | None = None) -> int:
    _force_utf8()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        return args.func(args)
    except NetworkError as exc:
        # 网络类异常在任何子命令里都可能发生，统一给一句人话
        print(f"网络错误：{exc}", file=sys.stderr)
        return 4
    except DomainError as exc:
        print(f"操作失败：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已取消", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())