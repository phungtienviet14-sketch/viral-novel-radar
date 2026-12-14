"""Quét TikTok: trình duyệt giả, không mở mạng, không ngủ thật."""
import json
import random
from datetime import datetime, timedelta, timezone

import pytest

from vnradar.discover import tiktok
from vnradar.models import Stage
from vnradar.store import Store

NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)


def vid(n: int, age: timedelta = timedelta(days=1)) -> str:
    return str((int((NOW - age).timestamp()) << 32) + n)


def item(n, desc="Review truyện: Phàm Nhân Tu Tiên", views=100_000, handle="reviewer", age=timedelta(days=1)):
    return {"id": vid(n, age), "desc": desc, "createTime": int((NOW - age).timestamp()),
            "author": {"uniqueId": handle}, "stats": {"playCount": views}, "video": {"duration": 45}}


class Fake:
    def __init__(self, pages=None, warning=None, logged_in=True):
        self.pages = pages if pages is not None else {}
        self.warn, self.login = warning, logged_in
        self.opened, self.url = [], ""

    def logged_in(self):
        return self.login

    def open(self, url):
        self.url = url
        self.opened.append(url)

    def scroll(self):
        pass

    def warning(self):
        return self.warn

    def videos(self):
        return tiktok.videos_from(self.pages.get(self.url, []))


class Full(Fake):
    """Trang nào cũng đọc được một video."""
    def videos(self):
        return tiktok.videos_from([item(len(self.opened))])


def scan(st, browser, **kw):
    kw.setdefault("sleep", lambda s: None)
    return tiktok.run_scan(st, browser, rnd=random.Random(1), now=NOW, **kw)


def only(st, term="review truyện", follow=""):
    st.set_flag(tiktok.TERMS, term)
    st.set_flag(tiktok.CHANNELS, follow)


SEARCH = tiktok.target_url("search", "review truyện")


def test_channel_names_accept_handles_and_links():
    good, bad = tiktok.parse_channels("@Truyen.Hay\nhttps://www.tiktok.com/@abc_1/video/123?x=1\n\ntruyen.hay\n"
                                      "https://evil.example/@abc\nhai chữ")
    assert good == ["truyen.hay", "abc_1"]
    assert bad == ["https://evil.example/@abc", "hai chữ"]


def test_target_urls_are_read_only_pages():
    assert tiktok.target_url("channel", "abc") == "https://www.tiktok.com/@abc"
    assert tiktok.target_url("search", "#reviewtruyen") == "https://www.tiktok.com/tag/reviewtruyen"
    assert tiktok.target_url("search", "a&b=1") == "https://www.tiktok.com/search/video?q=a%26b%3D1"


def test_videos_from_reads_nested_json_and_ignores_other_objects():
    payload = {"data": [{"type": 1, "item": item(1, desc="Truyện hay #reviewtruyen", views=5)}],
               "user": {"id": "123", "desc": "không phải video"}}
    [v] = tiktok.videos_from(payload)
    assert v.url == f"https://www.tiktok.com/@reviewer/video/{v.video_id}"
    assert (v.views, v.duration, v.tags, v.channel) == (5, 45, ["reviewtruyen"], "reviewer")
    assert v.published_at == NOW - timedelta(days=1)


def test_date_comes_from_the_video_id_when_the_page_does_not_say():
    assert tiktok.posted_at(vid(1, timedelta(hours=3))) == NOW - timedelta(hours=3)


@pytest.mark.parametrize("text,n", [("987", 987), ("12.3K", 12300), ("1,2M", 1_200_000), ("", 0), ("abc", 0)])
def test_view_counts(text, n):
    assert tiktok.count(text) == n


@pytest.mark.parametrize("url,status,box,dialog", [
    ("https://www.tiktok.com/search", 429, False, ""),
    ("https://www.tiktok.com/captcha/x", 200, False, ""),
    ("https://www.tiktok.com/login?next=1", 200, False, ""),
    ("https://www.tiktok.com/search", 200, True, ""),
    ("https://www.tiktok.com/search", 200, False, "Kéo thanh trượt để ghép hình"),
])
def test_captcha_and_warnings_stop(url, status, box, dialog):
    assert tiktok.warning_of(url, status, box, dialog)


def test_ordinary_page_has_no_warning():
    assert tiktok.warning_of("https://www.tiktok.com/search/video?q=captcha", 200, False, "Chia sẻ video") is None


def test_scan_saves_viral_novel_videos_into_the_same_queue():
    st = Store()
    only(st)
    skipped: list = []
    pages = {SEARCH: [item(1), item(2, views=3), item(3, desc="Review phim ngắn tổng tài #phim")]}
    r = scan(st, Fake(pages), skipped=skipped)
    assert (r["ok"], r["pages"], r["read"], r["added"]) == (True, 1, 3, 1)
    assert [v.platform for v in st.by_stage(Stage.DISCOVERED)] == ["tiktok"]
    assert [reason for reason, _ in skipped] == ["phim"]                  # cùng bộ lọc thể loại với YouTube
    assert json.loads(st.get_flag(tiktok.LAST))["added"] == 1


