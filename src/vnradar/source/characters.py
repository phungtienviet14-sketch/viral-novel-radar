"""Kho tên nhân vật: tên nhân vật chính (chữ Hán) của từng truyện, để khớp lời đọc "Lâm Phong..." trong video review.

Chạy TAY một lần (`vnradar characters`), tốn tiền DeepSeek thật nên có ba lớp chặn:
- Trần chi tiêu cứng (`--max-cost-usd`), cộng dồn qua mọi lần chạy trong một sổ chi (file JSON). Trước MỖI lượt gọi tính
  chi phí xấu nhất của lượt đó (mọi ký tự là một token input không trúng cache, output dùng hết max_tokens); nếu cộng vào
  sổ mà vượt trần thì dừng, không gọi. Sau lượt gọi ghi chi phí thật theo `usage` DeepSeek trả về.
- Mặc định chỉ chạy giờ thấp điểm (giá rẻ một nửa); bước sang giờ cao điểm giữa chừng thì dừng.
- Truyện xếp theo độ viral (tổng lượt xem các video radar đã khớp vào truyện) rồi tới truyện có trong thư viện web dịch:
  hết tiền giữa chừng thì phần quan trọng đã xong.

Chống bịa tên:
- Truyện có đoạn chương đầu (file `--text`): chỉ giữ tên THẬT SỰ có trong đoạn văn (basis "text").
- Truyện không có chương: hỏi hai lần độc lập, chỉ giữ tên cả hai lần cùng đưa ra (basis "knowledge"), hoặc tên có trong
  giới thiệu (basis "blurb"). Model được dặn trả rỗng khi không biết truyện.
Tên nhân vật chỉ là điểm cộng khi khớp: `decide` vẫn đòi tên truyện và tác giả, nên một tên sai không tự chốt được truyện.
"""
from __future__ import annotations
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

from .hanviet import Row

# Bảng giá deepseek-flash, USD cho 1 triệu token, giờ thấp điểm (trang giá chính thức, đọc 13/12/2026).
# Giờ cao điểm gấp đôi. Truyền giá khác bằng tham số dòng lệnh nếu DeepSeek đổi giá.
PRICE_IN_MISS = 0.15
PRICE_IN_HIT = 0.003
PRICE_OUT = 0.6
PEAK_MULTIPLIER = 2.0

MAX_NAMES = 8
_NAME = re.compile(r"^[一-鿿㐀-䶿]{2,4}$|^[一-鿿㐀-䶿]{1,6}[·•][一-鿿㐀-䶿]{1,6}$")
_ROLES = {"main", "female_lead", "rival", "other"}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def is_peak(now: datetime) -> bool:
    """Cao điểm: thứ Hai đến thứ Sáu, 01:00-04:00 và 06:00-10:00 UTC. Cuối tuần cả ngày thấp điểm."""
    now = now.astimezone(timezone.utc) if now.tzinfo else now
    return now.weekday() < 5 and (1 <= now.hour < 4 or 6 <= now.hour < 10)


