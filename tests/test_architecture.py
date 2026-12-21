"""架构约束测试：防止外部库泄漏到内层。

这类测试让依赖倒置成为可验证的规则，而不是口头约定。
"""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "auto_watch"

FORBIDDEN_IN_DOMAIN = {"httpx", "ddddocr", "requests"}
FORBIDDEN_IN_SERVICES = {"httpx", "ddddocr"}


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                modules.add(node.module.split(".")[0])
    return modules


def test_domain_has_no_third_party_imports():
    for path in (PACKAGE / "domain").glob("*.py"):
        leaked = imported_modules(path) & FORBIDDEN_IN_DOMAIN
        assert not leaked, f"{path.name} 不应导入 {leaked}"


def test_services_do_not_import_adapters():
    for path in (PACKAGE / "services").glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "adapters" not in source, f"{path.name} 不应依赖适配器层"
        leaked = imported_modules(path) & FORBIDDEN_IN_SERVICES
        assert not leaked, f"{path.name} 不应导入 {leaked}"


def test_ports_do_not_import_adapters():
    for path in (PACKAGE / "ports").glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "adapters" not in source, f"{path.name} 不应依赖适配器层"
