"""Tìm truyện gốc tiếng Trung. Chỉ tra cứu tên qua chỉ mục đã có; không cào nội dung ở đây
(việc cào do truyen-dich-viet đảm nhiệm, có allowlist riêng)."""
from __future__ import annotations
import json
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Protocol
from ..models import NovelIdea, SourceMatch

_CJK = re.compile(r"[一-鿿]")


class SourceIndex(Protocol):
    def lookup(self, query: str) -> list[tuple[str, str, str]]:
        """Trả về [(title_zh, site, url)]."""


class CatalogIndex:
    """Chỉ mục ngoại tuyến từ file JSONL xuất từ danh mục truyen-dich-viet: {"title_zh","site","url"} mỗi dòng."""

    def __init__(self, rows: list[tuple[str, str, str]]):
        self.rows = rows

    @classmethod
    def from_jsonl(cls, path: Path) -> "CatalogIndex":
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                rows.append((d["title_zh"], d["site"], d["url"]))
        return cls(rows)

    def lookup(self, query: str) -> list[tuple[str, str, str]]:
        scored = sorted(((SequenceMatcher(None, query, r[0]).ratio(), r) for r in self.rows), reverse=True)
        return [r for s, r in scored[:20] if s >= 0.4]


MIN_ZH_SCORE = 0.9  # tên 4 chữ lệch 1 chữ (0,75) là truyện khác; chỉ mục 16.000 tên thì gần giống có rất nhiều


def find_source(idea: NovelIdea, index: SourceIndex, min_score: float = MIN_ZH_SCORE) -> SourceMatch | None:
    """So khớp CHỈ khi có đoán tên Trung (so tên Việt với tên Trung bằng độ giống chuỗi là vô nghĩa).
    Không có tên Trung thì trả None: idea ở trạng thái needs_source, chờ người hoặc LLM bổ sung."""
    query = idea.title_zh_guess
    if not query or not _CJK.search(query):
        return None
    best: SourceMatch | None = None
    for title_zh, site, url in index.lookup(query):
        score = SequenceMatcher(None, query, title_zh).ratio()
        if score >= min_score and (best is None or score > best.score):
            best = SourceMatch(idea_key=idea.key, title_zh=title_zh, source_site=site, source_url=url, score=score)
    return best
