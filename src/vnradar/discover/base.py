from typing import Protocol
from ..models import Video


class Discoverer(Protocol):
    """Mỗi nền tảng (youtube, tiktok...) cài một lớp theo giao diện này."""
    platform: str

    def search(self, query: str, limit: int) -> list[Video]: ...


def is_viral(v: Video, min_views: int = 50_000) -> bool:
    return v.views >= min_views
