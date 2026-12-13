from __future__ import annotations
from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field


class Stage(str, Enum):
    DISCOVERED = "discovered"
    TEXT_EXTRACTED = "text_extracted"
    IDEA_EXTRACTED = "idea_extracted"
    SOURCE_MATCHED = "source_matched"
    HANDED_OFF = "handed_off"
    REJECTED = "rejected"


SHORT_MAX_SECONDS = 180                  # YouTube Shorts dài tối đa 3 phút


class Video(BaseModel):
    platform: str
    video_id: str
    url: str
    title: str = ""
    channel: str = ""
    views: int = 0
    likes: int = 0
    published_at: datetime | None = None
    description: str = ""                # mô tả và thẻ của video: dùng để lọc phim/truyện tranh ngay khi quét
    tags: list[str] = Field(default_factory=list)
    channel_id: str = ""
    genre: str = ""                      # thể loại do bộ phân loại gán (discover/genre.py); "": chưa phân loại
    stage: Stage = Stage.DISCOVERED
    # Transcript của người khác chỉ giữ tạm để rút ý tưởng và kiểm độ giống; Store.purge_transcripts xóa sau N ngày.
    transcript: str = ""
    transcript_at: datetime | None = None
    duration: int | None = None          # giây; None: nguồn không cho biết
    skip: str = ""                       # lý do không phải truyện chữ (phim, truyện tranh...) khi `solve` loại video

    @property
    def key(self) -> str:
        return f"{self.platform}:{self.video_id}"

    @property
    def kind(self) -> str:
        """"short", "long" hoặc "" (chưa rõ). API không nói video có phải Shorts không nên xếp theo thời lượng:
        video ngang dưới 3 phút cũng tính là "short". URL có /shorts/ thì chắc chắn là "short"."""
        if "/shorts/" in self.url:
            return "short"
        if not self.duration:
            return ""
        return "short" if self.duration <= SHORT_MAX_SECONDS else "long"


class NovelIdea(BaseModel):
    """Một truyện được nhắc tới trong video. Một video có thể cho nhiều ý tưởng ("top 10 truyện")."""
    video_key: str
    idx: int = 0
    title_vi: str | None = None
    title_zh_guess: str | None = None
    author_vi: str | None = None         # tác giả nếu video nhắc (khóa mạnh: luôn được phiên âm Hán Việt)
    characters_vi: list[str] = Field(default_factory=list)   # tên nhân vật nhắc tới (cũng khóa mạnh)
    genre: str | None = None
    premise: str = ""                    # <= 60 từ, tự viết lại; KHÔNG chép câu chữ của video gốc
    confidence: float = Field(0.0, ge=0, le=1)

    @property
    def key(self) -> str:
        return f"{self.video_key}#{self.idx}"


class SourceMatch(BaseModel):
    idea_key: str
    title_zh: str
    source_site: str
    source_url: str
    score: float = Field(0.0, ge=0, le=1)
    method: str = "name"      # name: khớp tên Trung đoán; hanviet / hanviet+llm: tra Hán Việt ngược trong danh mục
    # Chứng cứ của lần khớp Hán Việt (None: khớp cũ chưa ghi): để quyết "chắc chắn" cần hai loại chứng cứ độc lập.
    title_score: float | None = None
    author_hit: bool | None = None
    char_hits: int | None = None


class TranslationLink(BaseModel):
    """Một bản dịch tiếng Việt công khai trên trang KHÁC. Chỉ link và siêu dữ liệu, không lưu nội dung."""
    site: str
    url: str
    title: str
    author: str = ""
    chapters: int | None = None
    state: str = "unknown"                 # full | ongoing | unknown
    confidence: str = "medium"             # high | medium | low (low: trùng tên nhưng khác tác giả)
    score: float = Field(0.0, ge=0, le=1)  # độ giống tên


class TranslationCheck(BaseModel):
    """Kết quả tra "truyện này đã có bản dịch chưa", một dòng mỗi truyện (bảng `translations`)."""
    novel_key: str                         # tên Trung; chưa biết thì "vi:<tên Việt bỏ dấu>"
    title_vi: str = ""
    title_zh: str = ""
    author_vi: str = ""
    status: str                            # found | not_found | owned (người dùng có file) | unchecked (không trang nào đọc được)
    links: list[TranslationLink] = Field(default_factory=list)   # xếp sẵn: đầy đủ nhất đứng đầu
    sites_checked: list[str] = Field(default_factory=list)
    sites_failed: dict[str, str] = Field(default_factory=dict)   # trang -> lý do
    checked_at: datetime | None = None
    note: str = ""


class Unmatched(BaseModel):
    """Ý tưởng chưa tìm được truyện gốc: nằm trong hàng chờ duyệt thay vì biến mất.
    reason: no_title | no_index | not_in_catalog | ambiguous | llm_declined."""
    idea_key: str
    video_key: str
    title: str = ""
    reason: str
    candidates: list[dict] = Field(default_factory=list)     # tối đa 5: title_zh, author, url, score, bằng chứng
    catalog_sig: str = ""                                    # dấu vân danh mục lúc thử; đổi thì thử lại
    attempts: int = 1
    status: str = "open"                                     # open | resolved | dismissed
    note: str = ""
