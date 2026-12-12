import json
from datetime import date
from vnradar.models import Video, Stage, NovelIdea
from vnradar.store import Store
from vnradar.discover.base import is_viral
from vnradar.extract.transcript import extract_text
from vnradar.ideas.extractor import extract_idea
from vnradar.source.finder import find_source
from vnradar.handoff.translator import enqueue_proposal
from vnradar.comment.moderation import CommentQueue


def test_store_dedup_and_stage():
    s = Store(); v = Video(platform="youtube", video_id="a", url="u", views=9)
    assert s.upsert(v) and not s.upsert(v)
    v.stage = Stage.TEXT_EXTRACTED; s.save(v)
    assert len(s.by_stage(Stage.TEXT_EXTRACTED)) == 1


def test_viral_and_extractor_fallback():
    assert is_viral(Video(platform="y", video_id="1", url="u", views=100_000))
    assert extract_text("u", [lambda u: None, lambda u: " hi "]) == "hi"


def test_idea_bad_json_is_none():
    assert extract_idea("k", "text", lambda p: "not json") is None
    i = extract_idea("k", "text", lambda p: json.dumps({"title_zh_guess": "斗破苍穹", "confidence": 0.8}))
    assert i and i.confidence == 0.8


class Idx:
    def lookup(self, q): return [("斗破苍穹", "site", "https://x/1"), ("别的书", "site", "https://x/2")]


def test_source_and_handoff(tmp_path):
    m = find_source(NovelIdea(video_key="k", title_zh_guess="斗破苍穹"), Idx())
    assert m and m.source_url == "https://x/1"
    assert json.loads(enqueue_proposal(m, tmp_path).read_text(encoding="utf-8"))["status"] == "proposed"


def test_comment_requires_approval_and_limit():
    posted = []; q = CommentQueue(daily_limit=1, dry_run=False)
    q.propose("a", "https://n/1"); q.propose("b", "https://n/2")
    assert q.post_approved(lambda k, t: posted.append(k)) == []
    q.approve("a"); q.approve("b")
    assert q.post_approved(lambda k, t: posted.append(k), date(2026, 1, 1)) == ["a"]
    assert posted == ["a"]


def test_dry_run_posts_nothing():
    posted = []; q = CommentQueue()
    q.propose("a", "u"); q.approve("a"); q.post_approved(lambda k, t: posted.append(k))
    assert posted == []
