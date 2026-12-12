# viral-novel-radar

Tìm video viral review truyện chữ → lấy phụ đề → rút **ý tưởng** (tên truyện, thể loại, tóm tắt) → tìm truyện gốc tiếng Trung → đề xuất sang `truyen-dich-viet` → soạn bình luận/trả lời/kịch bản video **riêng** (luôn qua duyệt tay).

Thiết kế: [docs/PLAN.md](docs/PLAN.md). Thiết kế tổng thể 3 hệ thống nằm ở dự án (thư mục `thiet-ke/`).

## Nguyên tắc
- **Chỉ lấy ý tưởng từ video của người khác, không đăng lại.** Video riêng dựng từ `NovelIdea`; transcript người khác không vào lời nhắc, có cổng kiểm độ giống và bị xóa sau 7 ngày.
- **Mọi thứ đăng ra ngoài mặc định chạy thử (dry-run) và chờ duyệt.** Hạn mức ngày và công tắc dừng nằm trong SQLite.
- **Không tự dịch.** Radar chỉ ghi đề xuất (`outbox` hoặc `handoff --jsonl`); web dịch đưa vào hàng chờ duyệt `/admin/proposals`, dịch do người bật tay ở `truyen-dich-viet`. Xem `docs/NOI-VOI-WEB-DICH.md`.
- **Không chi tiền:** YouTube Data API và yt-dlp miễn phí; DeepSeek chỉ khi cần (luật chạy trước).

```
src/vnradar/
  discover/  YouTube API (điểm viral = view/giờ), TikTok = dán danh sách URL
  extract/   phụ đề qua yt-dlp; không có thì ASR faster-whisper local (pip install -e .[asr])
  ideas/     transcript -> nhiều NovelIdea (luật trước, DeepSeek sau, chia đoạn)
  source/    tra truyện gốc trong danh mục JSONL (cần tên Trung)
  handoff/   ghi đề xuất (tên file = sha256 của URL nguồn)
  comment/   hàng nháp bền, duyệt tay, hạn mức ngày, dry-run, dừng khẩn cấp
  reply/     nhận câu hỏi tên truyện, soạn trả lời; YouTube đọc qua API, TikTok làm tay
  publish/   kịch bản + cổng độ giống + thư mục chờ đăng + dựng video 9:16 bằng ffmpeg và TTS piper local (cần cài piper + ffmpeg)
  store.py   SQLite: videos, ideas, matches, drafts, rate_log, account_state
```

## Chạy
```
pip install -e .[dev] && pytest
cp .env.example .env
vnradar discover | extract | ideas | match | handoff [--jsonl F] | links | queue | approve <id> | stop | resume
```
`discover` mặc định chỉ lấy video 30 ngày gần đây (`--days`), ngưỡng viral 100 view/giờ (`--min-vph`; video truyện chữ thường đạt 100–900). `ideas --max-chunks N` giới hạn số lượt gọi DeepSeek mỗi video.
`yt-dlp` cần cài riêng cho bước `extract`. Chưa có đăng trả lời qua API (cần OAuth kênh riêng của bạn).

`.env` tự nạp từ thư mục đang chạy (không commit).
