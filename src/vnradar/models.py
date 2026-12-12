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


class Video(BaseModel):
    platform: str
    video_id: str
    url: str
    title: str = ""
    channel: str = ""
    views: int = 0
    likes: int = 0
    published_at: datetime | None = None
    stage: Stage = Stage.DISCOVERED
    # Transcript của người khác chỉ giữ tạm để rút ý tưởng và kiểm độ giống; Store.purge_transcripts xóa sau N ngày.
    transcript: str = ""
    transcript_at: datetime | None = None

    @property
    def key(self) -> str:
        return f"{self.platform}:{self.video_id}"


class NovelIdea(BaseModel):
    """Một truyện được nhắc tới trong video. Một video có thể cho nhiều ý tưởng ("top 10 truyện")."""
    video_key: str
    idx: int = 0
    title_vi: str | None = None
    title_zh_guess: str | None = None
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
