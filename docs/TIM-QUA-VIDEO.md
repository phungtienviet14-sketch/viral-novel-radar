# Radar giải video cho web Tìm qua video

Thiết kế chung nằm ở `docs/TIM-TRUYEN-QUA-VIDEO.md` của repo web (tim-truyen), mục 5 và 12. Tài liệu này chỉ nói phần radar: hai lệnh R1 và R2.

## `vnradar solve <link> --json` (R1)

Giải một video người đọc vừa dán. Cầu nối của web (`python -m app.lookup.bridge run`) gọi lệnh này, thêm link vào cuối, và đọc đúng một dòng JSON ở stdout.

Thứ tự, rẻ trước:

1. Video đã có trong kho và đã giải: trả kết quả ngay, không mở video.
2. Đọc tiêu đề, mô tả, kênh, lượt xem bằng yt-dlp (không tốn quota YouTube). Phim, hoạt hình, truyện tranh bị loại ngay (`not_novel`).
3. Mô tả có nhãn "Tên truyện:", "Tác phẩm:", "Tác giả:": khớp danh mục bằng tên đó. Đủ chắc thì trả luôn, khỏi lấy chữ video.
4. Chưa chắc: lấy phụ đề, không có thì nghe (faster-whisper), không có lời thì đọc chữ trên hình; rút tên truyện, tác giả, tên nhân vật; khớp Hán Việt ngược với danh mục và kho tên nhân vật.
5. `--links`: tra link bản dịch trên các trang dịch đã biết (chậm, theo robots.txt).

Cầu nối chạy lệnh từ thư mục của web, nên đặt biến `VNR_HOME` là thư mục radar: lệnh sẽ chuyển về đó trước khi đọc `.env` và `data/`.

Mã thoát: 0 là có kết quả (kể cả `not_found`); 2 là link không phải video YouTube/TikTok; 3 là chạm hạn mức gọi DeepSeek trong ngày. Lỗi chỉ in ra stderr, stdout để trống.

`--llm` cho DeepSeek rút tên từ lời đọc và chọn trong tối đa 5 ứng viên. Lệnh này tốn tiền nên mặc định tắt; chỉ bật khi chủ hệ thống đồng ý.

## `vnradar export-solutions` (R2)

Xuất mọi video đã giải trước thành JSONL cho `python -m app.lookup.bridge import <file>`. Không gọi mạng, không tốn tiền.

- Mặc định chỉ xuất video có kết quả mới hoặc khác lần xuất trước. Dấu vân từng dòng lưu ở bảng `exported` của `vnr.db`, đánh dấu sau khi file đã ghi xong. Lượt xem thay đổi không tính là đổi.
- `--all`: xuất lại tất cả (khi web cần nạp lại từ đầu).
- `--since 2026-12-01`: chỉ video lấy chữ (hoặc đăng) từ ngày đó.

## Ba mức kết quả

| Mức | Khi nào |
| --- | --- |
| `solved` | Người duyệt đã xác nhận (`resolve`, `alias`); hoặc điểm từ 0,9 và có ít nhất hai loại chứng cứ: tên truyện khớp, trùng tác giả, trùng tên nhân vật |
| `candidates` | Điểm 0,6 đến 0,9, hoặc chỉ có một loại chứng cứ, hoặc video nhắc nhiều truyện. Độ tin tối đa 0,89 |
| `not_found` | Không nghe thấy tên, truyện không có trong danh mục, hoặc điểm dưới 0,6 |
| `not_novel` | Phim, hoạt hình, truyện tranh, hoặc người duyệt đã loại |

Tên Trung do LLM tự đoán (khớp kiểu `name`) không bao giờ tự thành `solved`. Khớp cũ chưa ghi chứng cứ được tính lại từ danh mục; không có danh mục thì xếp `candidates`.

## Link bản dịch

Lấy từ kết quả `vnradar translations` đã lưu. Bỏ link "độ tin thấp" (trùng tên, khác tác giả) và link không phải https. Xếp theo mục 6.4 bên web với những gì radar biết: độ đủ chương so với truyện gốc trước, rồi đủ bộ, rồi độ tin. Cờ bản quyền, kiểm link sống và bật/tắt trang do web làm; link ở trang chưa duyệt không hiện cho người đọc.

## Quét TikTok bằng Edge (`vnradar tiktok-*`)

TikTok không có API công khai để tìm video của người khác (Research API chỉ cho viện nghiên cứu được duyệt, Display API làm cho video của người đã cấp quyền). Radar đọc TikTok bằng Edge trên máy này, dùng một hồ sơ riêng trong `data/tiktok-profile`.

```powershell
.venv\Scripts\pip install -e ".[tiktok]"     # thêm Playwright, không tải trình duyệt
.venv\Scripts\vnradar tiktok-login           # tự đăng nhập trong cửa sổ mở ra, rồi đóng cửa sổ
.venv\Scripts\vnradar tiktok-scan            # một lượt quét
.venv\Scripts\vnradar tiktok-scan --wait-captcha   # ngồi máy: gặp captcha thì chờ bạn giải rồi quét tiếp
```

Kênh theo dõi và từ khóa sửa ở trang quản lý, mục TikTok (hoặc `vnradar tiktok-channels @ten`). Video lấy được vào `vnr.db` cùng hàng đợi với YouTube và qua cùng bộ lọc thể loại, sau đó `extract`, `ideas`, `match`, `export-solutions` xử lý như thường.

Giới hạn cố định: chỉ mở trang tìm kiếm, hashtag, trang kênh và cuộn; mỗi lượt mở mọi kênh và từ khóa một lần, không có hạn mức theo ngày; nghỉ ngẫu nhiên 30 đến 90 giây giữa hai trang; kênh theo dõi chỉ lấy video đăng trong 30 ngày, video tìm được phải đạt 100 lượt xem mỗi giờ. Gặp captcha, cảnh báo, mã 403/429 hoặc bị đưa về trang đăng nhập, hoặc 2 trang liền không đọc được video nào, thì dừng và đứng yên tới khi bạn bấm "Cho quét lại" (hoặc `vnradar tiktok-resume`).

Rủi ro, cần biết trước:

- Đọc tự động trái điều khoản của TikTok: tài khoản có thể bị hạn chế hoặc khóa. Nên dùng tài khoản phụ.
- Radar không che việc trình duyệt đang được điều khiển tự động (`navigator.webdriver` là true), nên TikTok có thể đòi captcha ngay từ lượt đầu. Khi đó radar dừng, không giải và không tìm cách lách.
- TikTok đổi giao diện hoặc dữ liệu thì lượt quét báo "không đọc được video nào" và cần sửa mã.
