"""Chuyển truyện sang truyen-dich-viet. Chỉ GHI VÀO HÀNG ĐỢI ĐỀ XUẤT; không tự gọi dịch
(ràng buộc của repo đó: dịch tốn tiền thật, người dùng bật tay)."""
import json
from pathlib import Path
from ..models import SourceMatch


def enqueue_proposal(match: SourceMatch, outbox: Path) -> Path:
    outbox.mkdir(parents=True, exist_ok=True)
    p = outbox / f"{abs(hash(match.source_url))}.json"
    p.write_text(json.dumps({**match.model_dump(), "status": "proposed"}, ensure_ascii=False), encoding="utf-8")
    return p
