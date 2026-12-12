import json
from datetime import datetime, timedelta, timezone

import pytest

from vnradar.comment.moderation import DraftQueue
from vnradar.discover.base import is_viral, views_per_hour
from vnradar.extract.transcript import extract_text
from vnradar.handoff.translator import enqueue_proposal
from vnradar.ideas.extractor import extract_idea, extract_ideas
from vnradar.models import NovelIdea, Stage, Video
from vnradar.pipeline import step_extract, step_handoff, step_ideas, step_match
from vnradar.source.finder import CatalogIndex, find_source
from vnradar.store import Store

NOW = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)


def vid(i="a", **kw):
    return Video(platform="youtube", video_id=i, url=f"https://www.youtube.com/watch?v={i}", **kw)


def test_store_dedup_keeps_progress():
    s = Store(); v = vid()
    assert s.upsert(v) and not s.upsert(v)
    v.stage = Stage.TEXT_EXTRACTED; s.save(v)
    assert not s.upsert(vid())                       # video đã có: không bị ghi đè về DISCOVERED
    assert len(s.by_stage(Stage.TEXT_EXTRACTED)) == 1


def test_viral_is_velocity_not_total():
    old = vid("o", views=100_000, published_at=NOW - timedelta(days=400))
    fresh = vid("f", views=20_000, published_at=NOW - timedelta(hours=10))
    assert not is_viral(old, now=NOW) and is_viral(fresh, now=NOW)
    assert views_per_hour(fresh, NOW) == 2000
    assert is_viral(vid(views=100_000))               # không rõ ngày đăng: dùng tổng view


def test_extractor_fallback():
    assert extract_text("u", [lambda u: None, lambda u: " hi "]) == "hi"


def test_idea_bad_json_is_empty():
    assert extract_ideas("k", "text", lambda p: "not json") == []
    assert extract_idea("k", "text", lambda p: json.dumps(
        {"novels": [{"title_zh_guess": "斗破苍穹", "confidence": 0.8}]})).confidence == 0.8


def test_one_video_many_ideas_and_rules_first():
    llm_calls = []
    def llm(p):
        llm_calls.append(p)
        return json.dumps({"novels": [{"title_vi": "Đấu Phá", "title_zh_guess": "斗破苍穹", "premise": "p", "confidence": 0.9},
                                      {"title_vi": "Hai", "confidence": 2}]})   # confidence sai: bỏ, không sập lô
    ideas = extract_ideas("youtube:a", "Hôm nay mình review 《斗破苍穹》 rất hay", llm)
    assert [i.key for i in ideas] == ["youtube:a#0"]
    assert ideas[0].title_zh_guess == "斗破苍穹" and ideas[0].confidence == 0.9
    only_rules = extract_ideas("k", "đọc 《凡人修仙传》 đi")      # không có llm: 0 đồng
    assert only_rules[0].title_zh_guess == "凡人修仙传" and only_rules[0].confidence == 0.5


def test_long_transcript_is_chunked_not_truncated():
    seen = []
    extract_ideas("k", "x" * 7000, lambda p: seen.append(p) or '{"novels":[]}', max_chunks=4)
    assert len(seen) == 3 and sum(p.count("x") for p in seen) >= 7000


class Idx:
    def lookup(self, q): return [("斗破苍穹", "site", "https://x/1"), ("别的书", "site", "https://x/2")]


def test_source_requires_chinese_guess():
    assert find_source(NovelIdea(video_key="k", title_vi="Đấu Phá"), Idx()) is None
    m = find_source(NovelIdea(video_key="k", title_zh_guess="斗破苍穹"), Idx())
    assert m and m.source_url == "https://x/1" and m.idea_key == "k#0"


def test_handoff_filename_is_stable_and_idempotent(tmp_path):
    m = find_source(NovelIdea(video_key="k", title_zh_guess="斗破苍穹"), Idx())
    p1, p2 = enqueue_proposal(m, tmp_path), enqueue_proposal(m, tmp_path)
    assert p1 == p2 and len(list(tmp_path.glob("*.json"))) == 1
    assert json.loads(p1.read_text(encoding="utf-8"))["status"] == "proposed"
    assert p1.name == "8cfc4bebe4e75b65.json"       # sha256("https://x/1")[:16]: cố định giữa các tiến trình


