"""Trang quản lý cục bộ: gọi thẳng App.handle (không mở socket; conftest cấm mạng)."""
import json
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from vnradar.config import Settings
from vnradar.history import History
from vnradar.models import NovelIdea, SourceMatch, Stage, TranslationCheck, TranslationLink, Unmatched, Video
from vnradar.store import Store
from vnradar.web import App, esc, is_loopback, make_server, safe_url

HOST = {"Host": "127.0.0.1:8765"}
PKG = "0123456789abcdef"


@pytest.fixture
def env(tmp_path):
    s = Settings(deepseek_key="sk-SECRET", youtube_key="yt-SECRET", db=str(tmp_path / "v.db"), comment_daily_limit=5,
                 comment_dry_run=True, youtube_daily_quota=1000, llm_daily_calls=10, outbox=str(tmp_path / "o"),
                 catalog=str(tmp_path / "c.jsonl"))
    app = App(s, publish_dir=tmp_path / "pub", token="tok", allowed_hosts={"127.0.0.1:8765", "localhost:8765"})
    return app, Store(s.db), tmp_path


def get(app, path):
    return app.handle("GET", path, HOST)


def post(app, path, **f):
    f.setdefault("csrf", "tok")
    return app.handle("POST", path, {**HOST, "Origin": "http://127.0.0.1:8765"}, urlencode(f).encode())


def loc(r):
    u = urlsplit(r.headers["Location"])
    return u.path, {k: v[0] for k, v in parse_qs(u.query).items()}


def seed(st, title="Kẻ Săn Hầm Ngục", vurl="https://www.youtube.com/watch?v=a"):
    st.upsert(Video(platform="youtube", video_id="a", url=vurl, title="Top truyện", views=5000))
    v = st.by_stage(Stage.DISCOVERED)[0]
    v.stage = Stage.IDEA_EXTRACTED
    v.transcript = "một hai ba bốn năm sáu bảy tám chín mười"
    st.save(v)
    st.replace_ideas(v.key, [NovelIdea(video_key=v.key, title_vi=title, genre="huyền huyễn", premise="tóm tắt", confidence=0.9)])
    cands = [{"title_zh": "斗破苍穹", "author": "天蚕土豆", "site": "piaotia", "url": "https://p/2", "score": 0.5,
              "title_score": 0.5, "author_hit": False, "char_hits": []}]
    st.save_unmatched(Unmatched(idea_key=f"{v.key}#0", video_key=v.key, title=title, reason="ambiguous", candidates=cands))
    return v, f"{v.key}#0"


# ---- ranh giới an toàn ----
def test_host_origin_and_csrf_are_enforced(env):
    app, st, _ = env
    assert app.handle("GET", "/", {"Host": "evil.example"}).status == 403            # DNS rebinding
    assert app.handle("POST", "/stop", {**HOST}, b"csrf=sai").status == 403
    assert app.handle("POST", "/stop", {**HOST, "Origin": "http://evil.example"}, b"csrf=tok").status == 403
    assert not st.stopped
    assert post(app, "/stop").status == 303 and Store(app.s.db).stopped
    assert get(app, "/khong-co").status == 404 and app.handle("PUT", "/", HOST).status == 405


def test_only_loopback_can_be_bound(env):
    app, _, _ = env
    assert is_loopback("127.0.0.1") and is_loopback("localhost") and is_loopback("::1") and not is_loopback("0.0.0.0")
    for bad in ("0.0.0.0", "192.168.1.5", "example.com", ""):
        with pytest.raises(ValueError):
            make_server(app, bad, 0)
    srv = make_server(app, "127.0.0.1", 0)
    try:
        assert f"127.0.0.1:{srv.server_address[1]}" in app.allowed_hosts
    finally:
        srv.server_close()


