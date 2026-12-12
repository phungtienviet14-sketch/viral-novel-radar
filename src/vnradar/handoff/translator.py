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
