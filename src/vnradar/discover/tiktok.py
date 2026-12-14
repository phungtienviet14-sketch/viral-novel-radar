"""Quét TikTok bằng Edge trên máy của chủ dự án. TikTok không có API công khai để tìm video của người khác.

Ranh giới cố định, không phải tùy chọn:
- chỉ mở trang tìm kiếm, hashtag, trang kênh rồi cuộn; không bấm, không gõ, không like, follow hay bình luận;
- chỉ đọc dữ liệu trình duyệt đã nhận cho trang đang mở; giữ link, mô tả, lượt xem (kèm kênh, ngày đăng, thời lượng
  để lọc video mới);
- không che việc trình duyệt đang được điều khiển tự động. Gặp captcha hay cảnh báo thì dừng ngay, không giải, và
  đứng yên tới khi chủ dự án bấm cho quét lại;
- đăng nhập do chủ dự án tự làm trong một cửa sổ Edge thường; radar không đụng tới mật khẩu.

Quét như vậy vẫn trái điều khoản của TikTok: tài khoản có thể bị hạn chế, và TikTok đổi giao diện thì hỏng.
Video lấy được đi qua đúng `step_discover` như YouTube nên dùng chung bộ lọc thể loại và cùng hàng đợi."""
from __future__ import annotations
import json
import os
import random
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Protocol
from urllib.parse import quote, urlsplit

from ..models import Video
from ..pipeline import step_discover
from ..store import Store, utcnow
from .base import is_viral

DEFAULT_TERMS = ["review truyện", "truyện audio", "review truyện tiên hiệp", "review truyện ngôn tình",
                 "review truyện xuyên không", "#reviewtruyen", "#truyenaudio"]
# Không có hạn mức theo ngày (chủ dự án chọn): mỗi lượt mở mọi kênh và từ khóa một lần, chỉ giữ nhịp chậm.
CHANNEL_DAYS = 30                       # theo dõi kênh: chỉ lấy video đăng trong N ngày
SETTLE = (5.0, 10.0)                    # giây chờ sau khi mở trang
SCROLL = (4.0, 9.0)                     # giây giữa hai lần cuộn
BETWEEN_PAGES = (30.0, 90.0)            # giây giữa hai trang
EMPTY_IN_ROW = 2                        # số trang rỗng liền nhau thì coi là bị chặn mà không nhận ra
WAIT_STEP = 5                           # giây giữa hai lần xem người dùng giải captcha xong chưa
WAIT_CAPTCHA = 600                      # `tiktok-scan --wait-captcha` chờ tối đa ngần này giây

# khóa trong account_state
CHANNELS, TERMS, PAUSED, LAST, SCANNED = ("tiktok_channels", "tiktok_terms", "tiktok_paused", "tiktok_last",
                                          "tiktok_scanned")

_HANDLE = re.compile(r"[A-Za-z0-9_.]{2,24}")
_HANDLE_IN_URL = re.compile(r"^(?:https?://)?(?:www\.|m\.)?tiktok\.com/@([A-Za-z0-9_.]{2,24})(?:[/?#].*)?$")
_ID = re.compile(r"\d{15,25}")
_WARNING = re.compile(
    r"captcha|verify to continue|drag the slider|drag the puzzle|select 2 objects|xác minh để tiếp tục|kéo thanh trượt"
    r"|kéo mảnh ghép|xoay hình|too many attempts|maximum number of attempts|quá nhiều lần|truy cập quá thường xuyên"
    r"|suspicious (?:activity|behavior)|hoạt động (?:đáng ngờ|bất thường)|unusual (?:activity|traffic)"
    r"|account (?:has been |was )?(?:banned|suspended|restricted)|tài khoản của bạn (?:đã )?bị", re.I)


class Blocked(RuntimeError):
    """TikTok đòi captcha hoặc cảnh báo: dừng hẳn."""


class Browser(Protocol):
    def logged_in(self) -> bool: ...
    def open(self, url: str) -> None: ...
    def scroll(self) -> None: ...
    def warning(self) -> str | None: ...
    def videos(self) -> list[Video]: ...


# ---------- danh sách kênh và từ khóa ----------
def channel_name(text: str) -> str | None:
    """"@ten", "ten" hoặc link kênh/video -> "ten"; chuỗi khác -> None."""
    s = (text or "").strip()
    if m := _HANDLE_IN_URL.match(s):
        return m.group(1).lower()
    s = s.removeprefix("@")
    return s.lower() if _HANDLE.fullmatch(s) else None


def parse_channels(text: str) -> tuple[list[str], list[str]]:
    """(kênh đã chuẩn hóa, không trùng; dòng không đọc được)."""
    good, bad = [], []
    for line in (x.strip() for x in text.splitlines()):
        if not line:
            continue
        if name := channel_name(line):
            if name not in good:
                good.append(name)
        else:
            bad.append(line)
    return good, bad


