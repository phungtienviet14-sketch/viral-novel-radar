"""Transcript -> danh sách NovelIdea (một video có thể nhắc nhiều truyện).
Thứ tự rẻ nhất: luật (tên trong 《》 hoặc ngoặc kép sau chữ "truyện") rồi mới LLM, chia transcript thành đoạn
thay vì cắt cứng 6000 ký tự. Chỉ rút TÊN, THỂ LOẠI, TÓM TẮT tự viết lại: không chép câu chữ của video gốc."""
from __future__ import annotations
import json
import re
from typing import Callable
from ..models import NovelIdea

PROMPT = (
    "Đây là một đoạn transcript video review/kể truyện. Liệt kê MỌI truyện được nhắc tới. "
    'Trả về JSON dạng {{"novels":[{{"title_vi":..., "title_zh_guess":..., "genre":..., '
    '"premise":..., "confidence":..., "author_vi":..., "characters_vi":[...]}}]}}. '
    "title_vi: CHỈ ghi tên riêng của tác phẩm khi video nói ra hoặc tiêu đề ghi rõ đó là tên truyện. "
    "Tiêu đề video thường là câu giật tít tóm tắt tình tiết (kiểu 'Xuyên không thành..., anh làm..., ai ngờ...'): "
    "đó KHÔNG phải tên truyện, không được chép vào title_vi. Không biết tên thì title_vi = null. "
    "title_zh_guess: chỉ ghi khi video nói tên tiếng Trung hoặc đây là tác phẩm nổi tiếng bạn biết chắc; "
    "KHÔNG tự dịch tên Việt hay tiêu đề sang tiếng Trung. "
    "author_vi, characters_vi: chỉ ghi nếu video NÓI RÕ tên tác giả / nhân vật chính (đúng cách đọc trong video), "
    "không thì null hoặc []. premise: tóm tắt cốt truyện bằng lời của bạn, tối đa 60 từ, không trích nguyên văn "
    "transcript. confidence từ 0 đến 1. Đoạn này có kể cốt truyện mà không rõ tên thì vẫn trả một mục với "
    "title_vi = null. Phim đóng, phim truyền hình, kịch ngắn, game, đồ chơi không phải truyện thì trả "
    '{{"novels":[]}}.\n\nTiêu đề video: {title}\n\nTranscript:\n{text}'
)
_CJK = re.compile(r"[\u4e00-\u9fff]")
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")
_RULES = [re.compile(r"《([^》]{2,40})》"), re.compile(r"truyện\s+[\"“]([^\"”]{2,60})[\"”]", re.I)]


def chunk_text(text: str, size: int = 3000, overlap: int = 200, max_chunks: int = 4) -> list[str]:
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []
    out, i = [], 0
    while i < len(text) and len(out) < max_chunks:
        out.append(text[i:i + size])
        i += size - overlap
    if i + overlap < len(text) and max_chunks > 1:    # còn phần chưa đọc: tên truyện hay được nói ở cuối video
        out[-1] = text[-size:]
    return out


# Mô tả video hay ghi nhãn "Tên truyện: ...", "Tác giả: ..." (lần đo E1: 52/63 video lộ tên nằm ở mô tả).
_DESC_TITLE = re.compile(r"(?:^|[\n|•])\s*(?:tên\s+truyện|tên\s+tác\s+phẩm|tác\s+phẩm|truyện\s+gốc|truyện)\s*[:：]\s*"
                         r"([^\n|#•]{2,80})", re.I)
_DESC_AUTHOR = re.compile(r"(?:^|[\n|•])\s*tác\s+giả\s*[:：]\s*([^\n|#•]{2,60})", re.I)
_TRAIL = re.compile(r"[\s.,;:\-–—]+$")


_HEADLINE_AD = re.compile(r"\b(?:full|miễn phí|app|review|reivew|ytb|tiktok|truyện hhn|tập|chương|chap|phần)\b", re.I)


def headline_title(description: str) -> str:
    """Kênh review trên TikTok hay mở mô tả bằng tên truyện, không kèm nhãn: "Tên Truyện | Review ... #hashtag".
    Chỉ nhận đoạn đầu viết hoa từng chữ như một tên riêng; câu giật tít viết thường thì bỏ."""
    head = re.split(r"[|#\n]", description or "", maxsplit=1)[0]
    for part in re.split(r"\s[-–—]\s", head):
        part = re.sub(r"^\W+|\W+$", "", part)
        words = [w for w in part.split() if w[0].isalpha()]
        if (2 <= len(words) <= 18 and not part.isupper() and not _HEADLINE_AD.search(part)
                and sum(w[0].isupper() for w in words) >= 0.8 * len(words)):
            return part
    return ""


