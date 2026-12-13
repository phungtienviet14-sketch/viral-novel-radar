"""Mảnh HTML dùng chung cho trang quản lý. Không có JavaScript (CSP `default-src 'none'`): lọc và tìm kiếm là
form GET, mở chi tiết là <details>. Mọi chuỗi dữ liệu đi qua `esc()`, mọi URL qua `safe_url()`."""
from __future__ import annotations
import html
import re
from datetime import datetime
from urllib.parse import urlencode

PAGE = 50

CSS = """:root{--bg:#f4f4f6;--card:#fff;--ink:#1c1c1f;--muted:#66666e;--line:#e6e6ea;--soft:#ededf1;--accent:#2450c8;
--good:#1a7f37;--bad:#b00020;--warn:#9a5b00}
@media (prefers-color-scheme:dark){:root{--bg:#131316;--card:#1d1d22;--ink:#ececf0;--muted:#9a9aa6;--line:#303038;--soft:#2a2a31;
--accent:#8fb0ff;--good:#5fd07f;--bad:#ff6b7f;--warn:#f0b04a}}
*{box-sizing:border-box}body{font:14px/1.5 system-ui,"Segoe UI",sans-serif;margin:0;background:var(--bg);color:var(--ink)}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
header{background:#1d1d1f;color:#fff;padding:.55rem 1.2rem;display:flex;gap:.2rem .9rem;align-items:center;flex-wrap:wrap}
header a{color:#c4ceff;padding:.15rem 0}header a.on{color:#fff;font-weight:700;border-bottom:2px solid #8fb0ff}
header form{margin-left:auto}main{max-width:1320px;margin:1rem auto;padding:0 1rem}
h1{font-size:1.4rem;margin:.4rem 0 .8rem}h2{font-size:1.05rem;margin:.1rem 0 .6rem}h3{font-size:1rem;margin:.1rem 0 .4rem}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:.85rem 1rem;margin:.8rem 0;overflow-x:auto}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(175px,1fr));gap:.7rem;margin:.6rem 0}
.tile{display:block;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:.7rem .9rem;color:var(--ink)}
.tile b{display:block;font-size:1.7rem;line-height:1.2;font-variant-numeric:tabular-nums}.tile span{display:block;font-weight:600}
.tile small{color:var(--muted)}a.tile:hover{border-color:var(--accent);text-decoration:none}
.banner{background:#b00020;color:#fff;padding:.5rem 1.2rem}.msg{background:#e6f4ea;color:#10301a;border:1px solid #9ad0a8;padding:.5rem 1rem;border-radius:6px}
.err{background:#fdecea;border-color:#f0a8a0;color:#40100c}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:.35rem .55rem;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:12px;color:var(--muted);font-weight:600;white-space:nowrap}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
textarea{width:100%;min-height:5rem}input[type=text],input[type=search]{width:100%}
input,select,textarea{font:inherit;color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:6px;padding:.3rem .5rem}
button{cursor:pointer;font:inherit;padding:.3rem .8rem;border-radius:6px;border:1px solid var(--line);background:var(--soft);color:var(--ink)}
.danger{background:#b00020;color:#fff;border-color:#b00020}.ok{background:#1a7f37;color:#fff;border-color:#1a7f37}
.muted{color:var(--muted);font-size:12.5px}.tag{display:inline-block;padding:0 7px;border-radius:9px;background:var(--soft);font-size:12px;white-space:nowrap}
.good{color:var(--good)}.bad{color:var(--bad)}.warn{color:var(--warn)}
.filters{display:flex;flex-wrap:wrap;gap:.5rem;align-items:end}.filters label{font-size:12px;color:var(--muted);display:flex;flex-direction:column}
.filters label.grow{flex:1;min-width:200px}
.tabs{display:flex;flex-wrap:wrap;gap:.35rem;margin:.6rem 0}.tabs a,.tabs b{padding:.2rem .7rem;border-radius:14px;border:1px solid var(--line);background:var(--card)}
.tabs b{background:var(--accent);border-color:var(--accent);color:var(--card)}
.bar{height:9px;background:var(--soft);border-radius:5px;overflow:hidden;min-width:60px}.bar i{display:block;height:100%;background:var(--good)}.bar i.hi{background:var(--bad)}
details summary{cursor:pointer;color:var(--muted);font-size:12.5px}details ul{margin:.3rem 0;padding-left:1.1rem}pre{white-space:pre-wrap}"""


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def safe_url(u: str) -> str:
    """Chỉ cho http(s) làm href; mọi thứ khác (javascript:, data:...) thành '#'."""
    u = str(u or "").strip()
    return u if re.match(r"^https?://[^\s\"'<>]+$", u) else "#"