def channels(store: Store) -> list[str]:
    return parse_channels(store.get_flag(CHANNELS))[0]


def terms(store: Store) -> list[str]:
    saved = [x.strip() for x in store.get_flag(TERMS).splitlines() if x.strip()]
    return saved or list(DEFAULT_TERMS)


def target_url(kind: str, value: str) -> str:
    if kind == "channel":
        return f"https://www.tiktok.com/@{value}"
    if value.startswith("#"):
        return f"https://www.tiktok.com/tag/{quote(value[1:], safe='')}"
    return f"https://www.tiktok.com/search/video?q={quote(value, safe='')}"


def plan(search: list[str], follow: list[str], scanned: dict, rnd: random.Random) -> list[tuple[str, str]]:
    """Mọi kênh và từ khóa, mỗi trang một lần. Trang lâu chưa mở đi trước (ngang nhau thì ngẫu nhiên), nên lượt bị
    dừng giữa chừng thì lượt sau vào phần còn lại trước."""
    out = [("channel", c) for c in follow] + [("search", t) for t in search]
    return sorted(out, key=lambda p: (scanned.get(target_url(*p), ""), rnd.random()))


# ---------- đọc dữ liệu trang ----------
def posted_at(video_id: str) -> datetime | None:
    """32 bit cao của id video TikTok là giờ đăng (giây Unix)."""
    ts = int(video_id) >> 32
    return datetime.fromtimestamp(ts, tz=timezone.utc) if 1_400_000_000 < ts < 4_000_000_000 else None


def _int(x) -> int:
    try:
        return max(0, int(x))
    except (TypeError, ValueError):
        return 0


def count(text: str) -> int:
    """"12.3K", "1,2M", "987" -> số."""
    m = re.fullmatch(r"\s*([\d.,]+)\s*([KMB]?)\s*", text or "", re.I)
    if not m:
        return 0
    num, unit = m.group(1), m.group(2).upper()
    if not unit:
        return _int(re.sub(r"[.,]", "", num))
    try:
        return int(float(num.replace(",", ".")) * {"K": 1e3, "M": 1e6, "B": 1e9}[unit])
    except ValueError:
        return 0


def make_video(video_id: str, handle: str, desc: str, views: int, published: datetime | None = None,
               duration: int | None = None) -> Video:
    return Video(platform="tiktok", video_id=video_id, url=f"https://www.tiktok.com/@{handle}/video/{video_id}",
                 title=desc[:150], channel=handle, description=desc[:5000],
                 tags=re.findall(r"#(\w+)", desc)[:30], views=views,
                 published_at=published or posted_at(video_id), duration=duration or None)


def _one(x: dict) -> Video | None:
    vid = str(x.get("id") or x.get("aweme_id") or "")
    desc, author = x.get("desc"), x.get("author")
    if not (_ID.fullmatch(vid) and isinstance(desc, str)):
        return None
    handle = (author.get("uniqueId") or author.get("unique_id")) if isinstance(author, dict) else author
    if not (isinstance(handle, str) and _HANDLE.fullmatch(handle)):
        return None
    stats = x.get("stats") or x.get("statsV2") or x.get("statistics") or {}
    created = _int(x.get("createTime") or x.get("create_time"))
    media = x.get("video")
    return make_video(vid, handle, desc, _int(stats.get("playCount") or stats.get("play_count")),
                      datetime.fromtimestamp(created, tz=timezone.utc) if created else None,
                      _int(media.get("duration")) if isinstance(media, dict) else None)


def videos_from(payload) -> list[Video]:
    """Duyệt cả cây JSON, gom mọi mục trông giống một video. Không phụ thuộc tên khóa bọc ngoài (TikTok hay đổi)."""
    out: dict[str, Video] = {}
    stack = [payload]
    while stack:
        x = stack.pop()
        if isinstance(x, list):
            stack.extend(reversed(x))
        elif isinstance(x, dict):
            if v := _one(x):
                out.setdefault(v.video_id, v)
            else:
                stack.extend(reversed(list(x.values())))
    return list(out.values())


def warning_of(url: str, status: int, captcha_box: bool, dialog_text: str) -> str | None:
    """Lý do phải dừng, hoặc None. Chỉ soi chữ trong hộp thoại: mô tả video có thể chứa đúng những từ đó."""
    path = urlsplit(url).path.lower()
    if status in (403, 429):
        return f"TikTok trả mã {status}"
    if "captcha" in path or path.startswith("/verify"):
        return "bị chuyển sang trang captcha"
    if path.startswith("/login"):
        return "bị đưa về trang đăng nhập"
    if captcha_box:
        return "TikTok hiện captcha"
    if m := _WARNING.search(dialog_text or ""):
        return f"TikTok cảnh báo ({m.group(0)})"
    return None


