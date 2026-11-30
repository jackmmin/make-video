from __future__ import annotations

from abc import ABC, abstractmethod

from ..core.models import Clip


class OrderStrategy(ABC):
    @abstractmethod
    def arrange(self, clips: list[Clip]) -> list[Clip]: ...


class ChronologicalOrder(OrderStrategy):
    def arrange(self, clips: list[Clip]) -> list[Clip]:
        return sorted(clips, key=lambda c: c.start)


class HookFirstOrder(OrderStrategy):
    """Best clip first (retention 'hook'), the rest in source order."""

    def arrange(self, clips: list[Clip]) -> list[Clip]:
        if not clips:
            return []
        best = max(clips, key=lambda c: c.score)
        return [best, *sorted((c for c in clips if c is not best), key=lambda c: c.start)]


ORDER_STRATEGIES: dict[str, OrderStrategy] = {
    "chronological": ChronologicalOrder(),
    "hook_first": HookFirstOrder(),
}


def get_order_strategy(name: str) -> OrderStrategy:
    try:
        return ORDER_STRATEGIES[name]
    except KeyError:
        raise ValueError(f"Unknown order strategy: {name}") from None
