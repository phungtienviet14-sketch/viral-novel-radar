"""Nối ngược từ web dịch: truyện nào đã nằm trong thư viện, đã dịch bao nhiêu chương, địa chỉ web là gì.

Nguồn duy nhất là catalog.jsonl do `python -m scripts.export_catalog` (truyen-dich-viet) xuất ra: radar không gọi
mạng, không đoán link. Chưa xuất lại danh mục thì trạng thái cũ; muốn thấy bản dịch mới thì xuất lại.
"""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from .hanviet import Row, load_rows


@dataclass(frozen=True)
class LibraryState:
    state: str                  # translated | in_library | not_in_library
    web_url: str = ""
    translated_chapters: int = 0
    total_chapters: int = 0

    def link_for_reply(self, min_chapters: int = 20) -> tuple[str | None, int]:
        """Cặp (novel_url, translated_chapters) đưa thẳng vào plan_replies; chưa đủ chương thì không có link."""
        if self.state == "translated" and self.web_url and self.translated_chapters >= min_chapters:
            return self.web_url, self.translated_chapters
        return None, self.translated_chapters


class Library:
    def __init__(self, rows: list[Row]):
        self._by_url = {r.url: r for r in rows}

    @classmethod
    def from_jsonl(cls, path: Path) -> "Library":
        return cls(load_rows(path))

    def __contains__(self, source_url: str) -> bool:
        r = self._by_url.get(source_url)
        return bool(r and r.novel_id)

    def state(self, source_url: str) -> LibraryState:
        r = self._by_url.get(source_url)
        if r is None or not r.novel_id:
            return LibraryState("not_in_library")
        if r.translated_chapters > 0 and r.web_url:
            return LibraryState("translated", r.web_url, r.translated_chapters, r.total_chapters)
        return LibraryState("in_library", r.web_url, r.translated_chapters, r.total_chapters)
