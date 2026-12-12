"""Từ transcript -> NovelIdea. LLM gọi qua hàm `llm` tiêm vào (dễ test, đổi nhà cung cấp)."""
import json
from typing import Callable
from ..models import NovelIdea

PROMPT = (
    "Đây là transcript video review truyện chữ. Trả về JSON với các khóa: "
    "title_vi, title_zh_guess, genre, premise (<=60 từ), confidence (0-1). "
    "Nếu không nhắc tên truyện thì title_vi=null.\n\n{text}"
)


def extract_idea(video_key: str, transcript: str, llm: Callable[[str], str]) -> NovelIdea | None:
    if not transcript.strip():
        return None
    raw = llm(PROMPT.format(text=transcript[:6000]))
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return NovelIdea(video_key=video_key, **{k: data.get(k) for k in
                     ("title_vi", "title_zh_guess", "genre", "premise", "confidence") if data.get(k) is not None})
