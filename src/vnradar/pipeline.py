"""Các bước của pipeline, mỗi bước nhận phụ thuộc tiêm vào (dễ test, chạy từng bước độc lập).
Thứ tự theo chi phí tăng dần: quét -> phụ đề -> ý tưởng (luật trước, DeepSeek sau) -> tra truyện gốc -> đề xuất."""
from __future__ import annotations
import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Callable
from .discover.base import Discoverer, is_viral, views_per_hour
from .discover.filter import skip_reason
from .extract.transcript import Extractor, extract_text
from .handoff.translator import enqueue_proposal
from .ideas.extractor import description_hints, extract_ideas
from .models import SourceMatch, Stage, Unmatched, Video
from .source.finder import SourceIndex, find_source, MIN_ZH_SCORE
from .source.hanviet import HanVietIndex, find_source_hv, title_key
from .store import Store, utcnow


def step_discover(store: Store, d: Discoverer, query: str | list[str], limit: int = 20, only_viral: bool = True,
                  min_views_per_hour: float = 100, skip: Callable[[Video], str | None] | None = skip_reason,
                  skipped: list[tuple[str, Video]] | None = None, min_views_per_hour_short: float | None = None,
                  only_kind: str = "", added: list[Video] | None = None, seen: set[str] | None = None) -> int:
    """Lưu video đang lên. `skip` loại video không phải truyện chữ (None để giữ tất cả); video bị loại không lưu,
    chỉ ghi vào `skipped` để người chạy xem có loại nhầm không. Shorts có ngưỡng viral riêng; `only_kind`
    ("short"/"long") chỉ nhận một loại; `seen` để nhiều lượt quét không xét một video hai lần."""
    seen = set() if seen is None else seen
    new = 0
    for q in [query] if isinstance(query, str) else query:
        for v in d.search(q, limit):
            if v.key in seen or (only_kind and v.kind != only_kind):
                continue
            seen.add(v.key)
            floor = min_views_per_hour
            if v.kind == "short" and min_views_per_hour_short is not None:
                floor = min_views_per_hour_short
            if only_viral and not is_viral(v, floor):
                continue
            reason = skip(v) if skip else None
            if reason:
                if skipped is not None:
                    skipped.append((reason, v))
                continue
            if store.upsert(v):
                new += 1
                if added is not None:
                    added.append(v)
            elif old := store.get(v.key):            # video quét từ trước khi có nhãn độ dài, thể loại
                fill = {f: getattr(v, f) for f in ("duration", "genre", "channel_id") if getattr(v, f) and not getattr(old, f)}
                if fill:
                    store.save(old.model_copy(update=fill))
    return new


def step_extract(store: Store, extractors: list[Extractor], now: datetime | None = None, only_kind: str = "") -> int:
    """Lấy chữ; Shorts làm trước, trong mỗi loại thì video lên nhanh làm trước."""
    n = 0
    at = now or utcnow()
    todo = [v for v in store.by_stage(Stage.DISCOVERED) if not only_kind or v.kind == only_kind]
    todo.sort(key=lambda v: (v.kind != "short", -views_per_hour(v, at)))
    for v in todo:
        text = extract_text(v.url, extractors)
        if text:
            v.transcript, v.transcript_at = text, now or utcnow()
        if text or description_hints(v.description, v.platform):     # mô tả đã ghi tên: không nghe được vẫn tra
            v.stage = Stage.TEXT_EXTRACTED
            store.save(v)
            n += 1
    return n


def step_ideas(store: Store, llm: Callable[[str], str] | None, max_chunks: int = 4) -> int:
    n = 0
    for v in store.by_stage(Stage.TEXT_EXTRACTED):
        ideas = extract_ideas(v.key, v.transcript, llm, max_chunks, title=v.title, description=v.description)
        store.replace_ideas(v.key, ideas)
        v.stage = Stage.IDEA_EXTRACTED if ideas else Stage.REJECTED
        store.save(v)
        n += len(ideas)
    return n


def catalog_sig(rows) -> str:
    """Dấu vân danh mục (băm các URL): đổi khi danh mục được nạp thêm/bớt, để biết lúc nào nên thử lại hàng chờ."""
    return hashlib.sha256("\n".join(sorted(r[2] for r in rows)).encode()).hexdigest()[:12]


