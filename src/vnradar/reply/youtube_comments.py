"""Đọc bình luận gốc của video YouTube (commentThreads.list, ~1 đơn vị/trang). Đăng trả lời (comments.insert, ~50 đơn vị,
cần OAuth kênh riêng) CHƯA làm: cần khóa và quyết định của chủ kênh; TikTok không có API, chỉ làm tay (manual.py)."""
import httpx
from ..quota import QuotaGuard
from .flow import Comment

API = "https://www.googleapis.com/youtube/v3/commentThreads"


def fetch_comments(video_id: str, api_key: str, client: httpx.Client | None = None,
                   quota: QuotaGuard | None = None, max_results: int = 50) -> list[Comment]:
    if quota:
        quota.spend(1)
    http = client or httpx.Client(timeout=20)
    r = http.get(API, params={"part": "snippet", "videoId": video_id, "order": "time",
                              "maxResults": min(max_results, 100), "textFormat": "plainText"},
                 headers={"X-Goog-Api-Key": api_key})   # không đặt khóa trên URL (lỗi httpx in URL)
    r.raise_for_status()
    out = []
    for it in r.json().get("items", []):
        sn = it["snippet"]
        out.append(Comment(id=it["snippet"]["topLevelComment"]["id"],
                           text=sn["topLevelComment"]["snippet"]["textDisplay"],
                           reply_count=int(sn.get("totalReplyCount", 0))))
    return out
