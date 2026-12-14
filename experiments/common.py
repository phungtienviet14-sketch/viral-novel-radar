"""Phần dùng chung cho các phép thử E1..E5. Chỉ ĐỌC: không đăng, không bình luận, không tải chương truyện.

Dữ liệu thô nằm ở $VNR_EXP_OUT (mặc định data/experiments/, đã bị .gitignore). Khoá đọc từ .env, không bao giờ in ra."""
from __future__ import annotations
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from vnradar.config import load_env  # noqa: E402

YT = "https://www.googleapis.com/youtube/v3"
DEEPSEEK = "https://api.deepseek.com/chat/completions"
# USD / 1 triệu token của deepseek-flash, giá giờ cao điểm (api-docs.deepseek.com, xem 2026-12-13); thấp điểm bằng một nửa.
PRICE_IN, PRICE_IN_HIT, PRICE_OUT = 0.30, 0.006, 1.20


def setup(env: str | None = None) -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    path = env or os.environ.get("VNR_ENV_FILE", str(ROOT / ".env"))
    # Hai khoá trong .env được ưu tiên: tiến trình cũ có thể còn biến môi trường đã hỏng (lỗi 401).
    if Path(path).exists():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            k, _, v = line.strip().partition("=")
            if k in ("DEEPSEEK_API_KEY", "YOUTUBE_API_KEY") and v.strip():
                os.environ[k] = v.strip()
    load_env(path)


def out_dir() -> Path:
    p = Path(os.environ.get("VNR_EXP_OUT", ROOT / "data" / "experiments"))
    p.mkdir(parents=True, exist_ok=True)
    return p


def read_json(name: str, default=None):
    p = out_dir() / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def write_json(name: str, data) -> None:
    p = out_dir() / name
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def videos_from_db(db: str) -> list[dict]:
    import sqlite3
    con = sqlite3.connect(f"file:{Path(db).as_posix()}?mode=ro", uri=True)
    try:
        return [json.loads(d) for (d,) in con.execute("select data from videos order by key")]
    finally:
        con.close()


class QuotaStop(RuntimeError):
    pass


class YouTubeReader:
    """Chỉ các lệnh đọc 1 đơn vị. Đếm đơn vị và dừng trước khi vượt trần."""

    def __init__(self, cap: int, client: httpx.Client | None = None, api_key: str | None = None):
        self.cap, self.used = cap, 0
        self.http = client or httpx.Client(timeout=30)
        self.auth = {"X-Goog-Api-Key": api_key or os.environ["YOUTUBE_API_KEY"]}

    def get(self, resource: str, **params) -> tuple[int, dict]:
        if self.used + 1 > self.cap:
            raise QuotaStop(f"chạm trần {self.cap} đơn vị")
        self.used += 1
        r = self.http.get(f"{YT}/{resource}", params=params, headers=self.auth)
        try:
            body = r.json()
        except ValueError:
            body = {}
        return r.status_code, body


class Budget(RuntimeError):
    pass


class DeepSeek:
    """Gọi DeepSeek (không thinking), cộng dồn token thật từ phản hồi và dừng khi chạm trần USD."""

    def __init__(self, cap_usd: float, ledger: str, model: str = "deepseek-flash"):
        self.cap, self.model, self.ledger = cap_usd, model, ledger
        self.usage = read_json(ledger, {"calls": 0, "in": 0, "in_hit": 0, "out": 0, "usd_peak": 0.0, "models": []})
        self.http = httpx.Client(timeout=120)

    @property
    def usd(self) -> float:
        return self.usage["usd_peak"]

    def json(self, prompt: str, max_tokens: int = 1500) -> dict:
        if self.usd >= self.cap:
            raise Budget(f"chạm trần {self.cap} USD")
        body = {"model": self.model, "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_object"}, "max_tokens": max_tokens, "temperature": 0.1,
                "thinking": {"type": "disabled"}}
        for attempt in (1, 2, 3):
            try:
                r = self.http.post(DEEPSEEK, headers={"Authorization": f"Bearer {os.environ['DEEPSEEK_API_KEY']}"}, json=body)
                if r.status_code in (429, 500, 502, 503) and attempt < 3:
                    time.sleep(3 * attempt)
                    continue
                r.raise_for_status()
                break
            except httpx.TransportError:
                if attempt == 3:
                    raise
                time.sleep(3 * attempt)
        data = r.json()
        self.record(data.get("usage") or {}, data.get("model", ""))
        try:
            got = json.loads(data["choices"][0]["message"]["content"])
        except (json.JSONDecodeError, KeyError, IndexError, TypeError):
            return {}
        return got if isinstance(got, dict) else {}

    def record(self, u: dict, model: str) -> None:
        hit = u.get("prompt_cache_hit_tokens", 0)
        miss = u.get("prompt_cache_miss_tokens", u.get("prompt_tokens", 0) - hit)
        out = u.get("completion_tokens", 0)
        self.usage["calls"] += 1
        self.usage["in"] += miss
        self.usage["in_hit"] += hit
        self.usage["out"] += out
        self.usage["usd_peak"] += (miss * PRICE_IN + hit * PRICE_IN_HIT + out * PRICE_OUT) / 1e6
        if model and model not in self.usage["models"]:
            self.usage["models"].append(model)
        write_json(self.ledger, self.usage)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
