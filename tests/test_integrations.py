"""Các bước nối ra ngoài, dùng giả lập (không khóa API, không mạng)."""
import json
import subprocess
from pathlib import Path

from datetime import datetime, timezone
import httpx
import pytest

from vnradar.comment.moderation import DraftQueue
from vnradar.ideas.extractor import description_hints
from vnradar.models import Video
from vnradar.pipeline import step_extract, step_ideas
from vnradar.discover.manual import from_urls
from vnradar.discover.youtube import YouTube, parse_duration
from vnradar.extract.transcript import captions_extractor, vtt_to_text
from vnradar.llm import deepseek_llm
from vnradar.models import NovelIdea, Video
from vnradar.pipeline import step_discover
from vnradar.publish.package import write_package
from vnradar.publish.script import write_script
from vnradar.publish.similarity import ngram_overlap
from vnradar.quota import QuotaExceeded, QuotaGuard
from vnradar.reply.compose import compose_reply
from vnradar.reply.flow import Comment, plan_replies
from vnradar.reply.intent import asks_novel_name
from vnradar.reply.youtube_comments import fetch_comments
from vnradar.store import Store


def yt_transport(calls):
    def handler(req: httpx.Request):
        calls.append(req.url.path)
        if req.url.path.endswith("/search"):
            return httpx.Response(200, json={"items": [{"id": {"videoId": "v1"}}]})
        return httpx.Response(200, json={"items": [{"id": "v1", "snippet": {
            "title": "Top truyện", "channelTitle": "C", "publishedAt": "2026-12-01T00:00:00Z"},
            "statistics": {"viewCount": "90000", "likeCount": "5"}}]})
    return httpx.MockTransport(handler)


def test_youtube_search_parses_and_spends_quota():
    calls, s = [], Store()
    guard = QuotaGuard(s, "youtube_quota", 150)
    yt = YouTube("k", httpx.Client(transport=yt_transport(calls)), guard)
    [v] = yt.search("q")
    assert v.video_id == "v1" and v.views == 90000 and v.published_at.year == 2026
    assert s.used_today(("youtube_quota",)) == 101
    with pytest.raises(QuotaExceeded):        # 101 + 100 > 150: chặn TRƯỚC khi gọi
        yt.search("q")
    assert len(calls) == 2


def test_deepseek_client_shape_and_budget():
    seen = {}
    def handler(req):
        seen["auth"], seen["body"] = req.headers["authorization"], json.loads(req.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"novels": []}'}}]})
    s = Store(); llm = deepseek_llm("sk-x", httpx.Client(transport=httpx.MockTransport(handler)), guard=QuotaGuard(s, "llm_calls", 1))
    assert llm("hi") == '{"novels": []}' and seen["auth"] == "Bearer sk-x"
    assert seen["body"]["response_format"] == {"type": "json_object"} and seen["body"]["max_tokens"] == 700
    with pytest.raises(QuotaExceeded):
        llm("again")


VTT = """WEBVTT
Kind: captions
Language: vi

00:00:00.000 --> 00:00:02.000
Hôm nay review <c>truyện</c>

00:00:02.000 --> 00:00:04.000
Hôm nay review truyện
bộ này rất hay
"""


def test_vtt_to_text_dedupes_auto_caption_repeats():
    assert vtt_to_text(VTT) == "Hôm nay review truyện bộ này rất hay"


def test_captions_extractor_uses_ytdlp_and_rejects_foreign_urls():
    ran = []
    def runner(cmd, **kw):
        ran.append(cmd)
        out = Path(cmd[cmd.index("-o") + 1]).parent / "abc.vi.vtt"
        out.write_text(VTT, encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0)
    assert captions_extractor("https://www.youtube.com/watch?v=abc", runner).startswith("Hôm nay")
    assert "--skip-download" in ran[0] and ran[0][-2:] == ["--", "https://www.youtube.com/watch?v=abc"]
    assert captions_extractor("https://evil.example/x", runner) is None
    assert captions_extractor("http://www.youtube.com/watch?v=abc", runner) is None
    assert len(ran) == 1
    assert captions_extractor("https://youtu.be/x", lambda *a, **k: subprocess.CompletedProcess(a, 1)) is None


