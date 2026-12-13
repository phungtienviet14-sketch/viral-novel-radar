"""Kho số liệu cũ (`vnradar import`): gộp nhiều đợt, không giữ transcript, không đụng hàng xử lý."""
import json
import os
from datetime import datetime, timezone

from vnradar import dashboard
from vnradar.history import History, history_path, import_paths
from vnradar.models import NovelIdea, SourceMatch, Stage, TranslationCheck, Unmatched, Video
from vnradar.store import Store

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)
SECRET_LINE = "lời đọc của người khác không được giữ lại"


def make_run(path, *, match: str | None, views=1000, scanned="2026-12-11T00:00:00+00:00", mtime=1_000_000):
    """Một vnr.db của một lần chạy: một video, một ý tưởng, khớp hoặc không."""
    st = Store(str(path))
    v = Video(platform="youtube", video_id="a", url="https://www.youtube.com/watch?v=a", title="Review truyện hay",
              channel="Kênh A", views=views, published_at=datetime(2026, 12, 10, tzinfo=timezone.utc))
    st.upsert(v)
    v.stage, v.transcript = Stage.IDEA_EXTRACTED, SECRET_LINE
    st.save(v)
    st.replace_ideas(v.key, [NovelIdea(video_key=v.key, title_vi="Tiên Nghịch", genre="tiên hiệp", confidence=0.9)])
    if match:
        st.save_match(SourceMatch(idea_key=f"{v.key}#0", title_zh=match, source_site="piaotia",
                                  source_url="https://p/1", score=1.0, method="hanviet"))
    else:
        st.save_unmatched(Unmatched(idea_key=f"{v.key}#0", video_key=v.key, title="Tiên Nghịch", reason="ambiguous",
                                    candidates=[{"title_zh": "仙逆", "url": "https://p/1", "score": 0.6}]))
    st.record("youtube_quota", 101, now=datetime.fromisoformat(scanned))
    st.db.close()
    os.utime(path, (mtime, mtime))


def rows_of(hist, tmp_path):
    return dashboard.videos(Store(str(tmp_path / "live.db")), hist, NOW)


def test_import_keeps_figures_but_never_the_transcript(tmp_path):
    make_run(tmp_path / "v1.db", match=None)
    hist = History(tmp_path / "history.db")
    assert import_paths(hist, [tmp_path]) == [("v1", 1)]
    hist.close()
    assert SECRET_LINE.encode() not in (tmp_path / "history.db").read_bytes()
    r = rows_of(History(tmp_path / "history.db"), tmp_path)[0]
    assert (r.title, r.views, r.status, r.live) == ("Review truyện hay", 1000, "waiting", False)
    assert round(r.vph) == 42                       # 1000 view trong 24 giờ tính tới LÚC QUÉT, không phải tới bây giờ
    assert r.ideas[0].queue["reason"] == "ambiguous"


def test_newer_run_wins_and_reimport_does_not_double_count(tmp_path):
    make_run(tmp_path / "old.db", match="九天剑魔", mtime=1_000_000)
    make_run(tmp_path / "new.db", match="仙逆", mtime=2_000_000)        # cùng quota: DB chép, chỉ đếm một lần
    hist = History(tmp_path / "history.db")
    import_paths(hist, [tmp_path], skip=[tmp_path / "history.db"])
    import_paths(hist, [tmp_path], skip=[tmp_path / "history.db"])
    st = Store(str(tmp_path / "live.db"))
    rows = dashboard.videos(st, hist, NOW)
    assert len(rows) == 1 and rows[0].runs == ["new", "old"]
    assert rows[0].ideas[0].match["title_zh"] == "仙逆"
    assert dashboard.usage(st, hist)["2026-12-11"]["youtube_quota"] == 101


def test_imported_runs_never_enter_the_pipeline(tmp_path):
    make_run(tmp_path / "v1.db", match="仙逆")
    live = Store(str(tmp_path / "live.db"))
    hist = History(history_path(str(tmp_path / "live.db")))
    import_paths(hist, [tmp_path / "v1.db"])
    assert all(live.by_stage(s) == [] for s in Stage)
    assert live.db.execute("SELECT COUNT(*) FROM ideas").fetchone()[0] == 0
    assert len(dashboard.videos(live, hist, NOW)) == 1


