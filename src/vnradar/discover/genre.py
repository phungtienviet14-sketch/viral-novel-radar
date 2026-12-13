"""Phân loại thể loại video: radar chỉ cần video review/đọc TRUYỆN CHỮ để tìm tên truyện và link bản dịch.

Tiêu đề của video truyện chữ, truyện tranh, phim ngắn và hoạt hình AI thường giống hệt nhau, nên chỉ đọc chữ là
không đủ. DeepSeek được xem thêm ảnh đại diện và 3 khung hình YouTube tự cắt (`hq1..hq3.jpg`): truyện chữ là ảnh bìa,
trang chữ, sóng âm hay video nền chẳng liên quan; truyện tranh là khung tranh; phim và hoạt hình có nhân vật diễn.
Ảnh chỉ nằm trong bộ nhớ lúc gọi, không lưu, và không tải video.

Bộ lọc bằng luật (`filter.skip_reason`, không tốn tiền) chỉ dùng khi không có khóa DeepSeek hoặc người chạy chọn
`--no-ai`. Đã bật phân loại mà gọi hỏng thì video được để lại cho lần quét sau, không lọt vào nguồn.
"""
from __future__ import annotations
import base64
import json
import logging
from typing import Callable
import httpx
from ..llm import MODEL, URL
from ..models import Video
from ..quota import QuotaExceeded, QuotaGuard
from .filter import skip_reason

log = logging.getLogger(__name__)

NOVEL = "truyện chữ"
UNKNOWN = "chưa phân loại"
# Mã trong lời nhắc -> nhãn lưu vào Video.genre và hiện cho người dùng.
GENRES = {"chu": NOVEL, "tranh": "truyện tranh", "phim": "phim", "hoathinh": "hoạt hình",
          "viet": "truyện Việt", "khac": "khác"}
THUMBS = ("hqdefault", "hq1", "hq2", "hq3")

PROMPT = """Phân loại một video YouTube tiếng Việt. Ảnh kèm theo là ảnh đại diện rồi 3 khung hình cắt từ video.
Xét HÌNH TRONG 3 KHUNG trước, rồi mới tới tiêu đề: video phim hay truyện tranh vẫn hay đặt tên y như truyện chữ.

- "chu": đọc, kể hoặc review TRUYỆN CHỮ (truyện dịch từ tiếng Trung). Hình thường là một ảnh bìa hay tranh minh họa
  gần như đứng yên, trang đầy chữ, sóng âm, hoặc video nền không liên quan tới cốt truyện (ăn uống, làm đồ thủ công,
  tô màu, chơi game) trong khi giọng đọc kể truyện.
- "tranh": kể lại hoặc review TRUYỆN TRANH (manhwa, manhua, manga): khung tranh vẽ, bong bóng thoại.
- "phim": phim người đóng, phim ngắn, drama, hoặc review phim. Kể cả phim do AI tạo trông như người thật.
- "hoathinh": hoạt hình, donghua, hoạt hình 2D/3D, "phim AI" kiểu hoạt hình; nhân vật đổi cảnh, có thoại phụ đề.
- "viet": truyện đời, tâm sự, truyện ma do người Việt tự viết (không có bản gốc tiếng Trung).
- "khac": không phải truyện (xe cộ, ca nhạc, sách học, đời sống...).

Trả lời đúng một json: {{"genre": "<mã>"}}

Tiêu đề: {title}
Kênh: {channel}
Dài: {minutes}
Thẻ: {tags}
Mô tả: {description}"""


def youtube_thumbnails(v: Video, http: httpx.Client) -> list[bytes]:
    """Ảnh đại diện và 3 khung tự động; khung nào YouTube không có thì bỏ qua."""
    if v.platform != "youtube":
        return []
    out = []
    for name in THUMBS:
        r = http.get(f"https://i.ytimg.com/vi/{v.video_id}/{name}.jpg")
        if r.status_code == 200:
            out.append(r.content)
    return out


class GenreClassifier:
    """Gọi được như hàm: `classify(video) -> nhãn thể loại`. Lỗi mạng, lỗi trả lời, hết hạn mức thì ném ra ngoài."""

    def __init__(self, api_key: str, http: httpx.Client | None = None, guard: QuotaGuard | None = None,
                 thumbnails: Callable[[Video, httpx.Client], list[bytes]] = youtube_thumbnails):
        self.key, self.guard, self.thumbnails = api_key, guard, thumbnails
        # retries: trên PC này kết nối thỉnh thoảng bị ngắt ngay lúc mở (WinError 10054); thử lại là qua.
        self.http = http or httpx.Client(timeout=60, transport=httpx.HTTPTransport(retries=3))
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0}      # cộng dồn để báo chi phí thật

    def __call__(self, v: Video) -> str:
        text = PROMPT.format(title=v.title[:200], channel=v.channel[:80], tags=", ".join(v.tags)[:200],
                             minutes=f"{v.duration / 60:.1f} phút" if v.duration else "không rõ",
                             description=" ".join(v.description.split())[:500])
        content: list[dict] = [{"type": "text", "text": text}]
        for img in self.thumbnails(v, self.http):
            # Gửi kèm dữ liệu: DeepSeek không tự tải được ảnh từ i.ytimg.com.
            url = "data:image/jpeg;base64," + base64.b64encode(img).decode()
            content.append({"type": "image_url", "image_url": {"url": url}})
        if self.guard:
            self.guard.spend(1)
        r = self.http.post(URL, headers={"Authorization": f"Bearer {self.key}"}, json={
            "model": MODEL, "messages": [{"role": "user", "content": content}], "max_tokens": 20,
            "temperature": 0, "thinking": {"type": "disabled"}, "response_format": {"type": "json_object"}})
        r.raise_for_status()
        data = r.json()
        for k in self.usage:
            self.usage[k] += int((data.get("usage") or {}).get(k, 0))
        answer = json.loads(data["choices"][0]["message"]["content"])
        code = answer.get("genre") if isinstance(answer, dict) else None
        if code not in GENRES:
            raise ValueError(f"thể loại lạ: {code!r}")
        return GENRES[code]


def drop_reason(v: Video) -> str | None:
    """Lý do bỏ một video đã lưu: theo nhãn thể loại nếu đã có, chưa có thì theo luật."""
    if v.genre:
        return None if v.genre == NOVEL else v.genre
    return skip_reason(v)


def genre_skip(classify: Callable[[Video], str], known: Callable[[str], str | None] = lambda key: None,
               remember: Callable[[Video], None] = lambda v: None,
               failed: list[str] | None = None) -> Callable[[Video], str | None]:
    """Hàm `skip` cho `step_discover`: None nếu là truyện chữ, còn lại trả nhãn thể loại. Ghi nhãn vào `v.genre`.

    `known`/`remember` nhớ nhãn theo video để lần quét sau khỏi trả tiền lại. Gọi hỏng (mạng, khóa, hết hạn mức, trả
    lời lạ) thì trả "chưa phân loại", khóa video ghi vào `failed`, lần quét sau thử lại."""
    def skip(v: Video) -> str | None:
        genre = known(v.key)
        if genre:
            v.genre = genre
        else:
            try:
                v.genre = classify(v)
            except (httpx.HTTPError, QuotaExceeded, ValueError, KeyError, IndexError, TypeError) as e:
                log.warning("không phân loại được %s (%s)", v.key, type(e).__name__)
                if failed is not None:
                    failed.append(v.key)
                return UNKNOWN
            remember(v)
        return None if v.genre == NOVEL else v.genre

    return skip
