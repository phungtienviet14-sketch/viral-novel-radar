"""TikTok không có API miễn phí để tìm/đọc video người khác: bạn dán danh sách URL, radar chỉ ghi nhận."""
import re
from typing import Callable
from ..models import Video

_TIKTOK = re.compile(r"^https://(?:www\.|m\.|vm\.|vt\.)?tiktok\.com/(?:@[\w.\-]+/video/)?(\w+)")


def from_urls(urls: list[str], fetch: Callable[[str], Video | None] | None = None) -> list[Video]:
    """`fetch` đọc tiêu đề, mô tả và id thật của video (link rút gọn đổi thành id số, trùng với link dán trên web).
    Không đọc được thì giữ link như đã dán."""
    out = []
    for u in (x.strip() for x in urls):
        m = _TIKTOK.match(u)
        if m:
            out.append((fetch and fetch(u)) or Video(platform="tiktok", video_id=m.group(1), url=u))
    return out
