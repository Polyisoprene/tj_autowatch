"""配置加载与保存。

TUI 需要能够修改账号，所以这里同时提供读写能力。
"""

from __future__ import annotations

import json
import os
import stat
from dataclasses import dataclass, replace
from pathlib import Path

from .domain.models import Credentials


@dataclass(frozen=True)
class AppConfig:
    credentials: Credentials
    plan_type: str = "公需课"
    plan_name: str = ""
    plan_year: int = 2026
    platform_id: str = ""
    max_login_attempts: int = 6
    study_step_seconds: int = 30
    study_pause_seconds: float = 0.2

    # -- 读 -------------------------------------------------------------- #

    @staticmethod
    def from_file(path: str | Path) -> "AppConfig":
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return AppConfig.from_dict(payload)

    @staticmethod
    def from_dict(payload: dict) -> "AppConfig":
        missing = [key for key in ("username", "password") if not payload.get(key)]
        if missing:
            raise ValueError("配置缺少字段或为空：" + ", ".join(missing))
        return AppConfig(
            credentials=Credentials(
                username=str(payload["username"]),
                password=str(payload["password"]),
            ),
            plan_type=str(payload.get("plan_type") or "公需课"),
            plan_name=str(payload.get("plan_name") or ""),
            plan_year=int(payload.get("plan_year") or 2026),
            platform_id=str(payload.get("platform_id") or ""),
            max_login_attempts=int(payload.get("max_login_attempts") or 6),
            study_step_seconds=int(payload.get("study_step_seconds") or 30),
            study_pause_seconds=float(payload.get("study_pause_seconds") or 0.2),
        )

    @staticmethod
    def try_from_file(path: str | Path) -> "AppConfig | None":
        """读不到或格式不对时返回 None，而不是抛异常（TUI 启动时用）。"""
        try:
            return AppConfig.from_file(path)
        except (OSError, ValueError, KeyError):
            return None

    # -- 写 -------------------------------------------------------------- #

    def to_dict(self) -> dict:
        return {
            "username": self.credentials.username,
            "password": self.credentials.password,
            "platform_id": self.platform_id,
            "max_login_attempts": self.max_login_attempts,
            "plan_type": self.plan_type,
            "plan_name": self.plan_name,
            "plan_year": self.plan_year,
            "study_step_seconds": self.study_step_seconds,
            "study_pause_seconds": self.study_pause_seconds,
        }

    def save(self, path: str | Path) -> None:
        target = Path(path)
        target.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        try:
            target.chmod(stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass

    def with_credentials(self, username: str, password: str) -> "AppConfig":
        return replace(
            self,
            credentials=Credentials(username=username, password=password),
        )