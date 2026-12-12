from datetime import datetime, timezone
from typing import Protocol
from ..models import Video


class Discoverer(Protocol):
    """Mỗi nền tảng (youtube, tiktok...) cài một lớp theo giao diện này."""
    platform: str

    def search(self, query: str, limit: int) -> list[Video]: ...


def views_per_hour(v: Video, now: datetime | None = None) -> float:
    if v.published_at is None:
        return 0.0
    now = now or datetime.now(timezone.utc)
    hours = max((now - v.published_at).total_seconds() / 3600, 1.0)   # sàn 1 giờ để video mới đăng không vọt điểm
    return v.views / hours


def is_viral(v: Video, min_views_per_hour: float = 500, min_views_unknown_age: int = 50_000,
             now: datetime | None = None) -> bool:
    """Viral = tốc độ tăng view. Không rõ ngày đăng thì mới dùng tổng view."""
    if v.published_at is None:
        return v.views >= min_views_unknown_age
    return views_per_hour(v, now) >= min_views_per_hour