def description_hints(description: str, platform: str = "") -> dict:
    """Tên truyện và tác giả mà chủ kênh tự ghi trong mô tả video. Đọc dòng có nhãn rõ; riêng TikTok
    không có nhãn thì đọc tên đứng đầu mô tả (vẫn chỉ là ứng viên cho tới khi khớp truyện gốc)."""
    out: dict = {}
    if m := _DESC_TITLE.search(description or ""):
        raw = m.group(1)
        zh = "".join(_CJK_RUN.findall(raw))      # "Tiên Nghịch (仙逆)": tên Trung và tên Việt tách riêng
        vi = _TRAIL.sub("", re.sub(r"[(（\[【《]?[\u4e00-\u9fff]+[)）\]】》]?", " ", raw).strip().strip("\"“”《》[]()"))
        vi = re.sub(r"\s{2,}", " ", vi).strip()
        if len(zh) >= 2:
            out["title_zh_guess"] = zh
        if len(vi) >= 2:
            out["title_vi"] = vi
    if out and (m := _DESC_AUTHOR.search(description)):
        author = _TRAIL.sub("", m.group(1).strip())
        if author and not _CJK.search(author):
            out["author_vi"] = author
    if not out and platform == "tiktok" and (title := headline_title(description)):
        out["title_vi"] = title
    return out


def rule_titles(text: str) -> list[str]:
    seen: list[str] = []
    for rx in _RULES:
        for m in rx.findall(text):
            t = m.strip()
            if t and t not in seen:
                seen.append(t)
    return seen


def _norm(s: str | None) -> str:
    return re.sub(r"\W+", "", (s or "").lower())


def _parse(raw: str) -> list[dict]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    items = data.get("novels", []) if isinstance(data, dict) else data
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def extract_ideas(video_key: str, transcript: str, llm: Callable[[str], str] | None = None,
                  max_chunks: int = 4, title: str = "", description: str = "") -> list[NovelIdea]:
    hint = description_hints(description, video_key.split(":", 1)[0])
    if not transcript.strip() and not hint:
        return []
    found: list[dict] = []
    nameless: list[dict] = []      # có cốt truyện nhưng video không nói tên: giữ tối đa một để người duyệt

    def merge(item: dict) -> None:
        names = {_norm(item.get("title_vi")), _norm(item.get("title_zh_guess"))} - {""}
        for ex in found:       # cùng một truyện nếu trùng tên Việt HOẶC tên Trung với ý tưởng đã có
            if names & ({_norm(ex.get("title_vi")), _norm(ex.get("title_zh_guess"))} - {""}):
                ex.update({k: v for k, v in item.items() if v not in (None, "")})
                return
        if names:
            found.append(dict(item))
        elif (item.get("premise") or "").strip():
            nameless.append(dict(item))

    if hint:      # chủ kênh tự ghi tên: chắc hơn luật trong lời đọc, nhưng vẫn chỉ là ứng viên khi khớp truyện gốc
        merge({**hint, "confidence": 0.8})
    for t in rule_titles(transcript):
        merge({"title_zh_guess": t, "confidence": 0.5} if _CJK.search(t) else {"title_vi": t, "confidence": 0.5})
    if llm is not None and transcript.strip():
        for chunk in chunk_text(transcript, max_chunks=max_chunks):
            for it in _parse(llm(PROMPT.format(title=title, text=chunk))):
                merge(it)
    if not found and nameless:
        found = [max(nameless, key=lambda d: len(d["premise"]))]
    ideas = []
    for n, d in enumerate(found):
        try:
            kw = {k: d[k] for k in ("title_vi", "title_zh_guess", "genre", "premise", "confidence") if k in d}
            if isinstance(d.get("author_vi"), str):
                kw["author_vi"] = d["author_vi"].strip() or None
            if isinstance(d.get("characters_vi"), list):
                kw["characters_vi"] = [c.strip() for c in d["characters_vi"] if isinstance(c, str) and c.strip()][:6]
            ideas.append(NovelIdea(video_key=video_key, idx=n, **kw))
        except ValueError:      # confidence ngoài [0,1] hoặc sai kiểu: bỏ ý tưởng đó, không làm sập cả lô
            continue
    for n, i in enumerate(ideas):
        i.idx = n
    return ideas


def extract_idea(video_key: str, transcript: str, llm: Callable[[str], str]) -> NovelIdea | None:
    """Giữ tương thích: ý tưởng đầu tiên."""
    got = extract_ideas(video_key, transcript, llm)
    return got[0] if got else None