@dataclass(frozen=True)
class Prices:
    in_miss: float = PRICE_IN_MISS
    in_hit: float = PRICE_IN_HIT
    out: float = PRICE_OUT
    peak_multiplier: float = PEAK_MULTIPLIER

    def factor(self, peak: bool) -> float:
        return self.peak_multiplier if peak else 1.0

    def cost(self, usage: dict, peak: bool) -> float:
        """Tiền thật của một lượt theo khối `usage`. Token suy nghĩ (nếu có) đã nằm trong completion_tokens."""
        details = usage.get("prompt_tokens_details") or {}
        prompt = int(usage.get("prompt_tokens") or 0)
        hit = int(details.get("prompt_cache_hit_tokens", usage.get("prompt_cache_hit_tokens", 0)) or 0)
        miss = details.get("prompt_cache_miss_tokens", usage.get("prompt_cache_miss_tokens"))
        miss = int(miss) if miss is not None else max(prompt - hit, 0)
        out = int(usage.get("completion_tokens") or 0)
        return (hit * self.in_hit + miss * self.in_miss + out * self.out) / 1e6 * self.factor(peak)

    def worst(self, prompt_chars: int, max_tokens: int, peak: bool) -> float:
        """Trần trên của một lượt: coi mỗi ký tự là một token (chữ Hán thường ít hơn), output dùng hết max_tokens."""
        return (prompt_chars * self.in_miss + max_tokens * self.out) / 1e6 * self.factor(peak)


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Ledger:
    """Sổ chi cộng dồn qua mọi lần chạy. Ghi xuống đĩa sau mỗi lượt gọi để tắt máy giữa chừng không mất số."""
    path: Path
    cap_usd: float
    spent_usd: float = 0.0
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    runs: list[dict] = field(default_factory=list)

    @classmethod
    def open(cls, path: Path, cap_usd: float) -> "Ledger":
        d = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        return cls(path, cap_usd, float(d.get("spent_usd", 0.0)), int(d.get("calls", 0)),
                   int(d.get("input_tokens", 0)), int(d.get("output_tokens", 0)), list(d.get("runs", [])))

    def check(self, worst_usd: float) -> None:
        if self.spent_usd + worst_usd > self.cap_usd:
            raise BudgetExceeded(f"đã chi {self.spent_usd:.4f} USD; lượt tiếp có thể tới {worst_usd:.4f} USD, "
                                 f"vượt trần {self.cap_usd:.2f} USD")

    def add(self, usage: dict, cost: float) -> None:
        self.spent_usd += cost
        self.calls += 1
        self.input_tokens += int(usage.get("prompt_tokens") or 0)
        self.output_tokens += int(usage.get("completion_tokens") or 0)
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"spent_usd": round(self.spent_usd, 6), "calls": self.calls,
                                   "input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                                   "runs": self.runs[-50:]}, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)


# ---------- tên ----------

def clean_names(raw, text: str | None = None) -> list[tuple[str, str]]:
    """Lọc danh sách [{"name","role"}] model trả về: đúng dạng tên Hán, bỏ trùng, tối đa 8. Có `text` thì tên phải nằm
    trong đoạn văn đó."""
    out, seen = [], set()
    if not isinstance(raw, list):
        return out
    for item in raw:
        name, role = (item.get("name"), item.get("role")) if isinstance(item, dict) else (item, "other")
        if not isinstance(name, str):
            continue
        name = name.strip()
        if not _NAME.match(name) or name in seen or (text is not None and name not in text):
            continue
        seen.add(name)
        out.append((name, role if role in _ROLES else "other"))
        if len(out) >= MAX_NAMES:
            break
    return out


TEXT_PROMPT = (
    "Đây là phần đầu truyện Trung Quốc 《{title}》 của {author}. Liệt kê tên riêng các nhân vật (người) xuất hiện trong đoạn "
    "văn, nhân vật chính trước. Chép đúng chữ Hán như trong đoạn văn, KHÔNG dịch, KHÔNG thêm tên không có trong đoạn. "
    "Không lấy biệt danh chung chung (师父, 少爷...), tên môn phái, địa danh. Tối đa 8 tên. "
    'Trả JSON {{"characters": [{{"name": "...", "role": "main|female_lead|rival|other"}}]}}.\n\n{text}'
)

KNOW_PROMPT = (
    "Với mỗi truyện mạng Trung Quốc dưới đây (tên gốc, tác giả, giới thiệu), cho biết tên nhân vật chính bằng chữ Hán. "
    "CHỈ trả lời khi bạn thật sự biết truyện này; không chắc thì để danh sách rỗng. Không đoán, không suy từ tên truyện. "
    "Tối đa 6 tên mỗi truyện, nhân vật chính trước. "
    'Trả JSON {{"works": [{{"n": <số thứ tự>, "characters": [{{"name": "...", "role": "main|female_lead|rival|other"}}]}}]}}.'
    "\n\n{items}"
)


