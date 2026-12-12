"""Hạn mức theo ngày, lưu trong SQLite (rate_log): dùng cho quota YouTube và số lượt gọi DeepSeek."""
from .store import Store


class QuotaExceeded(RuntimeError):
    pass


class QuotaGuard:
    def __init__(self, store: Store, kind: str, daily_budget: int):
        self.store, self.kind, self.daily_budget = store, kind, daily_budget

    def spend(self, units: int = 1) -> None:
        if self.store.used_today((self.kind,)) + units > self.daily_budget:
            raise QuotaExceeded(f"{self.kind}: vượt hạn mức ngày {self.daily_budget}")
        self.store.record(self.kind, units)
