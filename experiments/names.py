"""Luật (0 đồng) nhận câu hỏi tên truyện/phim và rút tên từ mô tả, bình luận. Hàm thuần, không gọi mạng."""
from __future__ import annotations
import re

import common  # noqa: F401  (đưa src/ vào sys.path)
from vnradar.reply.intent import asks_novel_name, fold

# Hỏi tên người, nhạc... không phải hỏi tên truyện.
_NOT_TITLE = re.compile(r"\bten\s+(cua\s+)?(may\s+)?(nam|nu|nv|nhan vat|dien vien|nhac|bai|fb|facebook|kenh|nnu\d?|nam9|nu9|na9|dv)\b")
# "phim gì mà ...", "phim nào cũng ...": than phiền, không phải xin tên.
_RANT = re.compile(r"\b(phim|truyen) (gi|nao) (cung|ma|het|toan|kich|xam|ngang)\b|\bgiong.{0,15}\bphim\b"
                   r"|\bco (phim|bo)( phim| truyen)? nao\b|\bchua (bao gio )?(co|thay|xem).{0,40}\bnao\b|^phim gi (ma|het)\b")
_ASK_STORY = re.compile(
    r"\b(ten|xin|cho xin|cho minh xin|xin cho)\b.{0,20}\b(truyen|tieu thuyet)\b|\btruyen (gi|nao|ten gi|la gi)\b"
    r"|\bten (bo )?(truyen|tieu thuyet)\b|\bdoc truyen.{0,20}\b(o dau|web nao|o web)\b|\bco truyen (chu |tranh )?(ko|k|khong)\b")
_ASK_FILM = re.compile(
    r"\b(ten|xin|cho xin|cho minh xin|xin cho)\b.{0,20}\bphim+\b|\bphim (gi|nao|ten gi|la gi)\b|\bten (bo )?phim+\b"
    r"|\bphim (nay )?ten (la )?(gi|j)\b|\bxem (phim )?(nay )?o dau\b")
_ASK_BARE = re.compile(r"^(cho |xin |cho minh xin |cho e xin |cho em xin )?(xin )?(ten|ten ad oi|ten voi|ten di)\W*$"
                       r"|\b(xin|cho xin|cho minh xin) ten\b|\b(bo|cai) (nay|do) ten (la )?(gi|j)\b|^ten (la )?(gi|j)\b")


def question_kind(text: str) -> str | None:
    """"story" | "film" | "any" (hỏi tên nhưng không nói truyện hay phim) | None."""
    t = fold(text).strip()
    if len(t) > 300:            # bình luận dài hiếm khi là câu hỏi xin tên
        return None
    if _ASK_STORY.search(t):
        return "story"
    if _NOT_TITLE.search(t) or _RANT.search(t):
        return None
    if _ASK_FILM.search(t):
        return "film"
    if asks_novel_name(text) or _ASK_BARE.search(t):
        return "any"
    return None


def is_name_question(text: str) -> bool:
    return question_kind(text) is not None


_CJK = r"一-鿿㐀-䶿"
# "Tên truyện: X", "Tên Phim : X", "Truyện: X", "cuốn này là: X". "Mô tả truyện:", "Cốt truyện:" không tính.
_LABEL = re.compile(
    r"(?im)(?:\bt[eê]n\s+(?:g[oố]c\s+)?(?:b[oộ]\s+)?(?:truy[eệ]n|ti[eể]u thuy[eế]t|phim)(?:\s+ch[uữ])?(?:\s+g[oố]c)?"
    r"|^[^\w\n]{0,4}(?:b[oộ]\s+)?truy[eệ]n(?:\s+g[oố]c)?|\b(?:cu[oố]n|b[oộ]|truy[eệ]n) n[aà]y l[aà])\s*[:：]\s*(.{3,120})")
_BOOK = re.compile(r"《\s*([^》\n]{2,60}?)\s*》")
_AUTHOR = re.compile(r"(?i)t[aá]c gi[aả]\s*[:：]\s*([^\n\-|(（,.]{2,40})")


def clean_title(s: str) -> str:
    """Bỏ hashtag, mã video, tên kênh, emoji và dấu câu thừa quanh tên."""
    s = re.split(r"\s*(?:\||#|\s--|\s+-\s+(?=[A-Z0-9]{8,}\b)|https?://|\(F\d|\(tên|[(（]\s*《?[\u4e00-\u9fff])", s.strip())[0]
    s = re.sub(rf"[^\w{_CJK}\s,.:;!?'’\-–()&，：！？]+", " ", s)
    return re.sub(r"\s+", " ", s).strip(" .,:;!-–")


def labelled_titles(text: str) -> list[str]:
    """Tên có nhãn rõ ràng: dùng cho mô tả và mọi bình luận."""
    found = [clean_title(m) for m in _LABEL.findall(text)] + [m.strip() for m in _BOOK.findall(text)]
    return list(dict.fromkeys(t for t in found if 2 <= len(t) <= 120))


def author_in(text: str) -> str:
    m = _AUTHOR.search(text)
    return clean_title(m.group(1)) if m else ""


# Đuôi lịch sự hay đi sau tên trong câu trả lời: "... nha^^", "... đây nè".
_TAIL = re.compile(r"(?i)\s*(?:\b(?:nha|nhé|nhe|ạ|nè|đó|đấy|á|nhen|bạn|bn|b)\b|\bđây\b|\^+|~|<3|:\)+)+\s*$")


def answer_titles(reply: str) -> list[str]:
    """Rút tên từ CÂU TRẢ LỜI cho một câu hỏi xin tên. Chỉ nhận khi hình dạng giống một tên:
    có nhãn/《》, chuỗi chữ Hán dài, hoặc cả câu ngắn viết hoa kiểu tên truyện. Còn lại để LLM xét."""
    reply = re.sub(r"^\s*@@?[\w.\-]+\s*", "", reply.replace("\u200b", "")).strip()
    got = labelled_titles(reply)
    if got:
        return got
    zh = re.findall(rf"[{_CJK}][{_CJK}，、：！？,!?]{{3,}}[{_CJK}]", reply)
    if zh:
        return zh[:2]
    line = reply.split("\n")[0]
    for _ in range(2):
        line = _TAIL.sub("", line)
    line = clean_title(line.split(". ")[0])
    words = [w for w in line.split() if w[:1].isalpha()]
    if 3 <= len(words) <= 20 and len(line) <= 100 and sum(w[0].isupper() for w in words) >= max(3, 0.6 * len(words)):
        return [line]
    return []