def test_untrusted_data_is_escaped_and_bad_urls_neutralised(env):
    app, st, _ = env
    seed(st, title='<script>alert(1)</script>', vurl="javascript:alert(1)")
    for page in ("/", "/review", "/videos"):
        body = get(app, page).body.decode()
        assert "<script>alert" not in body and "javascript:" not in body
    assert "&lt;script&gt;" in get(app, "/review").body.decode()
    assert safe_url("javascript:x") == "#" and safe_url("https://a.b/c") == "https://a.b/c" and esc('"<') == "&quot;&lt;"
    r = get(app, "/review?msg=<b>x</b>").body.decode()
    assert "<b>x</b>" not in r


def test_pages_never_show_api_keys_and_have_security_headers(env):
    app, _, _ = env
    r = get(app, "/")
    assert b"SECRET" not in r.body and r.headers["X-Frame-Options"] == "DENY" and "default-src 'none'" in r.headers["Content-Security-Policy"]


# ---- hạn mức, chi phí, dừng khẩn cấp ----
def test_quota_page_shows_usage_cost_and_over_limit(env):
    app, st, _ = env
    st.record("youtube_quota", 404)
    st.record("llm_calls", 10)
    st.record("reply", 1)
    b = get(app, "/").body.decode()
    assert "404 / 1000" in b and "10 / 10" in b and "HẾT HẠN MỨC" in b and "1 / 5" in b
    assert "~0.0050 USD" in b and "BẬT" in b                       # dry-run bật mặc định


def test_emergency_stop_and_resume_roundtrip(env):
    app, st, _ = env
    assert "DỪNG KHẨN CẤP" in get(app, "/").body.decode() and "ĐANG DỪNG" not in get(app, "/").body.decode()
    post(app, "/stop", reason="thử")
    b = get(app, "/").body.decode()
    assert "ĐANG DỪNG KHẨN CẤP: thử" in b
    post(app, "/resume")
    assert not Store(app.s.db).stopped


# ---- hàng chờ duyệt ý tưởng ----
def test_review_page_lists_reason_and_candidates(env):
    app, st, _ = env
    seed(st)
    b = get(app, "/review").body.decode()
    assert "Kẻ Săn Hầm Ngục" in b and "斗破苍穹" in b and "chưa đủ chắc" in b and "0.50" in b


def test_pick_candidate_resolves_and_writes_alias(env):
    app, st, _ = env
    _, key = seed(st)
    assert loc(post(app, "/review/pick", idea_key=key, i="0"))[1].get("msg")
    st2 = Store(app.s.db)
    assert st2.match_of(key).source_url == "https://p/2" and st2.unmatched_of(key).status == "resolved"
    assert st2.alias_of("kẻ săn hầm ngục") or st2.db.execute("SELECT COUNT(*) FROM aliases").fetchone()[0] == 1
    assert post(app, "/review/pick", idea_key=key, i="0").headers["Location"].startswith("/review?err=")   # đã xử lý rồi


def test_pick_never_trusts_client_supplied_title_or_url(env):
    app, st, _ = env
    _, key = seed(st)
    post(app, "/review/pick", idea_key=key, i="0", url="https://evil.example/x", title_zh="恶意")
    assert Store(app.s.db).match_of(key).source_url == "https://p/2"
    assert loc(post(app, "/review/pick", idea_key=key, i="9"))[1].get("err")


def test_manual_resolve_validates_input(env):
    app, st, _ = env
    _, key = seed(st)
    assert "err" in loc(post(app, "/review/manual", idea_key=key, title_zh="abc", url="https://x/1"))[1]
    assert "err" in loc(post(app, "/review/manual", idea_key=key, title_zh="凡人修仙传", url="http://x/1"))[1]
    assert "err" in loc(post(app, "/review/manual", idea_key="nope#0", title_zh="凡人", url="https://x/1"))[1]
    assert "msg" in loc(post(app, "/review/manual", idea_key=key, title_zh="凡人修仙传", url="https://x/1"))[1]
    m = Store(app.s.db).match_of(key)
    assert (m.title_zh, m.method) == ("凡人修仙传", "manual")


