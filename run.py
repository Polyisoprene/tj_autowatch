"""PyInstaller / 直接运行 的统一入口。

不用 python -m 的形式，因为 PyInstaller 需要真正的脚本入口文件。

这里做两件打包相关的事：

1. 统一 UTF-8 输出，并把 Windows 控制台切到 UTF-8
   Windows 控制台默认是 GBK（CP936）。中文输出有两条路，都有坑：
     - 输出 GBK：遇到 GBK 表示不了的字符会 UnicodeEncodeError 崩溃；
       而且被管道/重定向时，接收方通常按 UTF-8 解码，照样乱码。
     - 输出 UTF-8 但控制台还是 GBK：控制台按 GBK 解码，变成「涓枃娴嬭瘯」。
   所以必须成对处理：程序输出 UTF-8 + 把控制台代码页切成 65001。
   代码页切换失败（老系统/被重定向）时退回 errors='replace'，不会崩溃。

2. 预导入 textual 的全部控件
   textual.widgets 用 __getattr__ 做延迟加载，运行时才调用
   import_module(f"._{camel_to_snake(name)}")。PyInstaller 的静态分析
   看不到这种动态路径，会把 _tab_pane / _tabs 之类漏掉，
   导致打包后一运行 tui 就 ModuleNotFoundError。
"""

import sys


def _setup_console_encoding() -> None:
    """UTF-8 输出 + 让 Windows 控制台也切到 UTF-8。"""
    if sys.platform == "win32":
        _switch_windows_console_to_utf8()

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            # 流不支持重配置（例如被重定向到不支持的对象）
            pass


def _switch_windows_console_to_utf8() -> None:
    """把 Windows 控制台代码页切成 65001（UTF-8）。

    只在实际连着控制台时有效；被重定向或没有控制台时静默跳过。
    """
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        # STD_OUTPUT_HANDLE = -11, STD_ERROR_HANDLE = -12
        for handle_id in (-11, -12):
            handle = kernel32.GetStdHandle(handle_id)
            if handle and handle != -1:
                kernel32.SetConsoleOutputCP(65001)
        # 同时设置控制台输入代码页，避免中文输入有同样问题
        kernel32.SetConsoleCP(65001)
    except Exception:
        # 任何失败都不影响主流程
        pass


def _preload_textual_widgets() -> None:
    """预导入 textual.widgets 里的所有控件。

    textual 为了加快启动，用模块级 __getattr__ 延迟导入控件，
    实际调用的是 import_module("._tab_pane", package="textual.widgets")。
    PyInstaller 分析不出这条动态路径，打包后会缺模块。

    这里遍历 __all__ 把每个名字都取一次，强制触发真实导入，
    让 PyInstaller 的 import 分析能看到全部依赖。
    """
    try:
        import textual.widgets as widgets
    except ImportError:
        return

    for name in getattr(widgets, "__all__", ()):
        try:
            getattr(widgets, name)
        except Exception:
            # 某个控件导入失败不应影响整体启动
            continue


def main() -> int:
    _setup_console_encoding()
    _preload_textual_widgets()

    from auto_watch.__main__ import main as entry

    return entry()


if __name__ == "__main__":
    sys.exit(main())
