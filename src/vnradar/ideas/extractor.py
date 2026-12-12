"""Transcript -> danh sách NovelIdea (một video có thể nhắc nhiều truyện).
Thứ tự rẻ nhất: luật (tên trong 《》 hoặc ngoặc kép sau chữ "truyện") rồi mới LLM, chia transcript thành đoạn
thay vì cắt cứng 6000 ký tự. Chỉ rút TÊN, THỂ LOẠI, TÓM TẮT tự viết lại: không chép câu chữ của video gốc."""
from __future__ import annotations
import json
import re
from typing import Callable
from ..models import NovelIdea

PROMPT = (
    "Đây là một đoạn transcript video review truyện chữ. Liệt kê MỌI truyện được nhắc tới. "
    'Trả về JSON dạng {{"novels":[{{"title_vi":..., "title_zh_guess":..., "genre":..., '
    '"premise":..., "confidence":...}}]}}. premise: tóm tắt cốt truyện bằng lời của bạn, tối đa 60 từ, '
    "không trích nguyên văn transcript. confidence từ 0 đến 1. Không nhắc tên truyện thì trả "
    '{{"novels":[]}}. Tiêu đề video thường chứa tên truyện: dùng nó làm gợi ý. Phim, game, đồ chơi '
    "không phải truyện chữ thì bỏ qua.\n\nTiêu đề video: {title}\n\nTranscript:\n{text}"
)
_CJK = re.compile(r"[\u4e00-\u9fff]")
_RULES = [re.compile(r"《([^》]{2,40})》"), re.compile(r"truyện\s+[\"“]([^\"”]{2,60})[\"”]", re.I)]


def chunk_text(text: str, size: int = 3000, overlap: int = 200, max_chunks: int = 4) -> list[str]:
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []
    out, i = [], 0
    while i < len(text) and len(out) < max_chunks:
        out.append(text[i:i + size])
        i += size - overlap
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
                  max_chunks: int = 4, title: str = "") -> list[NovelIdea]:
    if not transcript.strip():
        return []
    found: list[dict] = []

    def merge(item: dict) -> None:
        names = {_norm(item.get("title_vi")), _norm(item.get("title_zh_guess"))} - {""}
        for ex in found:       # cùng một truyện nếu trùng tên Việt HOẶC tên Trung với ý tưởng đã có
            if names & ({_norm(ex.get("title_vi")), _norm(ex.get("title_zh_guess"))} - {""}):
                ex.update({k: v for k, v in item.items() if v not in (None, "")})
                return
        if names:
            found.append(dict(item))

    for t in rule_titles(transcript):
        merge({"title_zh_guess": t, "confidence": 0.5} if _CJK.search(t) else {"title_vi": t, "confidence": 0.5})
    if llm is not None:
        for chunk in chunk_text(transcript, max_chunks=max_chunks):
            for it in _parse(llm(PROMPT.format(title=title, text=chunk))):
                merge(it)
    ideas = []
    for n, d in enumerate(found):
        try:
            ideas.append(NovelIdea(video_key=video_key, idx=n, **{k: d[k] for k in
                         ("title_vi", "title_zh_guess", "genre", "premise", "confidence") if k in d}))
        except ValueError:      # confidence ngoài [0,1] hoặc sai kiểu: bỏ ý tưởng đó, không làm sập cả lô
            continue
    for n, i in enumerate(ideas):
        i.idx = n
    return ideas


def extract_idea(video_key: str, transcript: str, llm: Callable[[str], str]) -> NovelIdea | None:
    """Giữ tương thích: ý tưởng đầu tiên."""
    got = extract_ideas(video_key, transcript, llm)
    return got[0] if got else None