def test_dismiss_removes_from_queue_and_rejects_the_video(env):
    app, st, _ = env
    v, key = seed(st)
    post(app, "/review/dismiss", idea_key=key, note="truyện Hàn")
    st2 = Store(app.s.db)
    assert st2.unmatched("open") == [] and st2.unmatched_of(key).note == "truyện Hàn" and st2.get(v.key).stage == Stage.REJECTED
    assert "err" in loc(post(app, "/review/dismiss", idea_key="ghost#0"))[1]


# ---- nháp bình luận ----
def test_draft_edit_approve_never_posts(env):
    app, st, _ = env
    v, _ = seed(st)
    did = st.add_draft("reply", v.key, "bản gốc", target_id="c1")
    assert "bản gốc" in get(app, "/drafts").body.decode()
    r = post(app, "/drafts/act", id=str(did), text="bản đã sửa", action="approve")
    assert "msg" in loc(r)[1] and "chạy thử" in loc(r)[1]["msg"]
    d = Store(app.s.db).get_draft(did)
    assert (d.status, d.text) == ("approved", "bản đã sửa")
    assert Store(app.s.db).used_today(("reply", "comment")) == 0       # duyệt không tốn hạn mức, không đăng
    assert "err" in loc(post(app, "/drafts/act", id=str(did), text="sửa muộn", action="save"))[1]   # đã duyệt thì khóa chữ
    assert Store(app.s.db).get_draft(did).text == "bản đã sửa"


def test_draft_save_reject_and_validation(env):
    app, st, _ = env
    v, _ = seed(st)
    a, b = st.add_draft("comment", v.key, "một"), st.add_draft("reply", v.key, "hai", target_id="c")
    post(app, "/drafts/act", id=str(a), text="một (sửa)", action="save")
    assert (Store(app.s.db).get_draft(a).status, Store(app.s.db).get_draft(a).text) == ("pending", "một (sửa)")
    assert "err" in loc(post(app, "/drafts/act", id=str(a), text="  ", action="approve"))[1]
    assert "err" in loc(post(app, "/drafts/act", id=str(a), text="x" * 6000, action="save"))[1]
    post(app, "/drafts/act", id=str(b), text="hai", action="reject")
    assert Store(app.s.db).get_draft(b).status == "rejected"
    assert "err" in loc(post(app, "/drafts/act", id="999", action="approve", text="x"))[1]


# ---- nháp video ----
def make_pkg(root, status="pending_review", overlap=0.02, text="kịch bản gốc", idea_key="youtube:a#0", pid=PKG):
    d = root / "pub" / pid
    d.mkdir(parents=True)
    (d / "script.txt").write_text(text, encoding="utf-8")
    (d / "meta.json").write_text(json.dumps({"idea_key": idea_key, "title": "Truyện A", "description": "d", "pinned_comment": "https://t/1",
                                              "overlap": overlap, "has_video": True, "status": status}), encoding="utf-8")
    return d


def meta(d):
    return json.loads((d / "meta.json").read_text(encoding="utf-8"))


def test_package_approve_and_reject(env):
    app, st, root = env
    d = make_pkg(root)
    assert "kịch bản gốc" in get(app, "/packages").body.decode()
    post(app, "/packages/act", id=PKG, action="approve", text="kịch bản gốc")
    assert meta(d)["status"] == "approved"
    assert "err" in loc(post(app, "/packages/act", id=PKG, action="reject"))[1]       # đã xử lý
    d2 = make_pkg(root, pid="fedcba9876543210")
    post(app, "/packages/act", id="fedcba9876543210", action="reject")
    assert meta(d2)["status"] == "rejected"


def test_needs_review_package_needs_explicit_confirmation(env):
    app, _, root = env
    d = make_pkg(root, status="needs_review", overlap=0.4)
    assert "err" in loc(post(app, "/packages/act", id=PKG, action="approve", text="kịch bản gốc"))[1]
    assert meta(d)["status"] == "needs_review"
    post(app, "/packages/act", id=PKG, action="approve", text="kịch bản gốc", force="1")
    assert meta(d)["status"] == "approved"


