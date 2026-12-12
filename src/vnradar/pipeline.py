"""Các bước của pipeline, mỗi bước nhận phụ thuộc tiêm vào (dễ test, chạy từng bước độc lập).
Thứ tự theo chi phí tăng dần: quét -> phụ đề -> ý tưởng (luật trước, DeepSeek sau) -> tra truyện gốc -> đề xuất."""
from __future__ import annotations
from datetime import datetime
from pathlib import Path
from typing import Callable
from .discover.base import Discoverer, is_viral
from .extract.transcript import Extractor, extract_text
from .handoff.translator import enqueue_proposal
from .ideas.extractor import extract_ideas
from .models import Stage
from .source.finder import SourceIndex, find_source
from .source.hanviet import HanVietIndex, find_source_hv
from .store import Store, utcnow


def step_discover(store: Store, d: Discoverer, query: str, limit: int = 20, only_viral: bool = True,
                  min_views_per_hour: float = 100) -> int:
    new = 0
    for v in d.search(query, limit):
        if only_viral and not is_viral(v, min_views_per_hour):
            continue
        new += store.upsert(v)
    return new


def step_extract(store: Store, extractors: list[Extractor], now: datetime | None = None) -> int:
    n = 0
    for v in store.by_stage(Stage.DISCOVERED):
        text = extract_text(v.url, extractors)
        if text:
            v.transcript, v.transcript_at, v.stage = text, now or utcnow(), Stage.TEXT_EXTRACTED
            store.save(v)
            n += 1
    return n


def step_ideas(store: Store, llm: Callable[[str], str] | None, max_chunks: int = 4) -> int:
    n = 0
    for v in store.by_stage(Stage.TEXT_EXTRACTED):
        ideas = extract_ideas(v.key, v.transcript, llm, max_chunks, title=v.title)
        store.replace_ideas(v.key, ideas)
        v.stage = Stage.IDEA_EXTRACTED if ideas else Stage.REJECTED
        store.save(v)
        n += len(ideas)
    return n


def step_match(store: Store, index: SourceIndex, min_score: float = 0.6, hv: HanVietIndex | None = None,
               llm: Callable[[str], str] | None = None) -> int:
    n = 0
    for v in store.by_stage(Stage.IDEA_EXTRACTED):
        hit = False
        for idea in store.ideas_of(v.key):
            # Hán Việt ngược trước (xác định, 0 đồng), tên Trung do LLM đoán chỉ là phương án sau
            m = (find_source_hv(idea, hv, llm) if hv else None) or find_source(idea, index, min_score)
            if m:
                store.save_match(m)
                hit = True
                n += 1
        if hit:
            v.stage = Stage.SOURCE_MATCHED
            store.save(v)
    return n


def step_handoff(store: Store, outbox: Path) -> int:
    n = 0
    for v in store.by_stage(Stage.SOURCE_MATCHED):
        for idea in store.ideas_of(v.key):
            m = store.match_of(idea.key)
            if m:
                enqueue_proposal(m, outbox, idea)
                n += 1
        v.stage = Stage.HANDED_OFF
        store.save(v)
    return n