def _cand_dict(c) -> dict:
    return {"title_zh": c.row.title_zh, "author": c.row.author, "site": c.row.site, "url": c.row.url,
            "score": c.score, "title_score": c.title_score, "author_hit": c.author_hit, "char_hits": c.char_hits}


def _why_unmatched(idea, hv, llm) -> tuple[str, list[dict]]:
    if not idea.title_vi and not idea.title_zh_guess:
        return "no_title", []
    if not hv or not idea.title_vi:
        return "no_index", []
    cands = hv.candidates(idea.title_vi, idea.author_vi or "", idea.characters_vi)
    if not cands:
        return "not_in_catalog", []       # truyện Hàn/Nhật, chưa nạp, hoặc tên Việt đổi hẳn: người xem quyết
    return ("llm_declined" if llm else "ambiguous"), [_cand_dict(c) for c in cands]


def step_match(store: Store, index: SourceIndex, min_score: float = MIN_ZH_SCORE, hv: HanVietIndex | None = None,
               llm: Callable[[str], str] | None = None, sig: str = "") -> int:
    """Khớp từng ý tưởng. Không khớp thì KHÔNG biến mất: ghi vào hàng chờ duyệt (Unmatched) kèm lý do và ứng viên
    gần nhất. Ý tưởng đang chờ chỉ được thử lại khi dấu vân danh mục (sig) đổi hoặc người xác nhận bằng bí danh;
    ý tưởng đã bị loại (dismissed) thì bỏ qua hẳn. Khớp muộn kéo video về SOURCE_MATCHED để đề xuất lại (idempotent)."""
    n = 0
    seen: dict[str, Video] = {v.key: v for v in store.by_stage(Stage.IDEA_EXTRACTED)}
    for u in store.unmatched("open"):             # ý tưởng chờ duyệt của video đã sang giai đoạn khác
        if u.video_key not in seen and (v := store.get(u.video_key)):
            seen[v.key] = v
    for v in seen.values():
        n += match_video(store, v, index, min_score, hv, llm, sig)
    return n


def match_video(store: Store, v: Video, index: SourceIndex, min_score: float = MIN_ZH_SCORE,
                hv: HanVietIndex | None = None, llm: Callable[[str], str] | None = None, sig: str = "") -> int:
    """Khớp các ý tưởng của MỘT video (step_match gọi cho từng video; `vnradar solve` gọi cho video vừa dán)."""
    n = 0
    hit = False
    for idea in store.ideas_of(v.key):
        prev = store.unmatched_of(idea.key)
        if (prev and prev.status == "dismissed") or store.match_of(idea.key):
            continue
        alias = store.alias_of(title_key(idea.title_vi)) if idea.title_vi and title_key(idea.title_vi) else None
        if prev and prev.status == "open" and sig and prev.catalog_sig == sig and not alias:
            continue                          # danh mục chưa đổi từ lần thử trước: không tốn công lặp lại
        m = None
        if alias:       # người đã xác nhận trước đó: tin tuyệt đối, không tốn LLM
            m = alias.model_copy(update={"idea_key": idea.key, "method": "alias", "score": 1.0})
        # Hán Việt ngược trước (xác định, 0 đồng), tên Trung do LLM đoán chỉ là phương án sau
        m = m or (find_source_hv(idea, hv, llm) if hv else None) or find_source(idea, index, min_score)
        if m:
            store.save_match(m)
            if prev:
                prev.status, prev.note = "resolved", f"tự khớp lại ({m.method})"
                store.save_unmatched(prev)
            hit = True
            n += 1
        else:
            reason, cands = _why_unmatched(idea, hv, llm)
            store.save_unmatched(Unmatched(
                idea_key=idea.key, video_key=v.key, title=idea.title_vi or idea.title_zh_guess or "", reason=reason,
                candidates=cands, catalog_sig=sig, attempts=(prev.attempts + 1) if prev else 1))
    if hit and v.stage in (Stage.IDEA_EXTRACTED, Stage.HANDED_OFF):
        v.stage = Stage.SOURCE_MATCHED
        store.save(v)
    return n


