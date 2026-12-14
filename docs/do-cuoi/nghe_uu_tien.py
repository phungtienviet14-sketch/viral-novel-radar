"""Nghe lời đọc có ưu tiên cho lượt đo cuối: video huyền huyễn trước, rồi video ngắn.
Video dài không thuộc hai nhóm này đã có mẫu (đã nghe 9 cái), nên bỏ qua.
Chỉ nghe 5 phút đầu + 2 phút cuối để xong trong buổi. Chạy từ thư mục radar; --dem chỉ đếm."""
import re
import sys

from vnradar.config import load_env
from vnradar.extract import transcript as tr
from vnradar.models import Stage
from vnradar.pipeline import step_extract
from vnradar.store import Store

HEAD_MINUTES, SHORT_SECONDS = 5, 10 * 60
tr.TAIL_ASR_MINUTES = 2

FANTASY = re.compile(r"tiên hiệp|tienhiep|huyền huyễn|huyenhuyen|tu tiên|tutien|xuyên không|xuyenkhong|"
                     r"hệ thống|mạt thế|tông|đại đế|công pháp|phương lâm", re.I)


class Only:
    def __init__(self, store, keys):
        self.store, self.keys = store, keys

    def by_stage(self, stage):
        return [v for v in self.store.by_stage(stage) if v.key in self.keys]

    def save(self, v):
        self.store.save(v)
        print(f"  xong {v.key} ({len(v.transcript or '')} ky tu)", flush=True)


def asr(url):
    return tr.asr_extractor(url, transcribe=lambda p: tr._faster_whisper_transcribe(p, HEAD_MINUTES))


def main():
    load_env()
    store = Store("data/vnr.db")
    todo = [v for v in store.by_stage(Stage.DISCOVERED) if v.platform == "tiktok" and not v.transcript]
    fantasy = {v.key for v in todo if FANTASY.search(f"{v.title} {v.description}")}
    short = {v.key for v in todo if v.key not in fantasy and (v.duration or 0) <= SHORT_SECONDS}
    secs = {v.key: v.duration or 0 for v in todo}
    print(f"cho nghe: {len(todo)} | huyen huyen: {len(fantasy)} | ngan: {len(short)} | "
          f"phut can nghe toi da: {sum(min(secs[k], 420) for k in fantasy | short) // 60}", flush=True)
    if "--dem" in sys.argv:
        return
    for name, keys in (("huyen huyen", fantasy), ("ngan", short)):
        print("--- nhom", name, flush=True)
        step_extract(Only(store, keys), [asr])
    print("HET", flush=True)


if __name__ == "__main__":
    main()
