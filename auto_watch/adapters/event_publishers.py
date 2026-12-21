"""事件发布的实现。

提供三个东西：
    NullPublisher   什么都不做（便于测试与非交互场景）
    ListPublisher   收集事件（测试用）
    MultiPublisher  分发给多个订阅者（TUI + 文件日志）
"""

from __future__ import annotations

from ..domain.events import ProgressEvent


class NullPublisher:
    """实现 EventPublisher，但丢弃一切事件。"""

    def publish(self, event: ProgressEvent) -> None:
        return None


class ListPublisher:
    """把事件存进列表，方便断言。"""

    def __init__(self) -> None:
        self.events: list[ProgressEvent] = []

    def publish(self, event: ProgressEvent) -> None:
        self.events.append(event)

    def of_kind(self, kind):
        return [e for e in self.events if e.kind == kind]


class MultiPublisher:
    """分发给多个订阅者。

    单个订阅者抛异常不能影响学习流程——渲染出错不该让刷课中断。
    """

    def __init__(self, subscribers) -> None:
        self._subscribers = list(subscribers)
        self.errors: list[tuple[object, Exception]] = []

    def publish(self, event: ProgressEvent) -> None:
        for subscriber in self._subscribers:
            try:
                subscriber.publish(event)
            except Exception as exc:  # 隔离渲染层故障
                self.errors.append((subscriber, exc))
