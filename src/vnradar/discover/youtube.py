"""YouTube Data API v3 (chính thức). TikTok: thêm lớp tương tự khi có quyền API."""
import httpx
from ..models import Video


class YouTube:
    platform = "youtube"

    def __init__(self, api_key: str, client: httpx.Client | None = None):
        self.key, self.http = api_key, client or httpx.Client(timeout=20)

    def search(self, query: str, limit: int = 20) -> list[Video]:
        r = self.http.get("https://www.googleapis.com/youtube/v3/search", params={
            "part": "snippet", "q": query, "type": "video", "order": "viewCount",
            "maxResults": min(limit, 50), "key": self.key})
        r.raise_for_status()
        ids = [i["id"]["videoId"] for i in r.json().get("items", [])]
        if not ids:
            return []
        s = self.http.get("https://www.googleapis.com/youtube/v3/videos", params={
            "part": "snippet,statistics", "id": ",".join(ids), "key": self.key})
        s.raise_for_status()
        out = []
        for it in s.json().get("items", []):
            st = it.get("statistics", {})
            out.append(Video(platform=self.platform, video_id=it["id"],
                             url=f"https://www.youtube.com/watch?v={it['id']}",
                             title=it["snippet"]["title"],
                             views=int(st.get("viewCount", 0)), likes=int(st.get("likeCount", 0))))
        return out
