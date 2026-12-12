"""Soạn trả lời: giá trị trước (tên truyện, vài chữ giới thiệu), link sau, tự nhận là chủ trang.
Biến thể chọn bằng sha256 của id bình luận (ổn định giữa các lần chạy, vẫn khác nhau giữa các bình luận)."""
from ..keys import stable_id
from ..models import NovelIdea

_VARIANTS = [
    "Bộ này là «{title}»{blurb}. Mình dịch ở đây, bạn xem thử: {url}",
    "Truyện tên «{title}» nha{blurb}. Mình có đăng bản dịch tại {url}",
    "Mình là người dịch bộ «{title}»{blurb}, đọc ở {url} nhé.",
]


def compose_reply(idea: NovelIdea, novel_url: str, comment_id: str) -> str:
    title = idea.title_vi or idea.title_zh_guess or "?"
    blurb = f" ({idea.genre})" if idea.genre else ""
    pick = int(stable_id(comment_id), 16) % len(_VARIANTS)
    return _VARIANTS[pick].format(title=title, blurb=blurb, url=novel_url)