# ---------- một lượt quét ----------
class _Page:
    """Video đọc được trên một trang, đưa vào `step_discover` như một nguồn tìm kiếm."""
    platform = "tiktok"

    def __init__(self, found: list[Video], store: Store, keep: Callable[[Video], bool]):
        self.found, self.store, self.keep = found, store, keep

    def search(self, query: str, limit: int) -> list[Video]:
        return [v for v in self.found if self.store.get(v.key) is None and self.keep(v)][:limit]


def _check(browser: Browser, wait: float = 0, sleep: Callable[[float], None] = time.sleep,
           say: Callable[[str], None] = print) -> bool:
    """Gặp cảnh báo thì ném Blocked. Riêng captcha, khi có người ngồi máy (`wait` > 0 giây) thì để yên cửa sổ cho
    họ tự giải rồi đi tiếp; radar không đụng vào captcha. Trả True nếu vừa phải chờ."""
    reason = browser.warning()
    if not reason:
        return False
    if wait and "captcha" in reason:
        say(f"{reason}. Hãy giải trong cửa sổ Edge đang mở, tôi chờ tối đa {int(wait // 60)} phút.")
        for _ in range(int(wait // WAIT_STEP)):
            sleep(WAIT_STEP)
            reason = browser.warning()
            if not reason:
                return True
            if "captcha" not in reason:
                break
    raise Blocked(reason)


def run_scan(store: Store, browser: Browser, skipped: list | None = None, min_vph: float = 100,
             rnd: random.Random | None = None, sleep: Callable[[float], None] = time.sleep,
             now: datetime | None = None, wait_captcha: float = 0, say: Callable[[str], None] = print) -> dict:
    """Một lượt quét. Trả báo cáo {at, ok, pages, read, added, skipped, note} và lưu lại cho trang quản lý."""
    rnd = rnd or random.Random()
    at = now or utcnow()
    skipped = [] if skipped is None else skipped
    report = {"at": at.isoformat(timespec="seconds"), "ok": False, "pages": 0, "read": 0, "added": 0, "skipped": 0,
              "note": ""}

    def done(note: str = "", ok: bool = False) -> dict:
        report.update(ok=ok, note=note, skipped=len(skipped))
        store.set_flag(LAST, json.dumps(report, ensure_ascii=False))
        return report

    if store.stopped:
        return done("đang dừng khẩn cấp")
    if reason := store.get_flag(PAUSED):
        return done(f"đang tạm dừng vì: {reason}. Mở TikTok kiểm tra, ổn thì chạy `vnradar tiktok-resume`")
    if not browser.logged_in():
        return done("chưa đăng nhập TikTok: chạy `vnradar tiktok-login`, đăng nhập rồi đóng cửa sổ")

    scanned = json.loads(store.get_flag(SCANNED) or "{}")
    seen: set[str] = set()
    empty = 0
    for i, (kind, value) in enumerate(plan(terms(store), channels(store), scanned, rnd)):
        if i:
            sleep(rnd.uniform(*BETWEEN_PAGES))
        url = target_url(kind, value)
        scanned[url] = at.isoformat(timespec="seconds")   # ghi trước khi mở: trang hay bị chặn không chắn đầu hàng
        store.set_flag(SCANNED, json.dumps(scanned))
        report["pages"] += 1
        try:
            browser.open(url)
            sleep(rnd.uniform(*SETTLE))
            if _check(browser, wait_captcha, sleep, say):
                browser.open(url)                    # giải xong thì tải lại trang để lấy đủ video
                sleep(rnd.uniform(*SETTLE))
                _check(browser, wait_captcha, sleep, say)
            for _ in range(rnd.randint(1, 3)):
                browser.scroll()
                sleep(rnd.uniform(*SCROLL))
                _check(browser, wait_captcha, sleep, say)
            found = browser.videos()
        except Blocked as e:
            store.set_flag(PAUSED, str(e))
            return done(f"DỪNG: {e}")
        except Exception as e:                       # trình duyệt bị đóng, mạng rớt...: thôi lượt này, không tạm dừng
            first = str(e).splitlines()[0][:200] if str(e) else ""
            return done(f"lỗi trình duyệt: {type(e).__name__}: {first}")

        # Captcha kiểu lạ không khớp bộ chọn thì trang chỉ trống trơn: đừng đi tiếp, dừng như gặp captcha.
        empty = 0 if found else empty + 1
        if empty >= EMPTY_IN_ROW:
            reason = f"{empty} trang liền không đọc được video nào (captcha không nhận ra được, hoặc TikTok đổi giao diện)"
            store.set_flag(PAUSED, reason)
            return done(f"DỪNG: {reason}")

        if kind == "channel":
            found = [v for v in found if v.channel.lower() == value]

            def keep(v: Video) -> bool:
                return v.published_at is not None and (at - v.published_at).days < CHANNEL_DAYS
        else:
            def keep(v: Video) -> bool:
                return is_viral(v, min_vph, now=at)
        report["read"] += len(found)
        added: list[Video] = []
        step_discover(store, _Page(found, store, keep), value, len(found), only_viral=False, skipped=skipped,
                      added=added, seen=seen)
        report["added"] += len(added)
    if report["pages"] and not report["read"]:
        return done("không đọc được video nào: có thể TikTok đã đổi giao diện")
    return done(ok=True)


# ---------- Edge thật ----------
def edge_path() -> str:
    for root in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if root and (p := Path(root) / "Microsoft" / "Edge" / "Application" / "msedge.exe").is_file():
            return str(p)
    raise FileNotFoundError("không thấy Microsoft Edge trên máy này")


def open_login(profile: Path, popen: Callable = subprocess.Popen) -> None:
    """Edge thường (không tự động hóa) với hồ sơ riêng của radar, để chủ dự án tự đăng nhập."""
    profile.mkdir(parents=True, exist_ok=True)
    popen([edge_path(), f"--user-data-dir={profile.resolve()}", "--no-first-run", "--no-default-browser-check",
           "https://www.tiktok.com/login"])


_CAPTCHA_BOX = ("#captcha_container, #captcha-verify-container, .captcha_verify_container, "
                ".captcha-verify-container, .secsdk-captcha-drag-icon, iframe[src*='captcha']")
_DATA_API = re.compile(r"^https://www\.tiktok\.com/api/(?:search|challenge/item_list|post/item_list)")
_DOM_VIDEOS = """() => [...document.querySelectorAll('a[href*="/video/"]')].map(a => {
  const box = a.closest('[data-e2e$="item"], [data-e2e$="item-container"]') || a;
  const img = a.querySelector('img[alt]');
  const views = box.querySelector('[data-e2e="video-views"]');
  return {href: a.href, desc: img ? img.alt : '', views: views ? views.textContent : ''};
})"""
_PAGE_DATA = """() => { const s = document.getElementById('__UNIVERSAL_DATA_FOR_REHYDRATION__');
  return s ? s.textContent : ''; }"""


class EdgeBrowser:
    """Edge do Playwright điều khiển, dùng hồ sơ riêng đã đăng nhập. Có hiện cửa sổ; chỉ mở trang và cuộn."""

    def __init__(self, profile: Path):
        self.profile = profile
        self._responses: list = []
        self._status = 200

    def __enter__(self) -> "EdgeBrowser":
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        try:
            # chromium_sandbox: Playwright mặc định tắt hộp cát; trình duyệt đang đăng nhập thì phải giữ.
            self._ctx = self._pw.chromium.launch_persistent_context(
                str(self.profile.resolve()), channel="msedge", headless=False, no_viewport=True, chromium_sandbox=True)
        except Exception:
            self._pw.stop()
            raise
        self._page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        self._page.on("response", self._on_response)
        return self

    def __exit__(self, *exc) -> None:
        try:
            self._ctx.close()
        finally:
            self._pw.stop()

    def _on_response(self, r) -> None:
        if _DATA_API.match(r.url):
            self._responses.append(r)

    def logged_in(self) -> bool:
        return any(c["name"] == "sessionid" and c["value"] for c in self._ctx.cookies("https://www.tiktok.com"))

    def open(self, url: str) -> None:
        self._responses = []
        r = self._page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        self._status = r.status if r else 200

    def scroll(self) -> None:
        self._page.mouse.wheel(0, random.randint(600, 1400))

    def warning(self) -> str | None:
        status = next((r.status for r in self._responses if r.status in (403, 429)), self._status)
        box = self._page.locator(_CAPTCHA_BOX)
        visible = any(box.nth(i).is_visible() for i in range(box.count()))
        dialogs = " ".join(self._page.locator("[role='dialog']").all_inner_texts())
        return warning_of(self._page.url, status, visible, dialogs)

    def videos(self) -> list[Video]:
        payloads = []
        for r in self._responses:
            try:
                payloads.append(r.json())
            except Exception:                        # phản hồi rỗng hoặc không phải JSON
                continue
        try:
            payloads.append(json.loads(self._page.evaluate(_PAGE_DATA) or "null"))
        except ValueError:
            pass
        out = {v.video_id: v for v in videos_from(payloads)}
        for d in self._page.evaluate(_DOM_VIDEOS):   # dự phòng khi dữ liệu JSON đổi dạng
            m = re.search(r"/@([A-Za-z0-9_.]{2,24})/video/(\d{15,25})", d.get("href") or "")
            if m and m.group(2) not in out:
                out[m.group(2)] = make_video(m.group(2), m.group(1), d.get("desc") or "", count(d.get("views") or ""))
        return list(out.values())
