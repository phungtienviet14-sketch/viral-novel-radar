"""Trang quản lý cục bộ (tiếng Việt), chỉ dùng thư viện chuẩn: không thêm phụ thuộc, không tốn tiền.

AN TOÀN: trang KHÔNG có đăng nhập. Vì vậy chỉ bind loopback (127.0.0.1/::1/localhost), từ chối host khác,
kiểm Host (chống DNS rebinding) và Origin + token CSRF cho mọi thao tác ghi. Trang chỉ ĐỔI TRẠNG THÁI trong SQLite
(duyệt/sửa/từ chối nháp, xử lý hàng chờ, dừng khẩn cấp); không có đường nào đăng bài thật hay gọi YouTube/DeepSeek.
Dữ liệu video/truyện là dữ liệu không tin cậy: mọi chuỗi đi qua `esc()`, mọi URL qua `safe_url()`."""
from __future__ import annotations
import hmac
import html
import ipaddress
import json
import os
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .comment.moderation import POSTING_KINDS, DraftQueue
from .config import Settings
from .discover.base import views_per_hour
from .models import Stage
from .pipeline import dismiss, resolve_manual, unmatched_stats
from .publish.similarity import ngram_overlap
from .store import Store, utcnow

PAGE = 50
MAX_BODY = 256 * 1024
MAX_TEXT = 5000
OVERLAP_MAX = 0.10                       # cùng ngưỡng với publish.script.write_script
PKG_ID = re.compile(r"^[0-9a-f]{16}$")
REASONS = {
    "no_title": "Video không nói rõ tên truyện",
    "no_index": "Chưa có danh mục hoặc dữ liệu Hán Việt để tra",
    "not_in_catalog": "Không thấy trong danh mục (truyện Hàn/Nhật, chưa nạp, hoặc tên Việt đổi hẳn)",
    "ambiguous": "Có ứng viên gần giống nhưng chưa đủ chắc",
    "llm_declined": "Có ứng viên nhưng DeepSeek không dám chọn",
    "manual": "Do người nhập tay",
}
STAGES = {"discovered": "mới quét", "text_extracted": "đã có phụ đề", "idea_extracted": "đã rút ý tưởng",
          "source_matched": "đã khớp truyện gốc", "handed_off": "đã đề xuất dịch", "rejected": "đã loại"}
DRAFT_STATUS = {"pending": "chờ duyệt", "approved": "đã duyệt", "rejected": "đã từ chối", "posted": "đã đăng",
                "dry_run": "chạy thử (không đăng)", "failed": "lỗi khi đăng"}
KIND = {"comment": "Bình luận", "reply": "Trả lời"}
CSS = """body{font:15px/1.5 system-ui,sans-serif;margin:0;background:#f5f5f7;color:#1d1d1f}
header{background:#1d1d1f;color:#fff;padding:.6rem 1.2rem;display:flex;gap:1rem;align-items:center;flex-wrap:wrap}
header a{color:#cfd8ff;text-decoration:none}header a.on{color:#fff;font-weight:700}
header form{margin-left:auto}main{max-width:1100px;margin:1rem auto;padding:0 1rem}
.card{background:#fff;border-radius:8px;padding:.9rem 1.1rem;margin:.8rem 0;box-shadow:0 1px 2px #0002}
.banner{background:#b00020;color:#fff;padding:.5rem 1.2rem}.msg{background:#e6f4ea;border:1px solid #9ad0a8;padding:.5rem 1rem;border-radius:6px}
.err{background:#fdecea;border-color:#f0a8a0}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:.3rem .5rem;border-bottom:1px solid #eee;vertical-align:top}
textarea{width:100%;min-height:5rem;box-sizing:border-box}input[type=text]{width:100%;box-sizing:border-box}
button{cursor:pointer;padding:.3rem .7rem}.danger{background:#b00020;color:#fff;border:0;border-radius:4px}
.ok{background:#1a7f37;color:#fff;border:0;border-radius:4px}.muted{color:#666;font-size:13px}.tag{padding:1px 7px;border-radius:9px;background:#eee;font-size:13px}
.bar{height:10px;background:#ddd;border-radius:5px;overflow:hidden}.bar i{display:block;height:100%;background:#1a7f37}.bar i.hi{background:#b00020}"""
NAV = [("/", "Tổng quan"), ("/review", "Chờ duyệt ý tưởng"), ("/drafts", "Nháp bình luận"), ("/packages", "Nháp video"),
       ("/videos", "Video & ý tưởng")]


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def safe_url(u: str) -> str:
    """Chỉ cho http(s) làm href; mọi thứ khác (javascript:, data:...) thành '#'."""
    u = (u or "").strip()
    return u if re.match(r"^https?://[^\s\"'<>]+$", u) else "#"


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


