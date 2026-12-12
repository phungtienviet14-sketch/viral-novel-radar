"""Trang quản lý cục bộ: gọi thẳng App.handle (không mở socket; conftest cấm mạng)."""
import json
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from vnradar.config import Settings
from vnradar.models import NovelIdea, SourceMatch, Stage, Unmatched, Video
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
