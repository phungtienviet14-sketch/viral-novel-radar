"""Tìm truyện gốc tiếng Trung. Chỉ tra cứu tên qua nguồn công khai; không cào nội dung ở đây
(việc cào do truyen-dich-viet đảm nhiệm, có allowlist riêng)."""
from difflib import SequenceMatcher
from typing import Protocol
from ..models import NovelIdea, SourceMatch


class SourceIndex(Protocol):
    def lookup(self, query: str) -> list[tuple[str, str, str]]:
        """Trả về [(title_zh, site, url)]."""


def find_source(idea: NovelIdea, index: SourceIndex, min_score: float = 0.6) -> SourceMatch | None:
    query = idea.title_zh_guess or idea.title_vi
    if not query:
        return None
    best: SourceMatch | None = None
    for title_zh, site, url in index.lookup(query):
        score = SequenceMatcher(None, query, title_zh).ratio()
        if score >= min_score and (best is None or score > best.score):
            best = SourceMatch(idea_key=idea.video_key, title_zh=title_zh,
                               source_site=site, source_url=url, score=score)
    return best