def test_tiktok_manual_urls():
    [v] = from_urls(["https://www.tiktok.com/@user/video/7300000000000000000", "https://evil.com/video/1", ""])
    assert v.platform == "tiktok" and v.video_id == "7300000000000000000"


def test_tiktok_share_links():
    """Nút "Chia sẻ" trên điện thoại cho link rút gọn vt./vm.tiktok.com."""
    videos = from_urls(["https://vt.tiktok.com/ZSabc123/", "https://vm.tiktok.com/ZSdef456/",
                        "https://m.tiktok.com/@user/video/7300000000000000001", "https://vt.tiktok.com.evil.com/x/"])
    assert [v.video_id for v in videos] == ["ZSabc123", "ZSdef456", "7300000000000000001"]


def test_intent_rules_accept_unaccented_and_reject_noise():
    assert asks_novel_name("Truyện này tên gì vậy ad?") and asks_novel_name("cho xin link doc o dau")
    assert not asks_novel_name("Hay quá, cảm ơn bạn")


def idea(n=0):
    return NovelIdea(video_key="youtube:v", idx=n, title_vi="Đấu Phá", genre="huyền huyễn", premise="Một thiếu niên lấy lại sức mạnh.")


def test_reply_flow_guards():
    s = Store(); q = DraftQueue(s); v = Video(platform="youtube", video_id="v", url="u")
    cs = [Comment("c0", "Hay quá"), Comment("c1", "Cho mình xin tên truyện", reply_count=2), Comment("c2", "truyện này tên gì ad")]
    assert plan_replies(q, v, [idea(), idea(1)], "https://n/1", cs, 50) == []      # video nhiều truyện: mơ hồ
    assert plan_replies(q, v, [idea()], "https://n/1", cs, 5) == []                # chưa đủ chương dịch
    [d] = plan_replies(q, v, [idea()], "https://n/1", cs, 50)
    assert s.get_draft(d).target_id == "c2" and "https://n/1" in s.get_draft(d).text   # bỏ c1 vì đã có người trả lời
    assert plan_replies(q, v, [idea()], "https://n/1", cs, 50) == []               # 1 trả lời mỗi video
    s.stop("x")
    assert plan_replies(q, Video(platform="youtube", video_id="w", url="u"), [idea()], "https://n/1", cs, 50) == []


def test_reply_variants_are_stable():
    assert compose_reply(idea(), "https://n/1", "c1") == compose_reply(idea(), "https://n/1", "c1")
    assert len({compose_reply(idea(), "u", f"c{i}") for i in range(20)}) == 3


def test_only_one_reply_posted_per_video():
    s = Store(); q = DraftQueue(s, 5, False)
    a = q.propose("reply", "yt:v", "t1", "c1"); b = q.propose("reply", "yt:v", "t2", "c2")
    q.approve(a); q.approve(b)
    assert q.post_approved(lambda d: None) == [a] and s.get_draft(b).status == "rejected"


def test_fetch_comments_parses():
    def handler(req):
        return httpx.Response(200, json={"items": [{"snippet": {"totalReplyCount": 1, "topLevelComment": {
            "id": "c1", "snippet": {"textDisplay": "tên gì"}}}}]})
    [c] = fetch_comments("v", "k", httpx.Client(transport=httpx.MockTransport(handler)))
    assert (c.id, c.text, c.reply_count) == ("c1", "tên gì", 1)


