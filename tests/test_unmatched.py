"""Đường xử lý khi KHÔNG tìm được truyện gốc: hàng chờ duyệt, nhập tay, thử lại, loại, trả lời trung thực."""
import json

from vnradar.comment.moderation import DraftQueue
from vnradar.models import NovelIdea, Stage, Unmatched, Video
from vnradar.pipeline import (catalog_sig, dismiss, resolve_manual, step_handoff, step_match, unmatched_stats)
from vnradar.reply.flow import Comment, plan_replies
from vnradar.source.finder import CatalogIndex
from vnradar.source.hanviet import HanVietIndex, Readings, Row
from vnradar.store import Store

R = Readings({"斗": {"dau"}, "破": {"pha"}, "苍": {"thuong"}, "穹": {"khung"}, "凡": {"pham"}, "人": {"nhan"}})
ROWS = [Row("斗破苍穹", "piaotia", "https://p/2", "天蚕土豆")]


def setup(title="Kẻ Săn Hầm Ngục", conf=0.9, guess=None):
    s = Store()
    s.upsert(Video(platform="youtube", video_id="a", url="https://www.youtube.com/watch?v=a"))
    v = s.by_stage(Stage.DISCOVERED)[0]
    v.stage = Stage.IDEA_EXTRACTED
    s.save(v)
    s.replace_ideas(v.key, [NovelIdea(video_key=v.key, title_vi=title, title_zh_guess=guess, genre="huyền huyễn", confidence=conf)])
    return s, v


def run(s, rows=ROWS, **kw):
    cat = CatalogIndex([(r.title_zh, r.site, r.url) for r in rows])
    return step_match(s, cat, hv=HanVietIndex(rows, R), sig=catalog_sig(cat.rows), **kw)


def test_not_found_goes_to_review_queue_with_reason_not_into_the_void():
    s, v = setup()
    assert run(s) == 0
    [u] = s.unmatched("open")
    assert (u.idea_key, u.reason, u.title) == (f"{v.key}#0", "not_in_catalog", "Kẻ Săn Hầm Ngục") and u.candidates == []
    assert s.by_stage(Stage.IDEA_EXTRACTED)[0].key == v.key          # video ở lại, không bị đẩy đi
    assert unmatched_stats(s)["by_reason"] == {"not_in_catalog": 1} and unmatched_stats(s)["unmatched_rate"] == 1.0


def test_close_but_undecided_keeps_candidates_and_reason():
    s, _ = setup(title="Đấu Phá")                                    # 2/4 chữ: gần nhưng chưa đủ chắc
    run(s)
    [u] = s.unmatched("open")
    assert u.reason == "ambiguous" and u.candidates[0]["title_zh"] == "斗破苍穹" and u.candidates[0]["url"] == "https://p/2"


def test_no_title_reason_and_no_index_reason():
    s, _ = setup(title=None)
    run(s)
    assert s.unmatched("open")[0].reason == "no_title"
    s2, _ = setup()
    step_match(s2, CatalogIndex([]), sig="x")
    assert s2.unmatched("open")[0].reason == "no_index"


def test_retry_only_when_catalog_changes_then_auto_matches_and_closes_entry():
    s, v = setup(title="Đấu Phá Thương Khung")
    assert run(s, rows=[Row("凡人", "p", "https://p/9")]) == 0
    assert s.unmatched_of(f"{v.key}#0").attempts == 1
    assert run(s, rows=[Row("凡人", "p", "https://p/9")]) == 0         # danh mục y nguyên: không thử lại
    assert s.unmatched_of(f"{v.key}#0").attempts == 1
    assert run(s, rows=ROWS + [Row("凡人", "p", "https://p/9")]) == 1  # danh mục được nạp thêm: thử lại và khớp
    u = s.unmatched_of(f"{v.key}#0")
    assert u.status == "resolved" and s.match_of(f"{v.key}#0").source_url == "https://p/2"
    assert s.by_stage(Stage.SOURCE_MATCHED)[0].key == v.key


def test_manual_resolve_accepts_zh_title_and_https_url_and_teaches_future_videos(tmp_path):
    s, v = setup(title="Kẻ Săn Hầm Ngục")
    run(s)
    key = f"{v.key}#0"
    for bad in (("nogoodzh", "https://x/1"), ("猎人", "http://x/1"), ("猎人", "javascript:alert(1)")):
        try:
            resolve_manual(s, key, *bad)
            raise AssertionError("phải từ chối")
        except ValueError:
            pass
    m = resolve_manual(s, key, "地下城猎人", "https://www.qidian.com/book/1")
    assert (m.method, m.score) == ("manual", 1.0) and s.unmatched_of(key).status == "resolved"
    assert s.by_stage(Stage.SOURCE_MATCHED)[0].key == v.key and step_handoff(s, tmp_path) == 1
    # video khác nhắc cùng tên Việt: tự khớp qua bí danh, không cần LLM, không cần Hán Việt
    s.upsert(Video(platform="youtube", video_id="b", url="https://www.youtube.com/watch?v=b"))
    w = s.get("youtube:b"); w.stage = Stage.IDEA_EXTRACTED; s.save(w)
    s.replace_ideas(w.key, [NovelIdea(video_key=w.key, title_vi="kẻ săn hầm ngục!")])
    assert run(s) == 1 and s.match_of(f"{w.key}#0").method == "alias"


def test_late_match_after_handoff_requeues_video_and_handoff_is_idempotent(tmp_path):
    s, v = setup(title="Đấu Phá Thương Khung")
    v.stage = Stage.HANDED_OFF; s.save(v)
    s.save_unmatched(Unmatched(
        idea_key=f"{v.key}#0", video_key=v.key, title="x", reason="not_in_catalog", catalog_sig="old"))
    assert run(s) == 1
    assert s.get(v.key).stage == Stage.SOURCE_MATCHED and step_handoff(s, tmp_path) == 1


def test_dismissed_idea_is_never_retried_and_video_is_rejected():
    s, v = setup()
    run(s)
    dismiss(s, f"{v.key}#0", "truyện Hàn")
    assert s.unmatched_of(f"{v.key}#0").status == "dismissed" and s.get(v.key).stage == Stage.REJECTED
    assert run(s, rows=ROWS + [Row("凡人", "p", "https://p/9")]) == 0 and not s.unmatched("open")


def test_reply_without_source_is_skipped_by_default_and_honest_when_enabled():
    s, v = setup(conf=0.9)
    q = DraftQueue(s)
    ideas = s.ideas_of(v.key)
    cs = [Comment("c1", "Cho mình xin tên truyện")]
    assert plan_replies(q, v, ideas, None, cs, 0) == []                              # mặc định: im lặng, không bịa link
    [d] = plan_replies(q, v, ideas, None, cs, 0, honest_no_link=True)
    text = s.get_draft(d).text
    assert "http" not in text and "Kẻ Săn Hầm Ngục" in text and "chưa" in text and "mình dịch" not in text.lower()
    low, vv = setup(conf=0.3)
    assert plan_replies(DraftQueue(low), vv, low.ideas_of(vv.key), None, cs, 0, honest_no_link=True) == []   # tin cậy thấp: bỏ qua
    guess_only, gv = setup(title=None, guess="斗破苍穹", conf=0.9)
    assert plan_replies(DraftQueue(guess_only), gv, guess_only.ideas_of(gv.key), None, cs, 0, honest_no_link=True) == []


def test_stats_json_serialisable():
    s, _ = setup()
    run(s)
    json.dumps(unmatched_stats(s))
