"""事件发布端口（观察者模式的 Subject）。

业务层通过它广播进度，具体谁来监听、怎么渲染完全解耦。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..domain.events import ProgressEvent


@runtime_checkable
class EventPublisher(Protocol):
    def publish(self, event: ProgressEvent) -> None:
        """广播一条事件。实现方必须保证不会因为渲染异常影响业务。"""
        ...
