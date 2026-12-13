# Kế hoạch & chi phí (ưu tiên rẻ nhất)

Pipeline: discover → trích text → trích ý tưởng → tìm truyện gốc Trung → đề xuất sang truyen-dich-viet → bình luận (duyệt tay).

| Bước | Phương án rẻ nhất | Chi phí |
| --- | --- | --- |
| Discover | YouTube Data API v3 (free 10.000 quota/ngày, ~100 lượt search/ngày). TikTok: yt-dlp lấy metadata, không có API miễn phí chính thức | 0đ |
| Trích text | 1) phụ đề có sẵn (yt-dlp --write-auto-subs, không tải video) 2) faster-whisper chạy local trên PC ở nhà 3) OCR (tesseract) chỉ khi video toàn chữ trên hình | 0đ (điện PC) |
| Trích ý tưởng | Regex/từ khóa lấy tên truyện trước; chỉ gọi DeepSeek cho transcript còn lại (~1-2k token/video, ước ~0,001 USD/video, 100 video ≈ 0,1 USD) | ≈0đ |
| Tìm truyện gốc | Tra tên qua chỉ mục piaotia/nguồn đã có trong truyen-dich-viet (DB sẵn, fuzzy match) | 0đ |
| Đề xuất dịch | Ghi file đề xuất; KHÔNG tự dịch. Chi phí dịch do bạn bật tay | theo chương dịch |
| Bình luận / trả lời | Hàng nháp lưu SQLite, duyệt tay, dry-run mặc định, tối đa 5/ngày (đếm từ bảng). YouTube: đọc bằng API, đăng bán tự động; TikTok: làm tay | 0đ |
| Video riêng | Kịch bản DeepSeek từ NovelIdea (không từ transcript), cổng kiểm độ giống, thư mục chờ đăng kéo thả vào YouTube Studio | ≈0đ |
| Hạ tầng | SQLite + chạy trên PC ở nhà hoặc GitHub Actions cron (free tier) | 0đ |

Tổng ước tính: ~0-3 USD/tháng, chủ yếu là LLM.

## Rủi ro bình luận tự động
Tự động đăng bình luận kèm link vào video người khác trái điều khoản YouTube/TikTok (spam), dễ bị xoá bình luận, khoá kênh/ tài khoản, và API chính thức không cho đăng hàng loạt. Thiết kế: chỉ tạo bản nháp, người duyệt đăng thủ công hoặc duyệt từng cái, giới hạn tần suất, nội dung có giá trị (không chỉ link). Khuyến nghị: đăng bằng kênh riêng của bạn, ít và chất lượng.

## Trạng thái
Đã làm (có test giả lập): quét YouTube theo view/giờ, URL TikTok dán tay, phụ đề yt-dlp, ý tưởng (luật + DeepSeek, nhiều truyện/video), tra truyện gốc, đề xuất ổn định, hàng nháp bền, nhận câu hỏi tên truyện, kịch bản + kiểm độ giống.
Đã thêm và chạy thật trên máy: ASR faster-whisper local, OCR Tesseract cho video chữ trên hình, lệnh `vnradar video` dựng video 9:16 với giọng VieNeu hoặc piper.
Đã thêm (12/2026): chạy thử với khóa thật (số liệu trong TIM-TRUYEN-GOC.md), lọc phim/truyện tranh lúc quét, chỉ mục tên truyện piaotia (`vnradar index-source`).
Chưa làm: đăng trả lời qua OAuth, Jev (chưa ai thử thật).