def resolve_manual(store: Store, idea_key: str, title_zh: str, url: str, site: str = "manual") -> SourceMatch:
    """Người nhập tay tên Trung + URL (kể cả truyện chưa có trong danh mục). Ghi khớp, ghi bí danh theo tên Việt để
    các video sau nhắc cùng truyện tự khớp, đóng mục chờ duyệt. Chỉ nhận HTTPS; crawler của truyen-dich-viet vẫn tự
    kiểm allowlist/ranh giới mạng khi nạp, nên không nới lỏng gì ở đây."""
    if not re.search(r"[一-鿿]", title_zh):
        raise ValueError("tên Trung phải có chữ Hán")
    if not url.startswith("https://"):
        raise ValueError("chỉ nhận URL https")
    video_key = idea_key.rsplit("#", 1)[0]
    idea = next((i for i in store.ideas_of(video_key) if i.key == idea_key), None)
    if idea is None:
        raise KeyError(idea_key)
    m = SourceMatch(idea_key=idea_key, title_zh=title_zh, source_site=site, source_url=url, score=1.0, method="manual")
    store.save_match(m)
    if idea.title_vi and title_key(idea.title_vi):
        store.save_alias(title_key(idea.title_vi), m)
    u = store.unmatched_of(idea_key) or Unmatched(idea_key=idea_key, video_key=video_key, reason="manual")
    u.status, u.note = "resolved", "người nhập tay"
    store.save_unmatched(u)
    v = store.get(video_key)
    if v and v.stage in (Stage.IDEA_EXTRACTED, Stage.HANDED_OFF):
        v.stage = Stage.SOURCE_MATCHED
        store.save(v)
    return m


def dismiss(store: Store, idea_key: str, note: str = "") -> None:
    """Loại ý tưởng (truyện Hàn/Nhật, không phải truyện chữ...): không thử lại, không trả lời, không đề xuất."""
    video_key = idea_key.rsplit("#", 1)[0]
    u = store.unmatched_of(idea_key) or Unmatched(idea_key=idea_key, video_key=video_key, reason="manual")
    u.status, u.note = "dismissed", note
    store.save_unmatched(u)
    ideas = store.ideas_of(video_key)
    if ideas and all((x := store.unmatched_of(i.key)) and x.status == "dismissed" for i in ideas):
        v = store.get(video_key)
        if v and v.stage == Stage.IDEA_EXTRACTED:
            v.stage = Stage.REJECTED
            store.save(v)


def unmatched_stats(store: Store) -> dict:
    """Số liệu thật của hệ thống: tỉ lệ ý tưởng không tìm được theo lý do (chia cho tổng ý tưởng đã xử lý)."""
    open_ = store.unmatched("open")
    by_reason: dict[str, int] = {}
    for u in open_:
        by_reason[u.reason] = by_reason.get(u.reason, 0) + 1
    ideas = sum(len(store.ideas_of(r["video_key"])) for r in store.db.execute("SELECT DISTINCT video_key FROM ideas"))
    matched = store.db.execute("SELECT COUNT(*) c FROM matches").fetchone()["c"]
    return {"ideas": ideas, "matched": matched, "open": len(open_), "by_reason": by_reason,
            "dismissed": len(store.unmatched("dismissed")),
            "unmatched_rate": round(len(open_) / ideas, 3) if ideas else None}


def step_handoff(store: Store, outbox: Path) -> int:
    n = 0
    for v in store.by_stage(Stage.SOURCE_MATCHED):
        for idea in store.ideas_of(v.key):
            m = store.match_of(idea.key)
            if m:
                enqueue_proposal(m, outbox, idea, store.translation_of(m.title_zh, idea.title_vi))
                n += 1
        v.stage = Stage.HANDED_OFF
        store.save(v)
    return n


def match_states(store: Store, library) -> list[tuple[str, SourceMatch, object]]:
    """[(idea_key, match, LibraryState)] cho mọi ý tưởng đã khớp truyện gốc."""
    out = []
    for stage in (Stage.SOURCE_MATCHED, Stage.HANDED_OFF):
        for v in store.by_stage(stage):
            for idea in store.ideas_of(v.key):
                m = store.match_of(idea.key)
                if m:
                    out.append((idea.key, m, library.state(m.source_url)))
    return out
