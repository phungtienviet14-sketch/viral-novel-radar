"""Lọc ngay ở bước quét: radar cần truyện chữ, nên phim ngắn/review phim/hoạt hình và kể lại truyện tranh bị bỏ
trước khi tốn phụ đề và DeepSeek. Chỉ dùng tiêu đề, tên kênh, mô tả, thẻ mà videos.list đã trả (không thêm quota).

Truyện đời/tâm sự người Việt tự viết cũng bỏ (không có bản gốc tiếng Trung).

Đo trên 58 video gán nhãn tay (12/2026): bỏ 34/36 phim, 8/12 truyện tranh, giữ 4/4 truyện chữ Trung, 5/6 truyện
Việt. Quy tắc được chỉnh trên chính 58 video đó nên số thật trên video mới sẽ kém hơn.
"""
from __future__ import annotations
import re
import unicodedata
from ..models import Video

# Tiêu đề/kênh tự nhận là đọc truyện chữ: giữ, dù mô tả có nhồi từ khóa phim hay truyện tranh.
_TEXT = re.compile(r"truyện audio|audio truyện|đọc truyện|nghe truyện|kể truyện|kể chuyện|truyện ngắn|truyện chữ|\baudio\b")
_COMIC = re.compile(r"truyện ?tranh|truyentranh|manhwa|manhua|\bmanga\b|\bcomic")
# Trong tiêu đề/kênh một chữ "phim" là đủ; trong mô tả thì không (kênh đọc truyện hay nhồi "bộ phim hot"),
# nên mô tả/thẻ chỉ tính các cụm nói về chính video.
_FILM_HEAD = re.compile(r"\bphim\b|\bdrama\b|viet ?sub|\bsub\b|lồng tiếng|hoạt hình|donghua|\bpreview\b|\bvtv|truyền hình|\brạp\b")
_FILM_BODY = re.compile(r"phim ngắn|short ?drama|cdrama|chinese ?drama|hoạt hình trung quốc|hoathinh|phimngan|phimhoathinh|diễn viên:")


# Truyện đời/tâm sự người Việt tự viết: không có bản gốc tiếng Trung nên khỏi tốn AI. Có từ chỉ thể loại truyện
# Trung thì vẫn giữ (kênh đọc truyện đêm khuya cũng đọc cả tiên hiệp, ngôn tình).
_VN_STORY = re.compile(r"truyện đêm khuya|chuyện đêm khuya|thầm kín|truyện đời|chuyện đời")
_CN_GENRE = re.compile(r"tiên hiệp|huyền huyễn|tu tiên|ngôn tình|xuyên không|trùng sinh|tổng tài|hệ thống|đô thị|mạt thế")


def _norm(s: str) -> str:
    return unicodedata.normalize("NFC", s).casefold()


def skip_reason(v: Video) -> str | None:
    """"phim", "truyện tranh" hoặc "truyện Việt" nếu video không cần cho radar; None thì giữ."""
    head = _norm(f"{v.title} | {v.channel}")
    if _VN_STORY.search(head) and not _CN_GENRE.search(head):
        return "truyện Việt"
    if _TEXT.search(head):
        return None
    if _COMIC.search(head):
        return "truyện tranh"
    if _FILM_HEAD.search(head) or _FILM_BODY.search(_norm(f"{v.description} | {' , '.join(v.tags)}")):
        return "phim"
    return None