def test_editing_script_rechecks_overlap_against_transcript(env):
    app, st, root = env
    seed(st)                                                # transcript: "một hai ba ... mười"
    d = make_pkg(root, idea_key="youtube:a#0")
    post(app, "/packages/act", id=PKG, action="save", text="một hai ba bốn năm sáu bảy tám chín mười")   # chép nguyên transcript
    m = meta(d)
    assert m["overlap"] == 1.0 and m["status"] == "needs_review" and m["video_stale"] is True
    assert (d / "script.txt").read_text(encoding="utf-8").startswith("một hai")
    post(app, "/packages/act", id=PKG, action="save", text="lời hoàn toàn khác biệt so với bản gốc của người khác nhé")
    assert meta(d)["status"] == "pending_review"


def test_edit_without_transcript_forces_manual_review(env):
    app, _, root = env
    d = make_pkg(root, idea_key="youtube:khong-co#0")
    post(app, "/packages/act", id=PKG, action="save", text="đã sửa")
    assert meta(d)["status"] == "needs_review"


def test_package_ids_cannot_escape_directory(env):
    app, _, root = env
    make_pkg(root)
    for bad in ("../x", "..", "0123456789abcde/", "ZZZZZZZZZZZZZZZZ"):
        assert "err" in loc(post(app, "/packages/act", id=bad, action="reject"))[1]
    assert get(app, "/packages").status == 200


# ---- video & ý tưởng ----
def test_videos_page_shows_ideas_and_match_rate(env):
    app, st, _ = env
    v, key = seed(st)
    assert "0%" in get(app, "/videos").body.decode()
    st.save_match(SourceMatch(idea_key=key, title_zh="斗破苍穹", source_site="p", source_url="https://p/2", score=1, method="hanviet"))
    b = get(app, "/videos").body.decode()
    assert "Kẻ Săn Hầm Ngục" in b and "khớp →" in b and "100%" in b and "Top truyện" in b
    assert get(app, "/videos?page=abc").status == 200


def test_empty_database_renders_every_page(env):
    app, _, _ = env
    for p in ("/", "/review", "/drafts", "/packages", "/videos"):
        assert get(app, p).status == 200


# ---- các trang chỉ xem và số liệu đợt cũ ----
PAGES = ("/", "/links", "/videos", "/excluded", "/novels", "/review", "/proposals", "/drafts", "/packages", "/costs", "/experiments")


def old_data(app, title="Truyện cũ"):
    """Một video đợt cũ (khớp truyện gốc), một video bị bộ lọc bỏ và một đề xuất, nằm ở history.db."""
    hist = History(app.history)
    hist.merge_video("youtube:old", {
        "platform": "youtube", "video_id": "old", "url": "https://www.youtube.com/shorts/old", "title": title,
        "views": 12345, "runs": ["v6"], "ideas": [{"idx": 0, "title_vi": "Tiên Nghịch", "genre": "tiên hiệp", "confidence": 0.9}],
        "matches": {"youtube:old#0": {"title_zh": "仙逆", "source_url": "https://p/1", "source_site": "piaotia", "score": 1.0,
                                      "method": "hanviet"}}, "queue": {}})
    hist.merge_video("youtube:film", {"platform": "youtube", "video_id": "film", "url": "https://y/film", "title": "Review phim kinh dị",
                                      "views": 7, "runs": ["v6"]})
    hist.put("proposal", "https://p/1", {"source_url": "https://p/1", "title_zh": "仙逆", "title_vi": "Tiên Nghịch", "author": "耳根",
                                         "evidence": {"videos": ["https://www.youtube.com/shorts/old"], "score": 1.0}, "runs": ["v6"]})
    hist.commit()
    hist.close()


def body(app, path):
    r = get(app, path)
    assert r.status == 200, path
    return r.body.decode()