def link(url: str, text: str) -> str:
    """Link ra ngoài; URL không an toàn thì chỉ còn chữ."""
    u = safe_url(url)
    if u == "#":
        return esc(text)
    return f'<a href="{esc(u)}" rel="noreferrer noopener" target="_blank">{esc(text)}</a>'


def num(n) -> str:
    return f"{int(n or 0):,}".replace(",", ".")


def day(d: datetime | None) -> str:
    return d.strftime("%d/%m/%Y") if d else ""


def tag(text: str, cls: str = "") -> str:
    return f'<span class="tag {cls}">{esc(text)}</span>' if text else ""


def tile(value, label: str, hint: str = "", href: str = "") -> str:
    inner = f"<b>{esc(value)}</b><span>{esc(label)}</span><small>{esc(hint)}</small>"
    return f'<a class="tile" href="{esc(href)}">{inner}</a>' if href else f'<div class="tile">{inner}</div>'


def card(body: str, title: str = "") -> str:
    head = f"<h2>{esc(title)}</h2>" if title else ""
    return f'<div class="card">{head}{body}</div>'


def table(heads: list[str], rows: list[str], empty: str) -> str:
    """`heads`: chữ tiêu đề; thêm dấu `#` ở đầu cho cột số (canh phải). `rows`: các chuỗi `<tr>…</tr>` đã escape."""
    th = "".join(f'<th class="n">{esc(h[1:])}</th>' if h.startswith("#") else f"<th>{esc(h)}</th>" for h in heads)
    body = "".join(rows) or f'<tr><td colspan="{len(heads)}" class="muted">{esc(empty)}</td></tr>'
    return f"<table><tr>{th}</tr>{body}</table>"


def query(path: str, params: dict) -> str:
    """Đường dẫn kèm tham số khác rỗng, đã mã hóa (dùng trong href: nhớ esc)."""
    kept = {k: v for k, v in params.items() if v not in ("", None)}
    return f"{path}?{urlencode(kept)}" if kept else path


def tabs(path: str, params: dict, name: str, options: list[tuple[str, str, int]]) -> str:
    """Dãy nút lọc theo một tham số; options = [(giá trị, nhãn, số lượng)]."""
    cur = params.get(name, "")
    out = [f"<b>{esc(label)} ({n})</b>" if value == cur else
           f'<a href="{esc(query(path, {**params, name: value, "page": ""}))}">{esc(label)} ({n})</a>'
           for value, label, n in options]
    return f'<div class="tabs">{"".join(out)}</div>'


def select(name: str, label: str, options: list[tuple[str, str]], current: str) -> str:
    opts = "".join(f'<option value="{esc(v)}"{" selected" if v == current else ""}>{esc(t)}</option>' for v, t in options)
    return f'<label>{esc(label)}<select name="{esc(name)}">{opts}</select></label>'


def filters(path: str, q: str, selects: str) -> str:
    return (f'<form class="card filters" method="get" action="{esc(path)}">'
            f'<label class="grow">Tìm (gõ không dấu cũng được)<input type="search" name="q" value="{esc(q)}" maxlength="100"></label>'
            f'{selects}<button>Lọc</button> <a href="{esc(path)}">Bỏ lọc</a></form>')


def paginate(items: list, params: dict, path: str, size: int = PAGE) -> tuple[list, str]:
    try:
        page = max(1, int(params.get("page") or 1))
    except ValueError:
        page = 1
    pages = max(1, -(-len(items) // size))
    page = min(page, pages)
    shown = items[(page - 1) * size: page * size]
    if pages == 1:
        return shown, ""
    prev = f'<a href="{esc(query(path, {**params, "page": page - 1}))}">‹ Trước</a> ' if page > 1 else ""
    nxt = f' <a href="{esc(query(path, {**params, "page": page + 1}))}">Sau ›</a>' if page < pages else ""
    return shown, f"<p>{prev}Trang {page}/{pages}{nxt}</p>"
