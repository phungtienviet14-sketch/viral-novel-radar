# Bàn giao radar (14/12/2026)

Đánh giá và số đo cuối: [DO-CUOI-TIM-TRUYEN-QUA-VIDEO.md](DO-CUOI-TIM-TRUYEN-QUA-VIDEO.md).

## Trạng thái

| Phần | Trạng thái |
|---|---|
| Quét YouTube (API chính thức), lọc thể loại | chạy được |
| Lấy chữ (phụ đề, faster-whisper, OCR), rút ý tưởng, khớp danh mục | chạy được; khớp tên là nút thắt |
| Tra bản dịch tiếng Việt có sẵn | chạy được, chỉ lưu link |
| Quét TikTok bằng Edge | chạy được, hay gặp captcha; theo số đo thì không đáng giữ |
| Trang quản lý `vnradar web` | chạy được |
| Cầu nối cho web Tìm qua video (`solve`, `export-solutions`) | chạy được |
| Đề xuất dịch, bình luận, video riêng | có code và hàng chờ duyệt; chưa đăng gì ra ngoài |

## Đang tự chạy trên PC

| Thứ | Làm gì |
|---|---|
| Tác vụ `TimTruyen - Giai video hang ngay` | 05:30 mỗi ngày chạy `data\tim-qua-video\hang-ngay.ps1`: quét YouTube và TikTok, lấy chữ, rút ý tưởng (chỉ luật), khớp, tra bản dịch, nạp lên web. Lượt 14/12 mất gần 3 giờ. |
| Tác vụ `TimTruyen - Cau noi tim qua video` | nhận video người đọc dán trên web và giải trên PC |
| Trang quản lý cổng 8765 | bật bằng `data\web-app\bat-trang.cmd`, chạy từ bản chụp code, không tự cập nhật |

Tắt tác vụ hằng ngày (bật lại bằng `Enable-ScheduledTask`):

```powershell
Disable-ScheduledTask -TaskName "TimTruyen - Giai video hang ngay"
```

Muốn giữ tác vụ mà chỉ bỏ TikTok: xóa dòng `@("tiktok-scan")` trong `data\tim-qua-video\hang-ngay.ps1`.

## Lệnh chạy

Cài đặt và toàn bộ lệnh ở [README](../README.md). Hay dùng nhất, chạy từ thư mục radar:

```powershell
.venv\Scripts\vnradar discover
.venv\Scripts\vnradar extract
.venv\Scripts\vnradar ideas
.venv\Scripts\vnradar match --use-llm
.venv\Scripts\vnradar translations
.venv\Scripts\vnradar review
.venv\Scripts\vnradar web
```

TikTok (xem [TIM-QUA-VIDEO.md](TIM-QUA-VIDEO.md)):

```powershell
.venv\Scripts\vnradar tiktok-resume
.venv\Scripts\vnradar tiktok-scan --wait-captcha
```

Lưu ý trên PC đang chạy: biến môi trường `DEEPSEEK_API_KEY` cũ đè lên `.env` và bị 401. Xóa biến đó trong cửa sổ
đang mở trước khi chạy lệnh có gọi DeepSeek:

```powershell
Remove-Item Env:DEEPSEEK_API_KEY
```

## Việc còn lại

Chỉ đáng làm nếu quyết định đi tiếp theo hướng thu hẹp.

1. Bỏ TikTok khỏi tác vụ hằng ngày.
2. Tác vụ hằng ngày dùng `ideas --no-use-llm`: video không có tên theo luật bị đánh dấu loại và không được thử lại bằng
   DeepSeek. `match` cũng không dùng `--use-llm` nên bỏ lỡ 2 trên 3 truyện YouTube khớp được.
3. Lọc câu Whisper tự bịa ở đoạn chỉ có nhạc (`src/vnradar/extract/transcript.py`).
4. Khớp được tên dịch không theo Hán Việt (ví dụ "Vớt Thi Nhân" là 捞尸人).
5. Danh mục mới có piaotia, ít ngôn tình và không có truyện ngắn.
6. Chưa làm: đăng trả lời qua OAuth, thử Jev thật.

## PR còn mở ở repo này

- [#11](https://github.com/phungtienviet14-sketch/viral-novel-radar/pull/11): thử nghiệm E1 đến E5 (nháp).
- [#13](https://github.com/phungtienviet14-sketch/viral-novel-radar/pull/13): Shorts, lấy tên truyện từ mô tả (nháp).
  Một phần đã làm ở các PR sau, chưa rà lại để đóng.

## Dữ liệu (không nằm trên git)

`data\vnr.db` (hàng đợi và kết quả), `data\history.db` (số liệu các đợt cũ), `data\index.piaotia.jsonl` và
`data\characters.jsonl` (danh mục), `data\tiktok-profile` (hồ sơ Edge đã đăng nhập TikTok), `.env` (khóa).