@dataclass
class WorkResult:
    url: str
    title_zh: str
    author: str
    characters: list[dict]
    basis: str          # text | knowledge


def ask_text(row: Row, text: str, call: Callable[[str], dict | None]) -> WorkResult:
    got = call(TEXT_PROMPT.format(title=row.title_zh, author=row.author or "?", text=text))
    names = clean_names((got or {}).get("characters"), text=text)
    return WorkResult(row.url, row.title_zh, row.author, [{"name": n, "role": r, "basis": "text"} for n, r in names],
                      "text")


def _batch_answer(got: dict | None, size: int) -> dict[int, list[tuple[str, str]]]:
    out: dict[int, list[tuple[str, str]]] = {}
    works = (got or {}).get("works")
    if not isinstance(works, list):
        return out
    for w in works:
        if isinstance(w, dict) and isinstance(w.get("n"), int) and 1 <= w["n"] <= size:
            out[w["n"]] = clean_names(w.get("characters"))
    return out


def ask_knowledge(rows: list[Row], call: Callable[[str], dict | None], votes: int = 2) -> list[WorkResult]:
    """Hỏi `votes` lần (mỗi lần một lượt gọi riêng), chỉ giữ tên mọi lần đều đưa ra; tên có trong giới thiệu thì giữ luôn."""
    items = "\n".join(f"{k}. 《{r.title_zh}》 — {r.author or '?'} — {r.blurb[:160]}" for k, r in enumerate(rows, 1))
    answers = [_batch_answer(call(KNOW_PROMPT.format(items=items)), len(rows)) for _ in range(max(votes, 1))]
    results = []
    for k, r in enumerate(rows, 1):
        lists = [a.get(k, []) for a in answers]
        roles = dict(lists[0]) if lists else {}
        agreed = set(roles)
        for other in lists[1:]:
            agreed &= {n for n, _ in other}
        chars = []
        for n, role in (lists[0] if lists else []):
            if n in agreed:
                chars.append({"name": n, "role": role, "basis": "knowledge"})
            elif r.blurb and n in r.blurb:
                chars.append({"name": n, "role": role, "basis": "blurb"})
        results.append(WorkResult(r.url, r.title_zh, r.author, chars, "knowledge"))
    return results


# ---------- thứ tự ưu tiên, đọc/ghi ----------

def priority(rows: Iterable[Row], viral_views: dict[str, int]) -> list[Row]:
    """Viral nhất trước (tổng lượt xem video radar đã khớp), rồi truyện có trong thư viện web dịch (nhiều chương dịch
    trước), rồi phần còn lại theo thứ tự danh mục."""
    rows = list(rows)
    order = {r.url: i for i, r in enumerate(rows)}
    return sorted(rows, key=lambda r: (-viral_views.get(r.url, 0), 0 if r.novel_id else 1,
                                       -r.translated_chapters, order[r.url]))


def load_texts(path: Path | None) -> dict[str, str]:
    """File JSONL {"url": ..., "text": "phần đầu truyện"} (xuất từ web dịch, xem docs). Không có file thì rỗng."""
    if path is None or not path.exists():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            if isinstance(d.get("url"), str) and isinstance(d.get("text"), str) and d["text"].strip():
                out[d["url"]] = d["text"]
    return out


def done_urls(path: Path) -> set[str]:
    if not path.exists():
        return set()
    return {json.loads(line)["url"] for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}


def append_results(path: Path, results: Iterable[WorkResult], model: str, now: datetime) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for w in results:
            f.write(json.dumps({"url": w.url, "title_zh": w.title_zh, "author": w.author, "characters": w.characters,
                                "basis": w.basis, "model": model, "at": now.isoformat(timespec="seconds")},
                               ensure_ascii=False) + "\n")


