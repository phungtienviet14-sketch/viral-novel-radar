# Phân loại thể loại video (13/12/2026)

Radar chỉ cần video đọc hoặc review **truyện chữ** để tìm tên truyện và link bản dịch. Tiêu đề của truyện chữ,
truyện tranh, phim ngắn và hoạt hình AI thường giống hệt nhau, nên `discover` cho DeepSeek (`deepseek-flash`, tắt
thinking) xem tiêu đề, kênh, thẻ, mô tả cùng ảnh đại diện và 3 khung hình YouTube tự cắt. Không tải video, không lưu
ảnh. Sáu nhãn: truyện chữ, truyện tranh, phim, hoạt hình, truyện Việt, khác. Chỉ truyện chữ được vào hàng xử lý.

## Quét đủ độ dài

- Mỗi từ khóa tìm ba lượt: dưới 4 phút (có Shorts), 4–20 phút, trên 20 phút.
- Kênh có từ 2 video truyện chữ và truyện chữ chiếm từ một nửa trở lên được quét thêm 50 video mới nhất (`--channels`,
  mặc định 40 kênh; 2 đơn vị quota mỗi kênh).
- Ngưỡng viral và giới hạn 30 ngày vẫn giữ. Muốn lấy cả video ít xem: `--min-vph 0 --min-vph-short 0`.
- YouTube Data API không cho quét toàn bộ YouTube: chỉ có kết quả của từ khóa và video của các kênh đã biết.

## Số đo

Mẫu: 120 video bốc ngẫu nhiên, chia đều ba nhóm độ dài, từ 835 video mà 6 từ khóa mặc định trả về (30 ngày gần đây).
Nhãn ở [`genre-gold.jsonl`](genre-gold.jsonl), chia đôi `dev` và `test`. Số dưới đây là nửa `test` (60 video, 17
truyện chữ).

| Cách lọc | Video được giữ đúng là truyện chữ | Truyện chữ tìm được | Đúng/sai "truyện chữ" | Đúng thể loại |
|---|---|---|---|---|
| Luật cũ (`filter.py`) | 16/29 (55%) | 16/17 | 46/60 | 46/60 |
| DeepSeek chỉ đọc chữ | 16/19 (84%) | 16/17 | 56/60 | 51/60 |
| **DeepSeek xem thêm ảnh** | **15/15 (100%)** | 15/17 (88%) | 58/60 (97%) | 57/60 (95%) |

"Đúng thể loại" gộp phim và hoạt hình, vì video do AI tạo nằm giữa hai nhãn này. Nửa `dev`: 60/60 đúng/sai truyện chữ.

Ba chỗ sai ở `test`: một video review tiên hiệp dùng tranh minh họa bị xếp truyện tranh; một audio dùng ảnh bìa kiểu
phim bị xếp phim; một hoạt hình bị xếp truyện tranh.

### Giới hạn của số đo

- Nhãn do Claude gán bằng mắt từ ảnh đại diện và 3 khung hình, không nghe tiếng, chưa có người duyệt. Bộ phân loại
  xem đúng những ảnh đó, nên số trên là mức khớp với cách đọc ảnh này.
- Kiểm chéo 20 video `test` bằng khung hình ở mốc khác (storyboard): nhãn khớp 20/20.
- Lời nhắc được viết sau khi đã xem ảnh của cả hai nửa, nên `test` không hoàn toàn mù.
- Mẫu nhỏ: một video đổi kết quả làm tỷ lệ lệch vài điểm, riêng tỷ lệ truyện chữ tìm được lệch 6 điểm.
- Chỉ đo trên YouTube. TikTok vẫn lọc bằng luật.

## Chi phí

93.046 token vào cho 60 video (khoảng 1.550 mỗi video), tức khoảng 0,35 USD cho 1.000 video ngoài giờ cao điểm và gấp
đôi trong giờ cao điểm (01–04, 06–10 UTC ngày thường), theo giá 0,22 USD mỗi triệu token vào mà các trang tổng hợp
ghi, chưa đối chiếu trang giá của DeepSeek. Nhãn được nhớ trong bảng `genres` nên mỗi video chỉ trả tiền một lần.
Trần mỗi ngày: `VNR_GENRE_DAILY_CALLS`, mặc định 1000.

## Khi gọi hỏng

Lỗi mạng, khóa sai, hết hạn mức: video bị ghi "chưa phân loại", không vào nguồn, lần quét sau thử lại. Không có khóa
DeepSeek hoặc dùng `--no-ai` thì lọc bằng luật như trước.

## Video đã có trong kho

`vnradar genres` phân loại video đã lưu từ trước và liệt kê video không phải truyện chữ; thêm `--apply` để loại hẳn.