def test_old_runs_show_up_on_every_read_page(env):
    app, _, _ = env
    old_data(app)
    home = body(app, "/")
    assert "Truyện cũ" in home and "仙逆" in home and "v6" in home
    videos = body(app, "/videos")
    assert "12.345" in videos and "khớp →" in videos and "Shorts (1)" in videos and "bị loại" in videos
    excluded = body(app, "/excluded")
    assert "Review phim kinh dị" in excluded and "phim" in excluded and "Truyện cũ" not in excluded
    novels = body(app, "/novels")
    assert "Tiên Nghịch" in novels and "耳根" in novels and "Review phim" not in novels
    proposals = body(app, "/proposals")
    assert "仙逆" in proposals and "không biết web dịch đã nhận" in proposals
    for p in PAGES:
        body(app, p)


def test_search_and_filters(env):
    app, _, _ = env
    old_data(app)
    assert "Truyện cũ" in body(app, "/videos?q=tien+nghich")                 # gõ không dấu vẫn thấy theo tên ý tưởng
    assert "Truyện cũ" not in body(app, "/videos?q=khong-co-truyen-nay")
    assert "Truyện cũ" not in body(app, "/videos?status=excluded")
    assert "Truyện cũ" in body(app, "/videos?run=v6&sort=views&source=youtube")
    assert "Tiên Nghịch" not in body(app, "/novels?status=unmatched&q=tien")
    assert body(app, "/videos?page=999&sort=la&kind=la&status=la")


def test_read_pages_escape_old_data_and_search_box(env):
    app, _, _ = env
    old_data(app, title='<script>alert(1)</script>')
    for p in PAGES:
        for suffix in ("", '?q=%22%3E%3Cscript%3Ealert(2)%3C/script%3E', "?run=%22%3E%3Cscript%3E", "?reason=%3Cscript%3E"):
            assert "<script>" not in body(app, p + suffix), (p, suffix)


def test_read_pages_never_write_to_the_pipeline_database(env):
    app, st, _ = env
    old_data(app)
    seed(st)
    before = list(st.db.iterdump())
    for p in PAGES:
        body(app, p)
    assert list(Store(app.s.db).db.iterdump()) == before


def test_videos_page_filters_by_kind_and_ranks_each_separately(env):
    app, st, _ = env
    for i, views, dur in (("a", 100, 30), ("b", 900, 900), ("c", 50, 40), ("d", 10, None)):
        st.upsert(Video(platform="youtube", video_id=i, url=f"https://youtu.be/{i}", title=f"video-{i}", views=views,
                        duration=dur))
    b = body(app, "/videos")
    assert "Shorts (2)" in b and "Video dài (1)" in b and "Tất cả (4)" in b
    shorts = body(app, "/videos?kind=short")
    assert "video-a" in shorts and "video-c" in shorts and "video-b" not in shorts and "video-d" not in shorts
    long_ = body(app, "/videos?kind=long")
    assert "video-b" in long_ and "video-a" not in long_ and "#1" in long_
    assert "video-d" in body(app, "/videos?kind=la")          # giá trị lạ: hiện tất cả


# ---- màn hình link bản dịch ----
def check(title_vi, title_zh="", status="found", links=()):
    return TranslationCheck(novel_key=title_zh or f"vi:{title_vi}", title_vi=title_vi, title_zh=title_zh, status=status,
                            links=[TranslationLink(site=s, url=u, title=t, chapters=n, state="full", confidence=c)
                                   for s, u, t, n, c in links])


