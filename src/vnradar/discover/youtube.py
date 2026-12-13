"""YouTube Data API v3 (chính thức). search.list ~100 đơn vị, videos.list ~1 đơn vị trên 10.000/ngày
(con số cần kiểm lại với tài liệu hiện hành); QuotaGuard chặn trước khi vượt."""
from datetime import datetime, timedelta, timezone
import httpx
from ..models import Video
from ..quota import QuotaGuard

API = "https://www.googleapis.com/youtube/v3"


class YouTube:
    platform = "youtube"

    def __init__(self, api_key: str, client: httpx.Client | None = None, quota: QuotaGuard | None = None,
                 max_age_days: int = 30):
        self.max_age_days = max_age_days
        self.key, self.http, self.quota = api_key, client or httpx.Client(timeout=20), quota
        # Khóa đi trong header, không nằm trên URL: thông báo lỗi httpx in nguyên URL.
        self.auth = {"X-Goog-Api-Key": api_key}

    def _spend(self, units: int) -> None:
        if self.quota:
            self.quota.spend(units)

    def search(self, query: str, limit: int = 20, creative_commons_only: bool = False) -> list[Video]:
        params = {"part": "snippet", "q": query, "type": "video", "order": "viewCount",
                  "maxResults": min(limit, 50), "relevanceLanguage": "vi", "regionCode": "VN"}
        # order=viewCount không giới hạn ngày sẽ trả video cũ nhiều view tổng, không phải video đang lên.
        if self.max_age_days > 0:
            after = datetime.now(timezone.utc) - timedelta(days=self.max_age_days)
            params["publishedAfter"] = after.strftime("%Y-%m-%dT%H:%M:%SZ")
        if creative_commons_only:
            params["videoLicense"] = "creativeCommon"
        self._spend(100)
        r = self.http.get(f"{API}/search", params=params, headers=self.auth)
        r.raise_for_status()
        ids = [i["id"]["videoId"] for i in r.json().get("items", [])]
        if not ids:
            return []
        self._spend(1)
        s = self.http.get(f"{API}/videos", params={"part": "snippet,statistics", "id": ",".join(ids)}, headers=self.auth)
        s.raise_for_status()
        out = []
        for it in s.json().get("items", []):
            st, sn = it.get("statistics", {}), it["snippet"]
            published = sn.get("publishedAt")
            out.append(Video(platform=self.platform, video_id=it["id"],
                             url=f"https://www.youtube.com/watch?v={it['id']}",
                             title=sn["title"], channel=sn.get("channelTitle", ""),
                             description=sn.get("description", ""), tags=sn.get("tags", []),
                             views=int(st.get("viewCount", 0)), likes=int(st.get("likeCount", 0)),
                             published_at=datetime.fromisoformat(published.replace("Z", "+00:00")) if published else None))
        return out
