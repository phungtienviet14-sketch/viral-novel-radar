"""E2: xếp kênh trong tập đã quét theo số video review truyện; đo số video mới mỗi tuần của 5 kênh đầu.

    python experiments/e2_channels.py          (đọc e1_names.json, ghi e2_channels.json; vài đơn vị quota)"""
from __future__ import annotations
import argparse
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from common import YouTubeReader, now_iso, read_json, setup, write_json

WEEKS = 8


def rank_channels(videos: dict, top: int = 30) -> list[dict]:
    rows: dict[str, dict] = {}
    for v in videos.values():
        c = rows.setdefault(v["channel_id"], {"channel_id": v["channel_id"], "channel": v["channel"],
                                              "kinds": Counter(), "total": 0})
        c["kinds"][v["kind"]] += 1
        c["total"] += 1
    ordered = sorted(rows.values(), key=lambda c: (-c["kinds"]["truyen"], -c["kinds"]["hoathinh"], -c["total"], c["channel"]))
    return [{**c, "kinds": dict(c["kinds"])} for c in ordered[:top]]


def seconds(iso: str) -> int:
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    d, h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 0, 0)
    return d * 86400 + h * 3600 + mi * 60 + s


def uploads_since(yt: YouTubeReader, playlist: str, since: datetime) -> list[dict]:
    """Video mới của kênh, mới nhất trước; dừng khi cả trang đã cũ hơn mốc."""
    out, token = [], ""
    while True:
        params = {"part": "contentDetails", "playlistId": playlist, "maxResults": 50}
        if token:
            params["pageToken"] = token
        status, body = yt.get("playlistItems", **params)
        if status != 200:
            raise RuntimeError(f"playlistItems HTTP {status}")
        page = [{"id": it["contentDetails"]["videoId"], "at": it["contentDetails"].get("videoPublishedAt", "")}
                for it in body.get("items", [])]
        fresh = [p for p in page if p["at"] and datetime.fromisoformat(p["at"].replace("Z", "+00:00")) >= since]
        out += fresh
        token = body.get("nextPageToken", "")
        if not token or not fresh:
            return out


def cadence(yt: YouTubeReader, channel_ids: list[str], now: datetime) -> dict[str, dict]:
    status, body = yt.get("channels", part="contentDetails,statistics", id=",".join(channel_ids), maxResults=50)
    if status != 200:
        raise RuntimeError(f"channels HTTP {status}")
    out = {}
    for it in body.get("items", []):
        vids = uploads_since(yt, it["contentDetails"]["relatedPlaylists"]["uploads"], now - timedelta(weeks=WEEKS))
        long_ids: set[str] = set()
        for i in range(0, len(vids), 50):
            status, got = yt.get("videos", part="contentDetails", id=",".join(v["id"] for v in vids[i:i + 50]), maxResults=50)
            long_ids |= {x["id"] for x in got.get("items", []) if seconds(x["contentDetails"].get("duration", "")) > 180}
        recent = [v for v in vids if datetime.fromisoformat(v["at"].replace("Z", "+00:00")) >= now - timedelta(weeks=4)]
        out[it["id"]] = {
            "subscribers": int(it.get("statistics", {}).get("subscriberCount", 0)),
            "uploads_8w": len(vids), "long_8w": len(long_ids),
            "per_week_8w": round(len(vids) / WEEKS, 1), "long_per_week_8w": round(len(long_ids) / WEEKS, 1),
            "per_week_4w": round(len(recent) / 4, 1),
            "first_in_window": min((v["at"] for v in vids), default=""),
        }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", default=None)
    ap.add_argument("--cap", type=int, default=60)
    args = ap.parse_args()
    setup(args.env)
    videos = read_json("e1_names.json")["videos"]
    top = rank_channels(videos)
    yt = YouTubeReader(cap=args.cap)
    rates = cadence(yt, [c["channel_id"] for c in top[:5]], datetime.now(timezone.utc))
    every = rank_channels(videos, top=10_000)
    summary = {
        "channels": len(every),
        "with_story_video": sum(bool(c["kinds"].get("truyen")) for c in every),
        "with_2plus_story": sum(c["kinds"].get("truyen", 0) >= 2 for c in every),
        "story_videos": sum(c["kinds"].get("truyen", 0) for c in every),
        "story_videos_in_top30": sum(c["kinds"].get("truyen", 0) for c in top),
    }
    write_json("e2_channels.json", {"summary": summary, "top30": top, "cadence": rates, "units": yt.used,
                                    "measured_at": now_iso()})
    print(summary, "| quota:", yt.used)
    for n, c in enumerate(top, 1):
        k = c["kinds"]
        print(f"{n:2} {c['channel']}: truyện {k.get('truyen', 0)}, hoạt hình {k.get('hoathinh', 0)}, "
              f"phim {k.get('phim', 0)}, tổng {c['total']}")
    for c in top[:5]:
        print(c["channel"], rates.get(c["channel_id"]))


if __name__ == "__main__":
    main()