def test_full_pipeline_with_fakes(tmp_path):
    s = Store(); s.upsert(vid())
    assert step_extract(s, [lambda u: "review 《斗破苍穹》 cực hay"], NOW) == 1
    assert step_ideas(s, lambda p: json.dumps({"novels": [{"title_vi": "斗破苍穹", "title_zh_guess": "斗破苍穹", "confidence": 0.7}]})) == 1
    assert step_match(s, CatalogIndex([("斗破苍穹", "piaotia", "https://piaotia/1")])) == 1
    assert step_handoff(s, tmp_path) == 1
    assert [v.stage for v in s.by_stage(Stage.HANDED_OFF)] == [Stage.HANDED_OFF]


def test_transcript_purged_after_n_days():
    s = Store(); v = vid(); v.transcript, v.transcript_at = "lời của người khác", NOW; s.upsert(v)
    assert s.purge_transcripts(7, NOW + timedelta(days=3)) == 0
    assert s.purge_transcripts(7, NOW + timedelta(days=8)) == 1
    assert s.get(v.key).transcript == ""


def test_comment_requires_approval_and_limit_persists(tmp_path):
    path = str(tmp_path / "v.db"); posted = []
    s = Store(path); q = DraftQueue(s, daily_limit=1, dry_run=False)
    a = q.propose("comment", "yt:a", "https://n/1"); b = q.propose("comment", "yt:b", "https://n/2")
    assert q.post_approved(posted.append) == []          # chưa duyệt thì không đăng
    q.approve(a); q.approve(b)
    assert q.post_approved(lambda d: posted.append(d.video_key), NOW) == [a]
    s2 = Store(path)                                     # "khởi động lại": hạn mức đọc từ bảng, không từ RAM
    assert DraftQueue(s2, 1, False).post_approved(lambda d: posted.append(d.video_key), NOW) == []
    assert posted == ["yt:a"]
    assert DraftQueue(s2, 1, False).post_approved(lambda d: posted.append(d.video_key), NOW + timedelta(days=1)) == [b]


def test_dry_run_posts_nothing_and_costs_no_quota():
    posted = []; s = Store(); q = DraftQueue(s)
    a = q.propose("comment", "yt:a", "u"); q.approve(a)
    assert q.post_approved(posted.append) == [a] and posted == []
    assert s.get_draft(a).status == "dry_run" and s.used_today(("comment",)) == 0


def test_kill_switch_and_failure_stop_posting():
    s = Store(); q = DraftQueue(s, 5, False); a = q.propose("comment", "yt:a", "u"); q.approve(a)
    s.stop("test")
    assert q.post_approved(lambda d: None) == []
    s.resume()
    def boom(d): raise RuntimeError("api")
    assert q.post_approved(boom) == [] and s.get_draft(a).status == "failed"
    q.report_removed(a)
    assert s.stopped


def test_duplicate_draft_rejected():
    q = DraftQueue(Store())
    assert q.propose("reply", "v", "t", "c1") and q.propose("reply", "v", "t", "c1") is None
    with pytest.raises(ValueError):
        q.propose("video", "v", "t")


def test_story_without_a_stated_name_is_kept_once_for_review():
    reply = json.dumps({"novels": [{"title_vi": None, "title_zh_guess": None, "genre": "mạt thế",
                                    "premise": "Cô gái tích trữ vật tư trước tận thế.", "confidence": 0.6}]})
    ideas = extract_ideas("youtube:n", "x" * 7000, lambda p: reply)          # 3 đoạn, mỗi đoạn một mục không tên
    assert [(i.title_vi, i.genre) for i in ideas] == [(None, "mạt thế")]


def test_nameless_item_is_dropped_when_the_video_names_a_story():
    reply = json.dumps({"novels": [{"title_vi": None, "premise": "p"}, {"title_vi": "Tiên Nghịch", "premise": "q"}]})
    assert [i.title_vi for i in extract_ideas("k", "text", lambda p: reply)] == ["Tiên Nghịch"]


def test_very_long_transcript_also_reads_the_ending():
    from vnradar.ideas.extractor import chunk_text
    chunks = chunk_text("a" * 50_000 + "KET THUC TRUYEN", max_chunks=4)
    assert len(chunks) == 4 and chunks[-1].endswith("KET THUC TRUYEN") and len(chunks[-1]) == 3000
