from __future__ import annotations
import logging
import os
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)


def load_env(path: str = ".env") -> None:
    """Đọc .env đơn giản (KEY=VALUE); biến môi trường có sẵn được ưu tiên."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if k.endswith("_API_KEY") and v and os.environ.get(k) not in (None, v):
                # không in giá trị: chỉ nhắc rằng key trong .env đang bị biến môi trường che (dễ gây lỗi 401 khó hiểu)
                log.warning("biến môi trường %s khác với %s: đang dùng biến môi trường", k, path)
            os.environ.setdefault(k, v)


@dataclass
class Settings:
    deepseek_key: str
    youtube_key: str
    db: str
    comment_daily_limit: int
    comment_dry_run: bool
    youtube_daily_quota: int
    llm_daily_calls: int
    outbox: str
    catalog: str
    unihan: str = "data/Unihan_Readings.txt"
    index: str = "data/index.piaotia.jsonl"      # chỉ mục nguồn rộng hơn kho web dịch (`vnradar index-source`)
    characters: str = "data/characters.jsonl"   # kho tên nhân vật (`vnradar characters`)
    genre_daily_calls: int = 1000               # ~0,35 USD/ngày khi chạm trần (giá ngoài giờ cao điểm)

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ.get
        return cls(deepseek_key=e("DEEPSEEK_API_KEY", ""), youtube_key=e("YOUTUBE_API_KEY", ""),
                   db=e("VNR_DB", "data/vnr.db"), comment_daily_limit=int(e("VNR_COMMENT_DAILY_LIMIT", "5")),
                   comment_dry_run=e("VNR_COMMENT_DRY_RUN", "1") != "0",
                   youtube_daily_quota=int(e("VNR_YOUTUBE_DAILY_QUOTA", "9000")),
                   # ~4 lượt mỗi video: 400 lượt là ~100 video, tối đa khoảng 0,4 USD/ngày ở giá cao điểm
                   llm_daily_calls=int(e("VNR_LLM_DAILY_CALLS", "400")),
                   outbox=e("VNR_OUTBOX", "data/outbox"), catalog=e("VNR_CATALOG", "data/catalog.jsonl"),
                   unihan=e("VNR_UNIHAN", "data/Unihan_Readings.txt"),
                   index=e("VNR_INDEX", "data/index.piaotia.jsonl"),
                   characters=e("VNR_CHARACTERS", "data/characters.jsonl"),
                   genre_daily_calls=int(e("VNR_GENRE_DAILY_CALLS", "1000")))