def load_catalog(path: Path) -> dict[str, list[dict]]:
    """url -> danh sách tên (dòng sau cùng của một url thắng: chạy lại thì cập nhật)."""
    out: dict[str, list[dict]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                out[d["url"]] = [c for c in d.get("characters", []) if isinstance(c, dict) and c.get("name")]
    return out


def attach(rows: list[Row], path: Path) -> list[Row]:
    cat = load_catalog(path)
    return [r._replace(characters=" ".join(c["name"] for c in cat[r.url])) if cat.get(r.url) else r for r in rows]


# ---------- vòng chạy ----------

@dataclass
class RunReport:
    works: int = 0
    with_names: int = 0
    calls: int = 0
    spent_usd: float = 0.0
    stopped: str = ""          # "" | budget | peak | limit
    per_work: list[tuple[str, float]] = field(default_factory=list)


def run(rows: list[Row], *, texts: dict[str, str], llm_call: Callable[[str], tuple[str, dict]], ledger: Ledger,
        out: Path, prices: Prices, max_tokens: int, now: Callable[[], datetime], allow_peak: bool = False,
        limit: int = 0, batch: int = 10, votes: int = 2, excerpt_chars: int = 4000, model: str = "",
        progress: Callable[[RunReport], None] | None = None) -> RunReport:
    """Làm lần lượt theo thứ tự `rows` (đã xếp ưu tiên), bỏ truyện đã có trong `out`. Dừng khi chạm trần, sang giờ cao
    điểm (trừ khi allow_peak), hoặc đủ `limit` truyện. Mỗi lượt gọi xong là ghi sổ chi và ghi kết quả."""
    rep = RunReport()
    started = now()
    done = done_urls(out)
    todo = [r for r in rows if r.url not in done]
    if limit:
        todo = todo[:limit]

    def call(prompt: str) -> dict | None:
        peak = is_peak(now())
        if peak and not allow_peak:
            raise _Stop("peak")
        ledger.check(prices.worst(len(prompt), max_tokens, peak))
        content, usage = llm_call(prompt)
        cost = prices.cost(usage, peak)
        ledger.add(usage, cost)
        rep.calls += 1
        rep.spent_usd += cost
        try:
            got = json.loads(content)
        except (json.JSONDecodeError, TypeError):
            return None
        return got if isinstance(got, dict) else None

    def record(results: list[WorkResult], cost: float) -> None:
        append_results(out, results, model, now())
        rep.works += len(results)
        rep.with_names += sum(bool(w.characters) for w in results)
        rep.per_work += [(w.title_zh, cost / len(results)) for w in results]
        if progress:
            progress(rep)

    try:
        i = 0
        while i < len(todo):
            row = todo[i]
            before = rep.spent_usd
            if row.url in texts:
                record([ask_text(row, texts[row.url][:excerpt_chars], call)], rep.spent_usd - before)
                i += 1
                continue
            group = []
            while i < len(todo) and len(group) < batch and todo[i].url not in texts:
                group.append(todo[i])
                i += 1
            record(ask_knowledge(group, call, votes), rep.spent_usd - before)
    except BudgetExceeded:
        rep.stopped = "budget"
    except _Stop as e:
        rep.stopped = str(e)
    if not rep.stopped and limit and len(todo) == limit:
        rep.stopped = "limit"
    ledger.runs.append({"at": started.isoformat(timespec="seconds"), "works": rep.works, "calls": rep.calls,
                        "spent_usd": round(rep.spent_usd, 6), "stopped": rep.stopped})
    ledger.save()
    return rep


class _Stop(RuntimeError):
    pass


def viral_views(store) -> dict[str, int]:
    """Tổng lượt xem của các video radar đã khớp được vào từng truyện gốc (theo URL nguồn)."""
    out: dict[str, int] = {}
    rows = store.db.execute(
        "SELECT m.data AS m, v.data AS v FROM matches m JOIN ideas i ON i.key = m.idea_key "
        "JOIN videos v ON v.key = i.video_key").fetchall()
    for r in rows:
        url = json.loads(r["m"]).get("source_url")
        if url:
            out[url] = out.get(url, 0) + int(json.loads(r["v"]).get("views") or 0)
    return out