@dataclass
class Response:
    status: int = 200
    body: bytes = b""
    headers: dict = field(default_factory=dict)


def _redirect(path: str, msg: str = "", err: bool = False) -> Response:
    from urllib.parse import quote
    loc = path + (f"?{'err' if err else 'msg'}={quote(msg)}" if msg else "")
    return Response(303, b"", {"Location": loc})


class App:
    def __init__(self, settings: Settings, publish_dir: str | Path | None = None, token: str | None = None,
                 allowed_hosts: set[str] | None = None, llm_cost_per_call: float | None = None):
        self.s = settings
        self.publish_dir = Path(publish_dir or os.environ.get("VNR_PUBLISH_DIR", "data/publish"))
        self.token = token or secrets.token_urlsafe(24)
        self.allowed_hosts = allowed_hosts            # None = không kiểm Host (chỉ cho test)
        self.cost = llm_cost_per_call if llm_cost_per_call is not None else float(os.environ.get("VNR_LLM_COST_PER_CALL", "0.0005"))

    # ------------------------------------------------------------------ vào/ra
    def handle(self, method: str, target: str, headers: dict[str, str], body: bytes = b"") -> Response:
        h = {k.lower(): v for k, v in headers.items()}
        if self.allowed_hosts is not None and h.get("host", "") not in self.allowed_hosts:
            return self._text(403, "Host không hợp lệ (chỉ truy cập qua 127.0.0.1/localhost).")
        u = urlsplit(target)
        q = {k: v[-1] for k, v in parse_qs(u.query).items()}
        st = Store(self.s.db)
        try:
            if method == "GET":
                page = self.GET.get(u.path)
                return page(self, st, q) if page else self._text(404, "Không có trang này.")
            if method != "POST":
                return self._text(405, "Không hỗ trợ phương thức này.")
            origin = h.get("origin")
            if origin and self.allowed_hosts is not None and urlsplit(origin).netloc not in self.allowed_hosts:
                return self._text(403, "Origin không hợp lệ.")
            if len(body) > MAX_BODY:
                return self._text(413, "Dữ liệu quá lớn.")
            f = {k: v[-1] for k, v in parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True).items()}
            if not hmac.compare_digest(f.get("csrf", ""), self.token):
                return self._text(403, "Thiếu hoặc sai mã CSRF: tải lại trang rồi thử lại.")
            act = self.POST.get(u.path)
            return act(self, st, f) if act else self._text(404, "Không có thao tác này.")
        finally:
            st.db.close()

    @staticmethod
    def _text(status: int, msg: str) -> Response:
        return Response(status, esc(msg).encode(), {"Content-Type": "text/plain; charset=utf-8"})

    def _form(self, action: str, inner: str, extra: str = "") -> str:
        return f'<form method="post" action="{esc(action)}"><input type="hidden" name="csrf" value="{esc(self.token)}">{inner}{extra}</form>'

    def _page(self, st: Store, path: str, title: str, content: str, q: dict | None = None) -> Response:
        q = q or {}
        nav = "".join(f'<a href="{p}"{" class=on" if p == path else ""}>{n}</a>' for p, n in NAV)
        banner = ""
        if st.stopped:
            banner = (f'<div class="banner">ĐANG DỪNG KHẨN CẤP: {esc(st.get_flag("stop_reason") or "không rõ lý do")} — '
                      + self._form("/resume", '<button>Bật lại</button>') .replace("<form", '<form style="display:inline"') + "</div>")
            stopbtn = ""
        else:
            stopbtn = self._form("/stop", '<input type="hidden" name="reason" value="bấm từ trang quản lý">'
                                 '<button class="danger">DỪNG KHẨN CẤP</button>')
        flash = ""
        if q.get("msg"):
            flash = f'<p class="msg">{esc(q["msg"])}</p>'
        if q.get("err"):
            flash = f'<p class="msg err">{esc(q["err"])}</p>'
        doc = (f'<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
               f'<title>{esc(title)} · Radar</title><style>{CSS}</style><header><b>Radar</b>{nav}{stopbtn}</header>{banner}'
               f'<main>{flash}<h1>{esc(title)}</h1>{content}</main></html>')
        return Response(200, doc.encode(), {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store",
                                            "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                                            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'"})

    # ------------------------------------------------------------------ tổng quan + hạn mức
    def _meter(self, label: str, used: int, cap: int, unit: str = "") -> str:
        pct = min(100, round(100 * used / cap)) if cap else 100
        state = "HẾT HẠN MỨC" if used >= cap else ("gần hết" if pct >= 80 else "còn")
        return (f'<tr><td>{esc(label)}</td><td>{used} / {cap} {esc(unit)}</td>'
                f'<td style="width:35%"><div class="bar"><i class="{"hi" if pct >= 80 else ""}" style="width:{pct}%"></i></div></td>'
                f'<td>{state}</td></tr>')

    def page_home(self, st: Store, q: dict) -> Response:
        s = self.s
        yt, llm = st.used_today(("youtube_quota",)), st.used_today(("llm_calls",))
        posted = st.used_today(POSTING_KINDS)
        rows = (self._meter("YouTube Data API (hôm nay, UTC)", yt, s.youtube_daily_quota, "đơn vị quota")
                + self._meter("DeepSeek (số lượt gọi)", llm, s.llm_daily_calls, "lượt")
                + self._meter("Bình luận/trả lời đã đăng thật", posted, s.comment_daily_limit, "bản"))
        cost = (f"~{llm * self.cost:.4f} USD (ước tính {self.cost} USD/lượt; radar chưa ghi số token nên đây là số "
                f"gần đúng, chỉnh bằng VNR_LLM_COST_PER_CALL)")
        dry = ('<b>BẬT</b>: duyệt chỉ đánh dấu, không có gì được đăng' if s.comment_dry_run
               else '<b>TẮT</b>: lệnh đăng chạy ngoài trang này sẽ đăng thật các nháp đã duyệt (vẫn theo hạn mức ngày)')
        keys = (f'YouTube: {"đã có" if s.youtube_key else "chưa có"} khóa · DeepSeek: {"đã có" if s.deepseek_key else "chưa có"} khóa')
        day = utcnow().astimezone(timezone.utc).date()
        hist = {}
        for r in st.db.execute("SELECT substr(at,1,10) d, kind, SUM(units) n FROM rate_log WHERE at>=? GROUP BY d, kind",
                               ((datetime.combine(day, datetime.min.time(), timezone.utc) - timedelta(days=6)).isoformat(),)):
            hist.setdefault(r["d"], {})[r["kind"]] = r["n"]
        hrows = "".join(f'<tr><td>{esc(d)}</td><td>{v.get("youtube_quota", 0)}</td><td>{v.get("llm_calls", 0)}</td>'
                        f'<td>{v.get("comment", 0) + v.get("reply", 0)}</td></tr>' for d, v in sorted(hist.items(), reverse=True))
        us = unmatched_stats(st)
        pending = len(st.drafts("pending"))
        rate = f'{us["matched"] / us["ideas"]:.0%}' if us["ideas"] else "chưa có ý tưởng"
        c = (f'<div class="card"><h2>Hạn mức hôm nay</h2><table>{rows}</table>'
             f'<p>Chi phí DeepSeek hôm nay: {esc(cost)}</p><p class="muted">{esc(keys)} (khóa không bao giờ hiển thị)</p></div>'
             f'<div class="card"><h2>Chế độ chạy thử (dry-run)</h2><p>{dry}.</p>'
             f'<p class="muted">Trang này không đăng gì và không gọi API; nó chỉ đổi trạng thái trong SQLite.</p></div>'
             f'<div class="card"><h2>Việc đang chờ</h2><ul><li><a href="/review">{us["open"]} ý tưởng chưa tìm được truyện gốc</a></li>'
             f'<li><a href="/drafts">{pending} nháp bình luận chờ duyệt</a></li>'
             f'<li>Tỉ lệ khớp truyện gốc: <b>{esc(rate)}</b> ({us["matched"]}/{us["ideas"]} ý tưởng)</li></ul></div>'
             f'<div class="card"><h2>7 ngày gần nhất</h2><table><tr><th>Ngày (UTC)</th><th>YouTube quota</th><th>Lượt DeepSeek</th>'
             f'<th>Đã đăng</th></tr>{hrows or "<tr><td colspan=4>Chưa có dữ liệu</td></tr>"}</table></div>')
        return self._page(st, "/", "Tổng quan", c, q)

    # ------------------------------------------------------------------ hàng chờ duyệt ý tưởng
    def page_review(self, st: Store, q: dict) -> Response:
        items = st.unmatched("open")
        n, page = len(items), max(1, _int(q.get("page"), 1))
        out = [f'<p class="muted">{n} ý tưởng chờ duyệt. Chọn ứng viên, nhập tay tên Trung + URL https (ghi nhớ làm bí danh cho video sau), '
               f'hoặc loại nếu không phải truyện chữ Trung.</p>']
        for u in items[(page - 1) * PAGE: page * PAGE]:
            v = st.get(u.video_key)
            vlink = f'<a href="{esc(safe_url(v.url))}" rel="noreferrer noopener" target="_blank">{esc(v.title or v.url)}</a>' if v else esc(u.video_key)
            cands = ""
            pick_fields = f'<input type="hidden" name="idea_key" value="{esc(u.idea_key)}"><input type="hidden" name="i" value="@@I@@"><button class="ok">Chọn</button>'
            for i, c in enumerate(u.candidates[:5]):
                ev = "".join(f" · {esc(x)}" for x in (["khớp tác giả"] if c.get("author_hit") else []) +
                             ([f'{len(c["char_hits"])} nhân vật'] if c.get("char_hits") else []))
                cands += (f'<tr><td>{float(c.get("score", 0)):.2f}</td><td>{esc(c.get("title_zh"))}<br><span class="muted">{esc(c.get("author"))}{ev}</span></td>'
                          f'<td><a href="{esc(safe_url(c.get("url", "")))}" rel="noreferrer noopener" target="_blank">{esc(c.get("site"))}</a></td>'
                          f'<td>{self._form("/review/pick", pick_fields.replace("@@I@@", str(i)))}</td></tr>')
            cand_t = f'<table><tr><th>Điểm</th><th>Truyện</th><th>Nguồn</th><th></th></tr>{cands}</table>' if cands else '<p class="muted">Không có ứng viên nào.</p>'
            manual = self._form("/review/manual",
                                f'<input type="hidden" name="idea_key" value="{esc(u.idea_key)}">'
                                '<label>Tên Trung <input type="text" name="title_zh" required></label>'
                                '<label>URL https <input type="text" name="url" placeholder="https://..." required></label>'
                                '<button>Nhập tay</button>')
            dis = self._form("/review/dismiss", f'<input type="hidden" name="idea_key" value="{esc(u.idea_key)}">'
                             '<input type="text" name="note" placeholder="Ghi chú (vd: truyện Hàn)"><button class="danger">Loại</button>')
            out.append(f'<div class="card"><h3>{esc(u.title or "(không rõ tên)")} <span class="tag">{esc(u.reason)}</span></h3>'
                       f'<p>{esc(REASONS.get(u.reason, u.reason))} · thử {u.attempts} lần · từ video {vlink}</p>{cand_t}{manual}{dis}</div>')
        out.append(_pager("/review", page, n))
        return self._page(st, "/review", "Chờ duyệt ý tưởng", "".join(out), q)

    def post_review_pick(self, st: Store, f: dict) -> Response:
        u = st.unmatched_of(f.get("idea_key", ""))
        i = _int(f.get("i"), -1)
        if not u or u.status != "open" or not 0 <= i < len(u.candidates[:5]):
            return _redirect("/review", "Ứng viên không còn hợp lệ.", True)
        c = u.candidates[i]
        return self._resolve(st, u.idea_key, c.get("title_zh", ""), c.get("url", ""), c.get("site") or "catalog")

    def post_review_manual(self, st: Store, f: dict) -> Response:
        return self._resolve(st, f.get("idea_key", ""), f.get("title_zh", "").strip(), f.get("url", "").strip(), "manual")

    def _resolve(self, st: Store, key: str, zh: str, url: str, site: str) -> Response:
        try:
            m = resolve_manual(st, key, zh, url, site)
        except (ValueError, KeyError) as e:
            return _redirect("/review", f"Không ghi được: {e}", True)
        return _redirect("/review", f"Đã ghi {key} → {m.title_zh}")

    def post_review_dismiss(self, st: Store, f: dict) -> Response:
        key = f.get("idea_key", "")
        if not st.unmatched_of(key):
            return _redirect("/review", "Không thấy ý tưởng này trong hàng chờ.", True)
        dismiss(st, key, f.get("note", "")[:200])
        return _redirect("/review", f"Đã loại {key}")

    # ------------------------------------------------------------------ nháp bình luận
    def _queue(self, st: Store) -> DraftQueue:
        return DraftQueue(st, self.s.comment_daily_limit, self.s.comment_dry_run)

    def page_drafts(self, st: Store, q: dict) -> Response:
        out = ['<p class="muted">Duyệt chỉ đánh dấu "đã duyệt". Việc đăng (nếu có) chạy ngoài trang này, theo hạn mức ngày và chế độ dry-run.</p>']
        pend = st.drafts("pending")
        if not pend:
            out.append('<div class="card">Không có nháp nào chờ duyệt.</div>')
        for d in pend:
            v = st.get(d.video_key)
            vlink = f'<a href="{esc(safe_url(v.url))}" rel="noreferrer noopener" target="_blank">{esc(v.title or v.url)}</a>' if v else esc(d.video_key)
            body = (f'<input type="hidden" name="id" value="{d.id}"><textarea name="text" maxlength="{MAX_TEXT}">{esc(d.text)}</textarea>'
                    '<button name="action" value="save">Lưu sửa</button> <button class="ok" name="action" value="approve">Duyệt</button> '
                    '<button class="danger" name="action" value="reject">Từ chối</button>')
            tgt = f' · trả lời bình luận #{esc(d.target_id)}' if d.target_id else ""
            out.append(f'<div class="card"><b>#{d.id} {esc(KIND.get(d.kind, d.kind))}</b>{tgt} · video {vlink}{self._form("/drafts/act", body)}</div>')
        recent = [d for s_ in ("approved", "dry_run", "posted", "failed", "rejected") for d in st.drafts(s_)]
        recent.sort(key=lambda d: -d.id)
        rows = "".join(f'<tr><td>#{d.id}</td><td>{esc(KIND.get(d.kind, d.kind))}</td><td>{esc(DRAFT_STATUS.get(d.status, d.status))}</td><td>{esc(d.text[:160])}</td></tr>' for d in recent[:30])
        if rows:
            out.append(f'<div class="card"><h2>Đã xử lý gần đây</h2><table>{rows}</table></div>')
        return self._page(st, "/drafts", "Nháp bình luận", "".join(out), q)

    def post_drafts_act(self, st: Store, f: dict) -> Response:
        did, act = _int(f.get("id"), -1), f.get("action", "")
        d = st.get_draft(did)
        if not d or d.status != "pending":
            return _redirect("/drafts", "Nháp không còn ở trạng thái chờ duyệt.", True)
        text = f.get("text", "").strip()
        if act in ("save", "approve") and (not text or len(text) > MAX_TEXT):
            return _redirect("/drafts", f"Nội dung phải có chữ và không quá {MAX_TEXT} ký tự.", True)
        q = self._queue(st)
        if act in ("save", "approve") and text != d.text:
            st.update_draft_text(did, text)
        if act == "save":
            return _redirect("/drafts", f"Đã lưu nháp #{did}")
        if act == "approve":
            if not q.approve(did):
                return _redirect("/drafts", "Không duyệt được nháp này.", True)
            return _redirect("/drafts", f"Đã duyệt nháp #{did}" + (" (chế độ chạy thử: sẽ không đăng thật)" if self.s.comment_dry_run else ""))
        if act == "reject":
            q.reject(did)
            return _redirect("/drafts", f"Đã từ chối nháp #{did}")
        return _redirect("/drafts", "Thao tác không hợp lệ.", True)

    def post_stop(self, st: Store, f: dict) -> Response:
        st.stop((f.get("reason") or "thủ công")[:200])
        return _redirect("/", "Đã DỪNG KHẨN CẤP: mọi lệnh đăng sẽ không chạy cho tới khi bật lại.")

    def post_resume(self, st: Store, f: dict) -> Response:
        st.resume()
        return _redirect("/", "Đã bật lại.")

    # ------------------------------------------------------------------ nháp video (thư mục publish)
    def _packages(self) -> list[tuple[str, dict]]:
        out = []
        if self.publish_dir.is_dir():
            for d in sorted(self.publish_dir.iterdir()):
                p = d / "meta.json"
                if PKG_ID.match(d.name) and d.is_dir() and p.is_file():
                    try:
                        out.append((d.name, json.loads(p.read_text(encoding="utf-8"))))
                    except (OSError, ValueError):
                        continue
        return out

    def page_packages(self, st: Store, q: dict) -> Response:
        out = ['<p class="muted">Duyệt ở đây chỉ đổi trạng thái trong thư mục chờ đăng. Đăng video vẫn làm tay (kéo thả vào YouTube Studio).</p>']
        pk = self._packages()
        if not pk:
            out.append(f'<div class="card">Chưa có nháp video nào trong <code>{esc(self.publish_dir)}</code>.</div>')
        for pid, meta in pk:
            status = meta.get("status", "")
            script = _read(self.publish_dir / pid / "script.txt")
            badge = f'<span class="tag">{esc({"pending_review": "chờ duyệt", "needs_review": "độ giống cao, cần xem kỹ", "approved": "đã duyệt", "rejected": "đã từ chối"}.get(status, status))}</span>'
            head = (f'<b>{esc(meta.get("title") or pid)}</b> {badge} · độ giống {esc(meta.get("overlap", "?"))} (ngưỡng {OVERLAP_MAX})'
                    f' · {"có" if meta.get("has_video") else "chưa có"} file video{" (cũ, cần dựng lại)" if meta.get("video_stale") else ""} · <a href="{esc(safe_url(str(meta.get("pinned_comment", ""))))}" rel="noreferrer noopener" target="_blank">liên kết truyện</a>')
            if status in ("pending_review", "needs_review"):
                force = '<label><input type="checkbox" name="force" value="1"> Tôi đã đọc kỹ, chấp nhận độ giống cao</label> ' if status == "needs_review" else ""
                body = (f'<input type="hidden" name="id" value="{pid}"><textarea name="text" maxlength="{MAX_TEXT}" style="min-height:9rem">{esc(script)}</textarea>{force}'
                        '<button name="action" value="save">Lưu sửa</button> <button class="ok" name="action" value="approve">Duyệt</button> '
                        '<button class="danger" name="action" value="reject">Từ chối</button>')
                out.append(f'<div class="card">{head}{self._form("/packages/act", body)}</div>')
            else:
                out.append(f'<div class="card">{head}<pre style="white-space:pre-wrap">{esc(script)}</pre></div>')
        return self._page(st, "/packages", "Nháp video", "".join(out), q)

    def post_packages_act(self, st: Store, f: dict) -> Response:
        pid, act = f.get("id", ""), f.get("action", "")
        if not PKG_ID.match(pid):
            return _redirect("/packages", "Mã nháp không hợp lệ.", True)
        d = self.publish_dir / pid
        try:
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _redirect("/packages", "Không đọc được nháp.", True)
        if meta.get("status") not in ("pending_review", "needs_review"):
            return _redirect("/packages", "Nháp này đã được xử lý.", True)
        if act == "reject":
            meta["status"] = "rejected"
        elif act in ("save", "approve"):
            text = f.get("text", "").strip()
            if not text or len(text) > MAX_TEXT:
                return _redirect("/packages", f"Kịch bản phải có chữ và không quá {MAX_TEXT} ký tự.", True)
            if text != _read(d / "script.txt").strip():
                (d / "script.txt").write_text(text, encoding="utf-8")
                self._recheck(st, meta, text)
            if act == "approve":
                if meta["status"] == "needs_review" and f.get("force") != "1":
                    _write_meta(d, meta)
                    return _redirect("/packages", "Độ giống cao: tích ô xác nhận đã đọc kỹ rồi mới duyệt.", True)
                meta["status"] = "approved"
        else:
            return _redirect("/packages", "Thao tác không hợp lệ.", True)
        _write_meta(d, meta)
        return _redirect("/packages", {"reject": "Đã từ chối nháp video.", "approve": "Đã duyệt nháp video (chưa đăng gì).", "save": "Đã lưu kịch bản."}[act])

    @staticmethod
    def _recheck(st: Store, meta: dict, text: str) -> None:
        """Kịch bản vừa sửa: kiểm lại độ giống với transcript nếu còn (transcript bị xóa sau 7 ngày thì buộc người xem kỹ)."""
        v = st.get(str(meta.get("idea_key", "")).rsplit("#", 1)[0])
        if v and v.transcript:
            meta["overlap"] = round(ngram_overlap(text, v.transcript), 3)
            meta["status"] = "needs_review" if meta["overlap"] > OVERLAP_MAX else "pending_review"
        else:
            meta["status"] = "needs_review"
        if meta.get("has_video"):
            meta["video_stale"] = True        # file video cũ dựng từ kịch bản trước khi sửa: phải dựng lại

    # ------------------------------------------------------------------ video & ý tưởng
    def page_videos(self, st: Store, q: dict) -> Response:
        vids = [v for stage in Stage for v in st.by_stage(stage)]
        now = utcnow()
        vids.sort(key=lambda v: -views_per_hour(v, now))
        n, page = len(vids), max(1, _int(q.get("page"), 1))
        us = unmatched_stats(st)
        rate = f'{us["matched"] / us["ideas"]:.0%}' if us["ideas"] else "—"
        head = (f'<div class="card">{n} video · {us["ideas"]} ý tưởng · đã khớp truyện gốc {us["matched"]} (<b>{esc(rate)}</b>) · '
                f'chờ duyệt {us["open"]} · đã loại {us["dismissed"]}</div>')
        rows = []
        for v in vids[(page - 1) * PAGE: page * PAGE]:
            ideas = ""
            for i in st.ideas_of(v.key):
                m, u = st.match_of(i.key), st.unmatched_of(i.key)
                if m:
                    state = f'khớp → {esc(m.title_zh)} <span class="muted">({esc(m.method)})</span>'
                elif u and u.status == "dismissed":
                    state = f'đã loại {esc(u.note)}'
                elif u:
                    state = f'chờ duyệt: {esc(REASONS.get(u.reason, u.reason))}'
                else:
                    state = "chưa tra"
                ideas += (f'<li><b>{esc(i.title_vi or i.title_zh_guess or "(không rõ tên)")}</b> · {esc(i.genre or "?")} · tin cậy {i.confidence:.2f} · {state}'
                          f'<br><span class="muted">{esc(i.premise)}</span></li>')
            link = f'<a href="{esc(safe_url(v.url))}" rel="noreferrer noopener" target="_blank">{esc(v.title or v.url)}</a>'
            rows.append(f'<tr><td>{link}<br><span class="muted">{esc(v.channel)}</span>'
                        f'{f"<details><summary>{len(st.ideas_of(v.key))} ý tưởng</summary><ul>{ideas}</ul></details>" if ideas else ""}</td>'
                        f'<td>{v.views}</td><td>{views_per_hour(v, now):.0f}</td><td>{esc(STAGES.get(v.stage.value, v.stage.value))}</td></tr>')
        table = f'<div class="card"><table><tr><th>Video</th><th>View</th><th>View/giờ</th><th>Giai đoạn</th></tr>{"".join(rows) or "<tr><td colspan=4>Chưa quét video nào.</td></tr>"}</table></div>'
        return self._page(st, "/videos", "Video & ý tưởng", head + table + _pager("/videos", page, n), q)

    GET = {"/": page_home, "/review": page_review, "/drafts": page_drafts, "/packages": page_packages, "/videos": page_videos}
    POST = {"/review/pick": post_review_pick, "/review/manual": post_review_manual, "/review/dismiss": post_review_dismiss,
            "/drafts/act": post_drafts_act, "/packages/act": post_packages_act, "/stop": post_stop, "/resume": post_resume}


