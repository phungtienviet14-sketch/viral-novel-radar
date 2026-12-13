"""TikTok không có API miễn phí để tìm/đọc video người khác: bạn dán danh sách URL, radar chỉ ghi nhận."""
import re
from ..models import Video

_TIKTOK = re.compile(r"^https://(?:www\.|m\.|vm\.|vt\.)?tiktok\.com/(?:@[\w.\-]+/video/)?(\w+)")


def from_urls(urls: list[str]) -> list[Video]:
    out = []
    for u in (x.strip() for x in urls):
        m = _TIKTOK.match(u)
        if m:
            out.append(Video(platform="tiktok", video_id=m.group(1), url=u))
    return out
