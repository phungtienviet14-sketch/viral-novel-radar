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


_EXISTING = "Bộ này là «{title}»{blurb}. Trang khác đã có bản dịch, bạn đọc thử ở: {urls} (bản dịch đó không phải của mình)."


def compose_existing_reply(idea: NovelIdea, urls: list[str]) -> str:
    """Trỏ sang bản dịch công khai của người khác: chỉ dẫn link, nói rõ không phải bản của mình."""
    blurb = f" ({idea.genre})" if idea.genre else ""
    return _EXISTING.format(title=idea.title_vi or idea.title_zh_guess or "?", blurb=blurb, urls=" , ".join(urls))


_HONEST = "Video nhắc tới bộ «{title}»{blurb}. Mình chưa tìm được bản đọc đáng tin để gửi link, nên chưa dám chỉ chỗ đọc."


def compose_honest_reply(idea: NovelIdea) -> str:
    """Khi CHƯA có truyện gốc/bản dịch: chỉ nói lại đúng tên mà video đã nói, nói thẳng là chưa có link.
    Không tự nhận là người dịch, không bịa link, không đoán tên Trung."""
    blurb = f" ({idea.genre})" if idea.genre else ""
    return _HONEST.format(title=idea.title_vi, blurb=blurb)
