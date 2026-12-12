from __future__ import annotations
from enum import Enum
from pydantic import BaseModel, Field


class Stage(str, Enum):
    DISCOVERED = "discovered"
    TEXT_EXTRACTED = "text_extracted"
    IDEA_EXTRACTED = "idea_extracted"
    SOURCE_MATCHED = "source_matched"
    HANDED_OFF = "handed_off"
    COMMENT_PENDING = "comment_pending"   # chờ duyệt tay
    COMMENT_APPROVED = "comment_approved"
    COMMENTED = "commented"
    REJECTED = "rejected"


class Video(BaseModel):
    platform: str
    video_id: str
    url: str
    title: str = ""
    views: int = 0
    likes: int = 0
    stage: Stage = Stage.DISCOVERED
    transcript: str = ""


class NovelIdea(BaseModel):
    video_key: str
    title_vi: str | None = None          # tên truyện người review nhắc tới
    title_zh_guess: str | None = None
    genre: str | None = None
    premise: str = ""
    confidence: float = Field(0.0, ge=0, le=1)


class SourceMatch(BaseModel):
    idea_key: str
    title_zh: str
    source_site: str
    source_url: str
    score: float = Field(0.0, ge=0, le=1)