def test_channel_scan_keeps_only_new_videos_of_that_channel():
    st = Store()
    only(st, follow="@kenh")
    url = tiktok.target_url("channel", "kenh")
    pages = {url: [item(1, handle="kenh", views=3), item(2, handle="kenh", age=timedelta(days=90)),
                   item(3, handle="kenhkhac")]}
    browser = Fake(pages)
    assert scan(st, browser)["added"] == 1
    assert sorted(browser.opened) == sorted([url, SEARCH])
    assert scan(st, Fake(pages))["added"] == 0                            # đã có trong kho


def test_captcha_pauses_until_a_person_resumes():
    st = Store()
    only(st)
    browser = Fake({SEARCH: [item(1)]}, warning="TikTok hiện captcha")
    r = scan(st, browser)
    assert not r["ok"] and "captcha" in r["note"] and r["added"] == 0
    again = Fake({SEARCH: [item(1)]})
    assert not scan(st, again)["ok"] and again.opened == []
    st.set_flag(tiktok.PAUSED, "")
    assert scan(st, again)["added"] == 1


def test_no_daily_cap_on_pages_or_videos():
    st = Store()
    st.set_flag(tiktok.TERMS, "\n".join(f"t{n}" for n in range(12)))
    st.record("tiktok_pages", 100)                                        # đếm cũ còn trong rate_log: không chặn nữa
    st.record("tiktok_videos", 100)
    pages = {tiktok.target_url("search", f"t{n}"): [item(n * 10 + k) for k in range(5)] for n in range(12)}
    r = scan(st, Fake(pages))
    assert (r["ok"], r["pages"], r["added"]) == (True, 12, 60)
    again = Fake(pages)
    assert scan(st, again)["pages"] == 12 and len(again.opened) == 12


def test_resume_reaches_the_pages_the_captcha_cut_off_first():
    st = Store()
    st.set_flag(tiktok.TERMS, "a\nb\nc\nd")

    class BlocksSecondPage(Full):
        def warning(self):
            return "TikTok hiện captcha" if len(self.opened) == 2 else None

    first = BlocksSecondPage()
    assert not scan(st, first)["ok"] and len(first.opened) == 2
    st.set_flag(tiktok.PAUSED, "")
    second = Full()
    tiktok.run_scan(st, second, rnd=random.Random(1), now=NOW + timedelta(hours=1), sleep=lambda s: None)
    assert len(second.opened) == 4 and not set(second.opened[:2]) & set(first.opened)


def test_emergency_stop_and_missing_login_open_nothing():
    st = Store()
    only(st)
    out = Fake(logged_in=False)
    assert "đăng nhập" in scan(st, out)["note"] and out.opened == []
    st.stop("thử")
    b = Fake()
    assert not scan(st, b)["ok"] and b.opened == []


def test_pages_are_spaced_out_at_random():
    st = Store()
    st.set_flag(tiktok.TERMS, "a\nb\nc")
    waits: list = []
    scan(st, Full(), sleep=waits.append)
    long_waits = [w for w in waits if w >= tiktok.BETWEEN_PAGES[0]]
    assert len(long_waits) == 2 and len(set(long_waits)) == 2


def test_nothing_readable_is_reported_as_broken():
    st = Store()
    only(st)
    r = scan(st, Fake())
    assert not r["ok"] and "giao diện" in r["note"] and not st.get_flag(tiktok.PAUSED)


def test_plan_covers_everything_oldest_first():
    scanned = {tiktok.target_url("channel", "a"): "2026-12-12", tiktok.target_url("search", "t1"): "2026-12-01"}
    got = tiktok.plan(["t1"], ["a", "b"], scanned, random.Random(0))
    assert got == [("channel", "b"), ("search", "t1"), ("channel", "a")]


def test_blank_pages_in_a_row_pause_even_without_a_visible_captcha():
    st = Store()
    st.set_flag(tiktok.TERMS, "a\nb\nc\nd")
    browser = Fake()
    r = scan(st, browser)
    assert not r["ok"] and len(browser.opened) == tiktok.EMPTY_IN_ROW and st.get_flag(tiktok.PAUSED)
    again = Fake()
    assert not scan(st, again)["ok"] and again.opened == []


class Captcha(Full):
    """Hiện captcha trong `shown` lần xem đầu, như khi người dùng đang giải."""
    def __init__(self, shown):
        super().__init__()
        self.shown = shown

    def warning(self):
        self.shown -= 1
        return "TikTok hiện captcha" if self.shown >= 0 else None


def test_waits_for_a_person_to_solve_the_captcha_then_reloads_the_page():
    st = Store()
    only(st)
    said: list = []
    browser = Captcha(shown=3)
    r = scan(st, browser, wait_captcha=60, say=said.append)
    assert r["ok"] and r["added"] == 1 and browser.opened == [SEARCH, SEARCH]
    assert len(said) == 1 and not st.get_flag(tiktok.PAUSED)


def test_unsolved_captcha_and_account_warnings_still_stop():
    st = Store()
    only(st)
    assert not scan(st, Captcha(shown=10**6), wait_captcha=20, say=lambda m: None)["ok"]
    assert st.get_flag(tiktok.PAUSED)
    st.set_flag(tiktok.PAUSED, "")
    said: list = []
    scan(st, Full(warning="TikTok trả mã 429"), wait_captcha=60, say=said.append)
    assert not said and "429" in st.get_flag(tiktok.PAUSED)
