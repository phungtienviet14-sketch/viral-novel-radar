"""YouTube Data API v3 (chính thức). Theo bảng quota (xem 12/2026) search.list có hạn mức riêng 100 lượt/ngày,
videos.list 1 đơn vị trên 10.000/ngày. QuotaGuard vẫn tính mỗi lượt tìm là 100 đơn vị (mặc định 9000, tức tối đa
~89 lượt) nên không chạm trần nào của Google."""
from datetime import datetime, timedelta, timezone
import re
import httpx
from ..models import Video
from ..quota import QuotaGuard

API = "https://www.googleapis.com/youtube/v3"
_DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def parse_duration(iso: str) -> int | None:
    """"PT1H2M3S" -> giây."""
    m = _DURATION.match(iso or "")
    if not m or not any(m.groups()):
        return None
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


class YouTube:
    platform = "youtube"

    def __init__(self, api_key: str, client: httpx.Client | None = None, quota: QuotaGuard | None = None,
                 max_age_days: int = 30, video_duration: str = ""):
        self.max_age_days = max_age_days
        self.video_duration = video_duration       # "short" (<4 phút), "medium" (4–20), "long" (>20); "": mọi độ dài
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
        if self.video_duration:
            params["videoDuration"] = self.video_duration
        self._spend(100)
        r = self.http.get(f"{API}/search", params=params, headers=self.auth)
        r.raise_for_status()
        return self.videos([i["id"]["videoId"] for i in r.json().get("items", [])])

    def uploads(self, channel_id: str, limit: int = 50) -> list[Video]:
        """Video mới đăng của một kênh, mọi độ dài kể cả Shorts, qua danh sách tải lên (`UU...`). Rẻ hơn tìm kiếm
        rất nhiều: 1 đơn vị cho mỗi 50 video. Kênh không có danh sách tải lên thì trả rỗng."""
        after = datetime.now(timezone.utc) - timedelta(days=self.max_age_days) if self.max_age_days > 0 else None
        ids: list[str] = []
        page = ""
        while len(ids) < limit:
            params = {"part": "contentDetails", "playlistId": "UU" + channel_id[2:], "maxResults": 50}
            if page:
                params["pageToken"] = page
            self._spend(1)
            r = self.http.get(f"{API}/playlistItems", params=params, headers=self.auth)
            if r.status_code == 404:
                break
            r.raise_for_status()
            data = r.json()
            old = 0
            for it in data.get("items", []):
                d = it["contentDetails"]
                at = d.get("videoPublishedAt")
                if after and at and datetime.fromisoformat(at.replace("Z", "+00:00")) < after:
                    old += 1
                    continue
                ids.append(d["videoId"])
            page = data.get("nextPageToken", "")
            if old or not page:              # danh sách xếp mới trước: gặp video quá cũ là đủ
                break
        return self.videos(ids[:limit])

    def videos(self, ids: list[str]) -> list[Video]:
        """Siêu dữ liệu của tối đa 50 video (1 đơn vị quota)."""
        if not ids:
            return []
        self._spend(1)
        s = self.http.get(f"{API}/videos", params={"part": "snippet,statistics,contentDetails", "id": ",".join(ids)},
                          headers=self.auth)
        s.raise_for_status()
        out = []
        for it in s.json().get("items", []):
            st, sn = it.get("statistics", {}), it["snippet"]
            published = sn.get("publishedAt")
            v = Video(platform=self.platform, video_id=it["id"],
                      url=f"https://www.youtube.com/watch?v={it['id']}",
                      title=sn["title"], channel=sn.get("channelTitle", ""), channel_id=sn.get("channelId", ""),
                      description=sn.get("description", ""), tags=sn.get("tags", []),
                      views=int(st.get("viewCount", 0)), likes=int(st.get("likeCount", 0)),
                      duration=parse_duration(it.get("contentDetails", {}).get("duration", "")),
                      published_at=datetime.fromisoformat(published.replace("Z", "+00:00")) if published else None)
            if v.kind == "short":
                v.url = f"https://www.youtube.com/shorts/{v.video_id}"
            out.append(v)
        return out


class ChannelUploads:
    """Cho `step_discover` dùng danh sách tải lên của kênh như một lượt tìm: "từ khóa" là mã kênh."""
    platform = "youtube"

    def __init__(self, yt: YouTube):
        self.yt = yt

    def search(self, channel_id: str, limit: int = 50) -> list[Video]:
        return self.yt.uploads(channel_id, limit)