def test_experiment_files_proposals_and_broken_files(tmp_path):
    exp = tmp_path / "exp"
    exp.mkdir()
    (exp / "e1_names.json").write_text(json.dumps({"videos": {
        "a": {"title": "Phim hay", "channel": "K", "kind": "phim", "desc": [{"name": "Đấu La"}], "comment": [], "answers": []}}}),
        encoding="utf-8")
    (exp / "e5_compare.json").write_text(json.dumps({"rows": [{"video_id": "b", "gold": "仙逆", "sure": "chắc"}]}), encoding="utf-8")
    (exp / "e5_llm_a.json").write_text(json.dumps({"calls": 49, "in": 10, "out": 2, "usd_peak": 0.02}), encoding="utf-8")
    (exp / "e5_transcripts.json").write_text(json.dumps({"a": SECRET_LINE}), encoding="utf-8")
    (exp / "hong.db").write_text("không phải sqlite", encoding="utf-8")
    (exp / "e3_sites.json").write_text("{hỏng", encoding="utf-8")
    (exp / "proposals-v1.jsonl").write_text(json.dumps({"source_url": "https://p/1", "title_zh": "仙逆", "title_vi": "Tiên Nghịch",
                                                        "evidence": {"videos": ["https://www.youtube.com/watch?v=b"], "score": 1.0}}),
                                            encoding="utf-8")
    hist = History(tmp_path / "history.db")
    done = {run for run, _ in import_paths(hist, [exp])}
    assert done == {"e1_names", "e5_compare", "e5_llm_a", "proposals-v1"}
    data = dashboard.load(Store(str(tmp_path / "live.db")), hist, tmp_path / "outbox", NOW, {"https://p/1": "耳根"})
    by_key = {r.key: r for r in data.videos}
    assert by_key["youtube:a"].excluded == "phim" and by_key["youtube:a"].names == [{"name": "Đấu La", "where": "mô tả"}]
    assert data.proposals[0]["verdict"] == "đúng"
    assert data.costs[0]["calls"] == 49
    assert SECRET_LINE not in json.dumps([hist.section("video"), hist.section("experiment")], ensure_ascii=False)


def test_skipped_videos_are_remembered(tmp_path):
    hist = History(tmp_path / "history.db")
    v = Video(platform="youtube", video_id="z", url="https://www.youtube.com/shorts/z", title="Manhwa hay", views=5)
    assert hist.add_skipped([("truyện tranh", v)], now=NOW) == 1
    r = rows_of(hist, tmp_path)[0]
    assert (r.excluded, r.excluded_by, r.kind) == ("truyện tranh", "bộ lọc lúc quét", "short")


def test_novels_merge_the_same_story_across_videos(tmp_path):
    st = Store(str(tmp_path / "live.db"))
    for vid, title_vi, matched in (("a", "Tiên Nghịch", True), ("b", "tiên nghịch", False), ("c", "Đế Bá", False)):
        v = Video(platform="youtube", video_id=vid, url=f"https://y/{vid}", title=f"truyện {vid}", views=100,
                  stage=Stage.IDEA_EXTRACTED)
        st.upsert(v)
        st.replace_ideas(v.key, [NovelIdea(video_key=v.key, title_vi=title_vi, confidence=0.9)])
        if matched:
            st.save_match(SourceMatch(idea_key=f"{v.key}#0", title_zh="仙逆", source_site="p", source_url="https://p/1", score=1))
    data = dashboard.load(st, History(tmp_path / "history.db"), tmp_path / "outbox", NOW, {"https://p/1": "耳根"})
    assert [(n.title_zh, n.status, len(n.videos)) for n in data.novels] == [("仙逆", "matched", 2), ("", "unmatched", 1)]
    assert data.novels[0].author == "耳根"


def test_translation_checks_are_imported_and_never_lose_owned(tmp_path):
    for name, status, checked, mtime in (("old", "owned", "2026-12-01T00:00:00+00:00", 1_000_000),
                                         ("new", "found", "2026-12-12T00:00:00+00:00", 2_000_000)):
        path = tmp_path / f"{name}.db"
        make_run(path, match="仙逆", mtime=mtime)
        st = Store(str(path))
        st.save_translation(TranslationCheck(novel_key="仙逆", title_vi="Tiên Nghịch", title_zh="仙逆", status=status,
                                             checked_at=datetime.fromisoformat(checked)))
        st.save_translation(TranslationCheck(novel_key="我欲封天", title_vi="Ngã Dục Phong Thiên", title_zh="我欲封天",
                                             status=status, checked_at=datetime.fromisoformat(checked)))
        st.db.close()
        os.utime(path, (mtime, mtime))
    hist = History(tmp_path / "history.db")
    import_paths(hist, [tmp_path], skip=[tmp_path / "history.db"])
    assert {k: v["status"] for k, v in hist.section("translation").items()} == {"仙逆": "owned", "我欲封天": "owned"}