def test_overlap_gate_and_script_retry(tmp_path):
    ref = "hôm nay mình review bộ truyện này rất hay các bạn nhớ theo dõi kênh nhé"
    assert ngram_overlap(ref, ref) == 1.0 and ngram_overlap("hoàn toàn khác biệt nội dung viết riêng", ref) == 0.0
    outputs = iter([ref, "Một thiếu niên mất sức mạnh, bị coi thường, rồi trở lại đỉnh cao. Đọc tại web."])
    r = write_script(idea(), lambda p: next(outputs), reference=ref)
    assert not r.needs_review and r.overlap == 0.0
    r = write_script(idea(), lambda p: ref, reference=ref)
    assert r.needs_review
    assert write_package(tmp_path, idea(), r, "https://n/1", translated_chapters=3) is None   # chưa đủ chương
    d = write_package(tmp_path, idea(), r, "https://n/1", translated_chapters=30)
    assert json.loads((d / "meta.json").read_text(encoding="utf-8"))["status"] == "needs_review"


def test_script_prompt_never_contains_transcript():
    prompts = []
    write_script(idea(), lambda p: prompts.append(p) or "kịch bản riêng", reference="LỜI-CỦA-NGƯỜI-KHÁC " * 10)
    assert all("LỜI-CỦA-NGƯỜI-KHÁC" not in p for p in prompts)


def test_asr_downloads_audio_only_and_transcribes(tmp_path):
    from vnradar.extract.transcript import asr_extractor
    ran = []
    def runner(cmd, **kw):
        ran.append(cmd)
        (Path(cmd[cmd.index("-o") + 1]).parent / "audio.mp3").write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0)
    assert asr_extractor("https://youtu.be/abc", runner, lambda p: "xin chào") == "xin chào"
    assert "ba/b" in ran[0] and "duration<3600" in ran[0] and len(ran) == 1
    assert asr_extractor("https://evil.example/a", runner, lambda p: "x") is None
    def no_lib(p): raise ImportError("faster_whisper")
    assert asr_extractor("https://youtu.be/abc", runner, no_lib) is None      # chưa cài [asr]: bỏ qua, không sập
    assert asr_extractor("https://youtu.be/abc", lambda c, **k: subprocess.CompletedProcess(c, 1), lambda p: "x") is None


class SilentTTS:
    """TTS giả: ghi 3 giây im lặng bằng ffmpeg thật."""
    def synthesize(self, text, out_wav):
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=22050:cl=mono", "-t", "3", str(out_wav)],
                       check=True, capture_output=True)


def test_ass_timing_proportional_and_escaped():
    from vnradar.publish.render import build_ass, split_sentences
    sents = split_sentences("Câu một. Câu hai dài hơn nhiều! {lạ}")
    assert len(sents) == 3
    ass = build_ass(sents, 6.0)
    assert ass.count("Dialogue:") == 3 and "{lạ}" not in ass and "0:00:06.00" in ass


@pytest.mark.skipif(__import__("shutil").which("ffmpeg") is None, reason="cần ffmpeg")
def test_render_video_real_ffmpeg(tmp_path):
    from vnradar.publish.render import render_video
    out = render_video("Mở đầu hấp dẫn. Điểm một. Mời bạn đọc ở web.", SilentTTS(), tmp_path / "v.mp4")
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(out)],
                           capture_output=True, text=True, check=True).stdout
    assert "1080,1920" in probe


@pytest.mark.parametrize("call", [
    lambda http: YouTube("BI-MAT", http).search("q"),
    lambda http: fetch_comments("v1", "BI-MAT", http),
])
def test_youtube_api_key_never_appears_in_url_or_error(call):
    seen = []
    def handler(req):
        seen.append(req)
        return httpx.Response(403, json={})
    with pytest.raises(httpx.HTTPStatusError) as err:
        call(httpx.Client(transport=httpx.MockTransport(handler)))
    assert seen[0].headers["x-goog-api-key"] == "BI-MAT"
    assert "BI-MAT" not in str(seen[0].url) and "BI-MAT" not in str(err.value)