def _int(v, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


def _write_meta(d: Path, meta: dict) -> None:
    tmp = d / "meta.json.tmp"
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, d / "meta.json")


def _pager(path: str, page: int, n: int) -> str:
    pages = max(1, -(-n // PAGE))
    if pages == 1:
        return ""
    prev = f'<a href="{path}?page={page - 1}">‹ Trước</a> ' if page > 1 else ""
    nxt = f' <a href="{path}?page={page + 1}">Sau ›</a>' if page < pages else ""
    return f'<p>{prev}Trang {page}/{pages}{nxt}</p>'


# ---------------------------------------------------------------------- máy chủ
def make_server(app: App, host: str = "127.0.0.1", port: int = 8765) -> HTTPServer:
    if not is_loopback(host):
        raise ValueError("Trang quản lý chưa có đăng nhập nên chỉ được bind 127.0.0.1/localhost/::1.")

    class Handler(BaseHTTPRequestHandler):
        def _run(self, method: str) -> None:
            n = _int(self.headers.get("Content-Length"), 0)
            body = self.rfile.read(min(n, MAX_BODY + 1)) if n > 0 else b""
            r = app.handle(method, self.path, dict(self.headers), body)
            self.send_response(r.status)
            for k, v in r.headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(r.body)))
            self.end_headers()
            self.wfile.write(r.body)

        def do_GET(self):
            self._run("GET")

        def do_POST(self):
            self._run("POST")

        def log_message(self, *a):
            pass

    class Server(HTTPServer):
        address_family = __import__("socket").AF_INET6 if ":" in host else __import__("socket").AF_INET

    srv = Server((host.strip("[]"), port), Handler)
    p = srv.server_address[1]
    names = {f"127.0.0.1:{p}", f"localhost:{p}", f"[::1]:{p}"}
    app.allowed_hosts = names
    return srv


def serve(settings: Settings, host: str = "127.0.0.1", port: int = 8765) -> None:
    app = App(settings)
    srv = make_server(app, host, port)
    print(f"Trang quản lý: http://127.0.0.1:{srv.server_address[1]}  (chỉ máy này; Ctrl+C để tắt)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
