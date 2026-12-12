# viral-novel-radar

Tìm video viral review truyện chữ → trích text → rút ý tưởng/tên truyện → tìm truyện gốc tiếng Trung → đề xuất sang `truyen-dich-viet` → soạn bình luận (duyệt tay).

Xem [docs/PLAN.md](docs/PLAN.md) (kế hoạch, chi phí, rủi ro).

```
src/vnradar/
  discover/  tìm video viral (YouTube API)
  extract/   phụ đề → ASR → OCR
  ideas/     transcript → NovelIdea (LLM tiêm vào)
  source/    tra truyện gốc Trung
  handoff/   ghi đề xuất cho truyen-dich-viet (không tự dịch)
  comment/   hàng đợi duyệt tay + giới hạn ngày + dry-run
```
Chạy: `pip install -e .[dev] && pytest`. Copy `.env.example` → `.env`.
Trạng thái: khung chạy được, test pass; các extractor yt-dlp/Whisper/OCR còn TODO.