def test_links_page_ties_translations_to_viral_videos(env):
    app, st, _ = env
    old_data(app)                                             # video đợt cũ đã khớp 仙逆 / Tiên Nghịch
    st.save_translation(check("Tiên Nghịch", "仙逆", links=[("web-a", "https://a/tien-nghich", "Tiên Nghịch", 1976, "high"),
                                                          ("web-b", "https://b/khac", "Tiên Nghịch khác", 10, "low")]))
    st.save_translation(check("Truyện lẻ", status="not_found"))          # tra rồi nhưng chưa thấy, không có video
    b = body(app, "/links")
    assert 'href="https://a/tien-nghich"' in b and "1.976 chương" in b and "Truyện cũ" in b
    assert b.count("trùng tên, khác tác giả</span>") == 1
    assert "Có link bản dịch (1)" in b and "Chưa thấy bản dịch (1)" in b
    assert "Truyện lẻ" not in body(app, "/links?status=found") and "Truyện lẻ" in body(app, "/links?q=truyen+le")
    for page in ("/", "/videos", "/novels"):                  # link đáng tin hiện cạnh video/truyện; link "low" thì không
        p = body(app, page)
        assert 'href="https://a/tien-nghich"' in p and "https://b/khac" not in p, page
    assert "Truyện cũ" in body(app, "/videos?vn=found") and "Truyện cũ" not in body(app, "/videos?vn=none")


def test_owned_novel_shows_no_third_party_links(env):
    app, st, _ = env
    old_data(app)
    hist = History(app.history)                               # đợt cũ từng tra ra link...
    hist.merge_translation("仙逆", check("Tiên Nghịch", "仙逆", links=[("web-a", "https://a/x", "Tiên Nghịch", 5, "high")])
                           .model_dump(mode="json"))
    hist.commit()
    hist.close()
    st.save_translation(check("Tiên Nghịch", "仙逆", status="owned"))    # ...rồi người dùng báo đã có file
    for page in ("/", "/links", "/videos", "/novels"):
        assert "https://a/x" not in body(app, page), page
    assert "bạn đã có file dịch" in body(app, "/links")
    assert "Truyện cũ" in body(app, "/videos?vn=owned")


def test_links_page_matches_by_vietnamese_name_and_escapes_link_data(env):
    app, st, _ = env
    seed(st, title="Kẻ Săn Hầm Ngục")                          # chưa khớp tên Trung
    st.save_translation(check("kẻ săn  hầm ngục", links=[
        ("<script>x</script>", "javascript:alert(1)", "<script>alert(2)</script>", 3, "medium"),
        ("web-a", "https://a/ke-san", "Kẻ Săn Hầm Ngục", 100, "medium")]))
    b = body(app, "/links")
    assert "https://a/ke-san" in b and "Top truyện" in b and "Có link bản dịch (1)" in b
    for page in ("/", "/links", "/videos", "/novels"):
        p = body(app, page)
        assert "<script>" not in p and 'href="javascript:' not in p, page


def test_exact_title_links_come_before_near_titles(env):
    app, st, _ = env
    old_data(app)
    c = check("Tiên Nghịch", "仙逆", links=[("web-a", "https://a/phan-2", "Tiên Nghịch II", 2000, "high"),
                                          ("web-a", "https://a/phan-1", "Tiên Nghịch", 500, "high")])
    c.links[0].score, c.links[1].score = 0.8, 1.0
    st.save_translation(c)
    b = body(app, "/links")
    assert b.index("https://a/phan-1") < b.index("https://a/phan-2") and "tên gần giống, có thể là phần khác" in b
    home = body(app, "/")                                     # bảng ngắn: mỗi trang một link, lấy link trùng tên
    assert "https://a/phan-1" in home and "https://a/phan-2" not in home


def test_tiktok_page_saves_channels_and_resumes(env):
    app, st, _ = env
    st.set_flag("tiktok_paused", "TikTok hiện captcha")
    page = get(app, "/tiktok").body.decode()
    assert "Đang tạm dừng quét" in page and "captcha" in page
    assert post(app, "/tiktok/save", channels="@KenhA\nhttps://www.tiktok.com/@kenhb", terms=" review truyện \n\n").status == 303
    again = Store(app.s.db)
    assert again.get_flag("tiktok_channels") == "kenha\nkenhb" and again.get_flag("tiktok_terms") == "review truyện"
    r = post(app, "/tiktok/save", channels="<script>", terms="")
    assert "err" in loc(r)[1] and Store(app.s.db).get_flag("tiktok_channels") == "kenha\nkenhb"
    assert post(app, "/tiktok/resume").status == 303 and not Store(app.s.db).get_flag("tiktok_paused")
