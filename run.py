"""PyInstaller / 直接运行 的统一入口。

不用 python -m 的形式，因为 PyInstaller 需要真正的脚本入口文件。

这里额外做一件事：把标准输出强制成 UTF-8。
Windows 控制台默认是 cp936 / cp1252，打印中文帮助信息会抛
UnicodeEncodeError 直接崩溃（CI 上就是这么挂的，真实用户也会遇到）。
"""

import sys


def _force_utf8() -> None:
    """把 stdout/stderr 切到 UTF-8，无法编码的字符降级替换而不是崩溃。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            # 某些被重定向的流不支持重配置，忽略即可
            pass


def main() -> int:
    _force_utf8()
    from auto_watch.__main__ import main as entry

    return entry()


if __name__ == "__main__":
    sys.exit(main())
