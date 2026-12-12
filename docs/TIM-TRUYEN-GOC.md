# Tìm truyện gốc tiếng Trung từ tên truyện Việt

Vấn đề: tên Trung do DeepSeek đoán hay sai (dịch ngược tên Việt, lẫn truyện Hàn). Hướng đi: **không để LLM sinh tên**;
chỉ khớp với truyện CÓ THẬT trong danh mục nguồn, và cho LLM CHỌN trong vài ứng viên khi cần.

## Phương án, xếp theo độ tin cậy / chi phí

| # | Cách | Tin cậy | Chi phí | Chặn bởi? | Trạng thái |
| - | --- | --- | --- | --- | --- |
| 1 | **Hán Việt ngược trên danh mục thật**: đọc từng chữ của tên Trung trong danh mục sang Hán Việt (Unihan `kVietnamese`) rồi so với tên Việt bằng LCS | Cao với tên "convert" (âm Hán Việt); bằng 0 với tên dịch nghĩa | 0đ, ngoại tuyến | Không | **Đã làm** (`source/hanviet.py`) |
| 2 | Thêm tên tác giả (Hán Việt) làm điểm cộng, tách hai bản trùng tên | Cao khi video nhắc tác giả | 0đ | Không | **Đã làm**; cần danh mục có cột `author` |
| 3 | LLM chỉ **chọn** trong ≤5 ứng viên (kèm tóm tắt), được phép trả null | Trung bình; chặn bịa vì chỉ chọn số thứ tự | ~vài xu/100 truyện | Không | **Đã làm** (giả lập; chưa chạy khóa thật) |
| 4 | Tìm trên trang nguồn (piaotia có form tìm theo tên truyện / tác giả / từ khóa) bằng tên Trung từ bước 1-3 để mở rộng danh mục | Cao (xác nhận truyện tồn tại) | 0đ, nhưng phải cào lịch sự | Cloudflare + IP trung tâm dữ liệu: **chạy ở PC nhà**, qua `canonical_url()` của truyen-dich-viet | Chưa làm; thuộc repo truyen-dich-viet |
| 5 | Xếp hạng lại ứng viên bằng embedding đa ngữ (tóm tắt Việt vs giới thiệu Trung) | Bổ trợ, không đủ làm cách chính | 0đ (chạy CPU) | Không | Chưa làm, chưa thử |
| 6 | Alias trên NovelUpdates | Chỉ có truyện đã có bản Anh; truyện mới/ngách thiếu | 0đ nhưng rủi ro | ToS **chưa đọc được**; có chống bot | Không khuyến nghị làm trước |
| 7 | Tìm trực tiếp trên Qidian / Fanqie / JJWXC | Cao nếu qua được | 0đ | Chống bot, **chưa kiểm** | Chưa làm |
| 8 | Trang truyện dịch Việt (wikidich, truyenfull...) ghi tên gốc + tác giả | Cao nếu trang ghi | 0đ | ToS và chống bot **chưa kiểm** | Chưa làm |

## Cái đã xác minh và chưa xác minh

Đã thấy tận mắt: trường `kVietnamese` có trong chỉ mục Unihan (UAX #38); piaotia có khối tìm kiếm với 3 điều kiện
文章名称 / 文章作者 / 关键字; lightnovel-crawler (GPLv3) có `lncrawl search` trên 361 nguồn, 11 ngôn ngữ, xử lý thử thách
chống bot bằng trình duyệt cài sẵn, ghi rõ "dùng cá nhân".

**Chưa kiểm chứng**: độ phủ `kVietnamese` cho chữ giản thể (nên nạp thêm `Unihan_Variants.txt`, code đã mượn âm của chữ phồn thể);
phương thức gửi, tên trường, mã hóa (GBK?) và giới hạn tần suất của form tìm piaotia; điều khoản và chống bot của
NovelUpdates, Qidian, Fanqie, JJWXC, wikidich; tỉ lệ khớp thật trên video thật (chỉ có test giả lập, bảng Hán Việt trong
test là bảng nhỏ viết tay). Không tìm thấy công cụ công khai nào giải đúng bài Việt -> Trung tự động; việc này làm tay
trong cộng đồng convert/dịch (không có nghĩa là không tồn tại).

## Dùng

1. Tải `Unihan.zip` từ unicode.org, giải nén `Unihan_Readings.txt` và `Unihan_Variants.txt` vào `data/` (hoặc đặt `VNR_UNIHAN`).
2. `data/catalog.jsonl` mỗi dòng `{"title_zh","site","url"}`, nên thêm `"author"` và `"blurb"` (giới thiệu).
3. `vnradar match` (0đ) hoặc `vnradar match --use-llm` (thêm bước chọn trong ứng viên).
`SourceMatch.method` ghi cách khớp: `hanviet`, `hanviet+llm`, `name`. Điểm tự chấp nhận: ≥0,85, hơn ứng viên hai ≥0,15
(hoặc trùng khít duy nhất), khớp ≥3 chữ (hoặc trùng tác giả); còn lại để LLM chọn hoặc người duyệt.

## Giới hạn quan trọng

Danh mục hiện chỉ có truyện đã nạp (~150). "Không khớp" thường nghĩa là truyện chưa có trong nguồn, không phải sai thuật toán.
Muốn tăng độ phủ: lập chỉ mục tên + tác giả + giới thiệu từ trang danh sách của nguồn (bước 4) trên PC nhà, không cần nạp chương.
