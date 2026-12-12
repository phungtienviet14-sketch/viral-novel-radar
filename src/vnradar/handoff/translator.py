"""Ghi ĐỀ XUẤT truyện cho truyen-dich-viet. Không bao giờ gọi dịch: dịch tốn tiền thật và do người dùng bật tay
ở repo đó. Kênh nối `/v1` (nhận đề xuất qua API) là phần của truyen-dich-viet, không làm ở đây; tới khi có,
radar ghi file JSON vào thư mục outbox để chuyển tay hoặc để API đó đọc."""
from __future__ import annotations
import json
import os
from pathlib import Path
from ..keys import stable_id
from ..models import NovelIdea, SourceMatch


def proposal_path(outbox: Path, match: SourceMatch) -> Path:
    # Tên file suy từ URL nguồn bằng sha256: giống nhau giữa các lần chạy nên không đề xuất trùng.
    return outbox / f"{stable_id(match.source_url)}.json"


def enqueue_proposal(match: SourceMatch, outbox: Path, idea: NovelIdea | None = None) -> Path:
    outbox.mkdir(parents=True, exist_ok=True)
    p = proposal_path(outbox, match)
    payload = {**match.model_dump(), "status": "proposed"}
    if idea is not None:
        payload["idea"] = {"title_vi": idea.title_vi, "genre": idea.genre, "premise": idea.premise}
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)     # ghi nguyên tử: không để lại file dở khi mất điện
    return p


_BLURB = 300     # truyen-dich-viet giới hạn 64 KB mỗi yêu cầu ghi: giữ giới thiệu ngắn để cả lô vừa


def proposal_rows(store, rows, library=None) -> list[dict]:
    """Đề xuất cho truyen-dich-viet, mỗi nguồn một dòng (nhiều video cùng nhắc một truyện thì gộp bằng chứng).
    Bỏ truyện ĐÃ nằm trong thư viện (không cần duyệt lại; xem `vnradar links` để biết bản dịch). Không dịch gì."""
    from ..models import Stage
    by_url = {r.url: r for r in rows}
    out: dict[str, dict] = {}
    for stage in (Stage.SOURCE_MATCHED, Stage.HANDED_OFF):
        for v in store.by_stage(stage):
            for idea in store.ideas_of(v.key):
                m = store.match_of(idea.key)
                if not m or (library is not None and m.source_url in library):
                    continue
                r = by_url.get(m.source_url)
                d = out.setdefault(m.source_url, {
                    "source_url": m.source_url, "source_name": m.source_site, "title_zh": m.title_zh,
                    "title_vi": (r.title_vi if r and r.title_vi else None) or idea.title_vi,
                    "author": r.author if r else "", "blurb": (r.blurb if r else "")[:_BLURB],
                    "evidence": {"videos": [], "score": m.score, "method": m.method, "genre": idea.genre}})
                if v.url not in d["evidence"]["videos"] and len(d["evidence"]["videos"]) < 5:
                    d["evidence"]["videos"].append(v.url)
    return list(out.values())


def write_proposals_jsonl(rows: list[dict], path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    os.replace(tmp, path)
    return len(rows)
