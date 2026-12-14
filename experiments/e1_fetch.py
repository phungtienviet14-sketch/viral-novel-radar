"""E1 bước 1: lấy mô tả + tối đa 100 commentThreads (kèm replies) của mỗi video đã quét. Trần 300 đơn vị quota.

    python experiments/e1_fetch.py --db data/vnr.db

Không lưu tên người bình luận: chỉ giữ cờ "người trả lời là chủ kênh". Chạy lại thì bỏ qua video đã có."""
from __future__ import annotations
import argparse
import html
from collections import Counter

from common import QuotaStop, YouTubeReader, now_iso, read_json, setup, videos_from_db, write_json
from names import is_name_question

RAW = "e1_raw.json"


def _reply(sn: dict, channel_id: str) -> dict:
    author = (sn.get("authorChannelId") or {}).get("value", "")
    return {"text": html.unescape(sn.get("textDisplay", "")), "likes": sn.get("likeCount", 0),
            "owner": bool(channel_id) and author == channel_id}


def _thread(item: dict, channel_id: str) -> dict:
    sn = item["snippet"]
    top = sn["topLevelComment"]
    return {**_reply(top["snippet"], channel_id), "id": top["id"], "total_replies": sn.get("totalReplyCount", 0),
            "replies": [_reply(c["snippet"], channel_id) for c in (item.get("replies") or {}).get("comments", [])]}


def fetch(videos: list[dict], yt: YouTubeReader, data: dict) -> dict:
    missing = [v["video_id"] for v in videos if v["video_id"] not in data]
    for i in range(0, len(missing), 50):
        status, body = yt.get("videos", part="snippet,statistics", id=",".join(missing[i:i + 50]), maxResults=50)
        if status != 200:
            raise RuntimeError(f"videos.list HTTP {status}")
        for it in body.get("items", []):
            sn = it["snippet"]
            data[it["id"]] = {"title": sn.get("title", ""), "description": sn.get("description", ""),
                              "channel_id": sn.get("channelId", ""), "channel": sn.get("channelTitle", ""),
                              "published_at": sn.get("publishedAt", ""),
                              "comment_count": int(it.get("statistics", {}).get("commentCount", 0)),
                              "threads": None, "comments_status": ""}
    for v in videos:
        d = data.get(v["video_id"])
        if d is None or d["threads"] is not None:
            continue
        status, body = yt.get("commentThreads", part="snippet,replies", videoId=v["video_id"], maxResults=100,
                              order="relevance", textFormat="plainText")
        if status == 200:
            d["threads"] = [_thread(it, d["channel_id"]) for it in body.get("items", [])]
            d["comments_status"] = "ok"
            d["more_pages"] = bool(body.get("nextPageToken"))
        else:
            reason = ((body.get("error") or {}).get("errors") or [{}])[0].get("reason", str(status))
            if reason == "quotaExceeded":
                raise QuotaStop("YouTube báo quotaExceeded")
            d["threads"], d["comments_status"] = [], reason
    return data


def expand_questions(data: dict, yt: YouTubeReader) -> int:
    """commentThreads chỉ kèm vài reply đầu: với câu hỏi tên truyện còn reply ẩn, gọi comments.list (1 đơn vị)."""
    pending = [(t["total_replies"], vid, t) for vid, d in data.items() for t in (d["threads"] or [])
               if t["total_replies"] > len(t["replies"]) and is_name_question(t["text"]) and not t.get("expanded")]
    done = 0
    for _, vid, t in sorted(pending, key=lambda x: -x[0]):
        status, body = yt.get("comments", part="snippet", parentId=t["id"], maxResults=100, textFormat="plainText")
        if status == 200:
            t["replies"] = [_reply(c["snippet"], data[vid]["channel_id"]) for c in body.get("items", [])]
            t["expanded"] = True
            done += 1
    return done


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/vnr.db")
    ap.add_argument("--env", default=None)
    ap.add_argument("--cap", type=int, default=300)
    args = ap.parse_args()
    setup(args.env)
    videos = videos_from_db(args.db)
    saved = read_json(RAW, {"videos": {}, "units": 0})
    yt = YouTubeReader(cap=max(args.cap - saved["units"], 0))
    data = saved["videos"]
    stopped = ""
    try:
        fetch(videos, yt, data)
        expand_questions(data, yt)
    except QuotaStop as e:
        stopped = str(e)
    finally:
        write_json(RAW, {"videos": data, "units": saved["units"] + yt.used, "fetched_at": now_iso()})
    got = [d for d in data.values() if d["threads"] is not None]
    print(f"video: {len(videos)}, có mô tả: {len(data)}, đã lấy bình luận: {len(got)}, "
          f"tổng đơn vị quota: {saved['units'] + yt.used} {stopped}")
    print("trạng thái bình luận:", dict(Counter(d["comments_status"] for d in got)))
    print("số luồng bình luận:", sum(len(d["threads"]) for d in got),
          "| video còn trang sau (chỉ đọc 100 luồng đầu):", sum(1 for d in got if d.get("more_pages")))


if __name__ == "__main__":
    main()
