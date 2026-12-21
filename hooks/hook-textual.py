"""PyInstaller hook：收集 textual 的全部控件模块。

为什么需要这个 hook：
    textual.widgets 用了模块级 __getattr__ 做延迟加载，
    运行时才 import_module("._tab_pane", package="textual.widgets")。
    PyInstaller 的静态分析只能看到 import 语句，看不到这条动态路径，
    于是把 _tab_pane / _tabs 之类的模块漏掉，打包后一跑 tui 就报
    ModuleNotFoundError: No module named 'textual.widgets._tab_pane'。

这里显式把 textual.widgets 下的所有子模块和包内数据文件都收集进来。
"""

import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files


def _camel_to_snake(name: str) -> str:
    """与 textual 内部的转换规则保持一致。"""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


# 收集 textual 的数据文件（.tcss 样式表等）
datas = collect_data_files("textual")

hiddenimports: list[str] = []

try:
    import textual.widgets as _widgets
except Exception:
    _widgets = None

if _widgets is not None:
    for name in getattr(_widgets, "__all__", ()):
        hiddenimports.append(f"textual.widgets._{_camel_to_snake(name)}")
        # 控件自身可能还有模块级子模块
        hiddenimports.append(f"textual.widgets._{_camel_to_snake(name)}")

# 兜底：直接扫描包目录，把所有子模块都收进来，
# 避免 textual 未来新增控件时 hook 失效。
try:
    import textual as _textual

    package_dir = Path(_textual.__file__).parent
    for path in package_dir.rglob("*.py"):
        relative = path.relative_to(package_dir).with_suffix("")
        parts = list(relative.parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if not parts:
            continue
        module = "textual." + ".".join(parts)
        hiddenimports.append(module)
except Exception:
    pass

hiddenimports = sorted(set(hiddenimports))