def test_render_video_quotes_windows_path_for_ffmpeg_filter(tmp_path):
    from vnradar.publish.render import render_video
    cmds = []
    def runner(cmd, **kw):
        cmds.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="3.0\n")
    class NoTTS:
        def synthesize(self, text, out_wav): pass
    render_video("Một câu.", NoTTS(), tmp_path / "v.mp4", runner=runner)
    arg = cmds[-1][cmds[-1].index("-vf") + 1]
    escaped = str(tmp_path / "v.ass").replace("\\", "/").replace(":", "\\:")
    assert arg == f"ass='{escaped}'"


@pytest.mark.parametrize("days,expected", [(30, True), (0, False)])
def test_youtube_search_limits_to_recent_vietnamese_videos(days, expected):
    seen = []
    def handler(req):
        seen.append(req.url.params)
        return httpx.Response(200, json={"items": []})
    YouTube("k", httpx.Client(transport=httpx.MockTransport(handler)), max_age_days=days).search("q")
    assert seen[0]["relevanceLanguage"] == "vi" and seen[0]["regionCode"] == "VN"
    assert ("publishedAfter" in seen[0]) is expected


def test_captions_survive_ytdlp_error_and_prefer_language_order():
    def runner(cmd, **kw):
        folder = Path(cmd[cmd.index("-o") + 1]).parent
        langs = cmd[cmd.index("--sub-langs") + 1].split(",")
        if "vi" not in langs:
            for lang, word in (("en", "hello"), ("zh", "nihao")):
                (folder / f"abc.{lang}.vtt").write_text(f"WEBVTT\n\n{word}\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 1)      # 429 ở một ngôn ngữ khác
    assert captions_extractor("https://www.youtube.com/watch?v=abc", runner) == "nihao"
    assert captions_extractor("https://www.youtube.com/watch?v=abc", runner, langs="en,zh") == "hello"


def test_ideas_prompt_includes_video_title():
    from vnradar.ideas.extractor import extract_ideas
    prompts = []
    def llm(prompt):
        prompts.append(prompt)
        return '{"novels": []}'
    extract_ideas("youtube:v", "không nhắc tên", llm, title="[End] Cửu Thiên Kiếm Pháp")
    assert "[End] Cửu Thiên Kiếm Pháp" in prompts[0]


def test_cli_prints_vietnamese_when_output_is_redirected_on_windows():
    """Chạy theo lịch trên Windows thì stdout là file cp1252: in tiếng Việt từng làm lệnh sập."""
    import os, subprocess, sys
    from pathlib import Path
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONPATH": str(Path(__file__).parents[1] / "src")}
    r = subprocess.run([sys.executable, "-m", "vnradar.cli", "--help"], env=env, capture_output=True, timeout=60)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")[-500:]
    assert "duyệt" in r.stdout.decode("utf-8")


# ---- Shorts và video dài là hai loại riêng ----
def test_parse_duration_and_kind():
    assert parse_duration("PT59S") == 59 and parse_duration("PT3M") == 180 and parse_duration("PT1H2M3S") == 3723
    assert parse_duration("P1DT1S") == 86401 and parse_duration("") is None and parse_duration("P") is None
    kinds = [Video(platform="youtube", video_id="x", url="u", duration=d).kind for d in (59, 180, 181, 0, None)]
    assert kinds == ["short", "short", "long", "", ""]


def test_youtube_shorts_search_asks_for_short_videos_and_reads_duration():
    seen = []

    def handler(req):
        seen.append(dict(req.url.params))
        if req.url.path.endswith("/search"):
            return httpx.Response(200, json={"items": [{"id": {"videoId": "v1"}}]})
        return httpx.Response(200, json={"items": [{"id": "v1", "snippet": {"title": "t"}, "statistics": {},
                                                    "contentDetails": {"duration": "PT45S"}}]})

    [v] = YouTube("k", httpx.Client(transport=httpx.MockTransport(handler)), video_duration="short").search("q")
    assert seen[0]["videoDuration"] == "short" and "contentDetails" in seen[1]["part"]
    assert v.duration == 45 and v.kind == "short" and v.url == "https://www.youtube.com/shorts/v1"
    assert Video(platform="youtube", video_id="x", url="https://www.youtube.com/shorts/x").kind == "short"


def test_discover_keeps_both_kinds_with_their_own_floor_and_fills_old_duration():
    old = Video(platform="youtube", video_id="old", url="u", title="truyện audio", views=10**6)
    st = Store()
    st.upsert(old)

    class D:
        def search(self, q, limit):
            mk = lambda i, views, d: Video(platform="youtube", video_id=i, url="u", title="truyện audio",
                                           views=views, duration=d, published_at=datetime.now(timezone.utc))
            return [mk("s", 500, 30), mk("l", 500, 900), mk("old", 10**6, 40)]

    added = []
    assert step_discover(st, D(), ["a", "b"], min_views_per_hour=100, min_views_per_hour_short=1000, added=added) == 1
    assert [v.video_id for v in added] == ["l"]          # Shorts 500/giờ chưa tới ngưỡng riêng; hai từ khóa không lặp
    assert st.get("youtube:old").duration == 40
    assert step_discover(Store(), D(), "a", only_kind="short") == 2


# ---------- TikTok: tên truyện nằm ngay đầu mô tả, không có nhãn "Tên truyện:" ----------
@pytest.mark.parametrize("description,title", [
    ("Toàn Cầu Ngự Thú, Ta Có Thể Thấy Được Lộ Tuyến Tiến Hoá | YTB “ Truyện Hhn | Review Manhua #truyenhhn",
     "Toàn Cầu Ngự Thú, Ta Có Thể Thấy Được Lộ Tuyến Tiến Hoá"),
    ("Khi được gỡ bỏ xiềng xích anh đây tẩn hết 🤕👊 - Huyền Thoại Tái Xuất #manhwa #review", "Huyền Thoại Tái Xuất"),
    ("Kẻ Hành Quyết - Full Bộ Miễn Phí Tại App G5 | Review Truyện", "Kẻ Hành Quyết"),
    ("Thi Sinh Tử, Quỷ Khiêng Quan Tài . #truyenmoi #manhua", "Thi Sinh Tử, Quỷ Khiêng Quan Tài"),
    ("Anh ta tưởng rằng nàng Elf ghét mình, nhưng thật ra nàng đang cứu anh ta. #dantruyen", None),
    ("#manhwa #reviewtruyen", None),
    ("REVIEW TRUYỆN HAY NHẤT HÔM NAY #xuhuong", None),
])
def test_tiktok_headline_is_a_title_hint(description, title):
    assert description_hints(description, "tiktok") == ({"title_vi": title} if title else {})
    assert description_hints(description) == {}          # YouTube: chỉ đọc dòng có nhãn


def test_tiktok_links_take_metadata_when_it_can_be_read():
    meta = Video(platform="tiktok", video_id="7457930654303407361", title="Ta Là Ai",
                 url="https://www.tiktok.com/@a/video/7457930654303407361")
    got = from_urls(["https://vt.tiktok.com/ZSabc123/", "https://vt.tiktok.com/ZSdef456/"],
                    fetch=lambda u: meta if "abc" in u else None)
    assert got[0] == meta
    assert got[1].video_id == "ZSdef456"


def test_tiktok_with_title_hint_but_no_speech_still_gets_an_idea(tmp_path):
    st = Store(tmp_path / "v.db")
    st.upsert(Video(platform="tiktok", video_id="1", url="https://www.tiktok.com/@a/video/1",
                    description="Huyền Thoại Tái Xuất #manhwa"))
    assert step_extract(st, [lambda u: None]) == 1
    assert step_ideas(st, None) == 1
    assert st.ideas_of("tiktok:1")[0].title_vi == "Huyền Thoại Tái Xuất"
