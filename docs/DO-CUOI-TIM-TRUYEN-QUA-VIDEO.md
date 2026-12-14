# Đo cuối: tìm truyện qua video TikTok (14/12/2026)

## Kết luận

**Không nên làm tiếp hướng "nghe truyện audio TikTok để tìm truyện gốc".** Trong 83 video, radar chỉ tìm đúng truyện ở
1 video, và video đó là video điểm danh truyện đọc rõ tên, không phải truyện audio. Phần truyện audio (đa số) tìm đúng 0.

Nếu làm tiếp thì chỉ nên thu hẹp: lấy video **review có đọc tên truyện** (chủ yếu YouTube qua API chính thức), và tắt
phần quét TikTok trong tác vụ hằng ngày.

Lý do thứ hai nằm ở mục tiêu "tìm truyện hot rồi dịch": ở [đợt đo gốc](DO-GOC-TIM-TRUYEN-QUA-VIDEO.md), 10 trên 12
truyện chữ trong video YouTube đã có bản dịch tiếng Việt trên trang khác. Truyện được review nhiều thường đã có người dịch.

## Số đo TikTok

Dữ liệu: mọi video TikTok radar đã đưa vào hàng đợi trong ngày 13 và 14/12 (đã qua bộ lọc thể loại lúc quét). Đợt cuối
đổi từ khóa sang tiên hiệp, huyền huyễn, tu tiên, xuyên không, đô thị, hệ thống, mạt thế.

| Chỉ số | Kết quả |
|---|---|
| Video trong phép đo | 83 |
| Có lời đọc (faster-whisper) | 42 |
| Video rút được ít nhất một ý tưởng (luật + DeepSeek) | 42 |
| Ý tưởng có tên truyện | 17 trên 51 |
| Khớp tự động | 3 tên, cả 3 đúng, cùng nằm trong một video |
| Khớp tự động sai | 0 |
| DeepSeek đoán tên gốc | đoán cho 44 video, có 2 video trúng tên trong danh mục: 1 đúng, 1 sai |
| Video tìm đúng truyện | **1 trên 83** (1 trên 42 video có lời đọc) |

Video duy nhất đúng là video "top truyện từng năm". Lời đọc nêu 4 truyện: 大奉打更人, 夜的命名术, 宿命之环 (khớp tự động) và
捞尸人 (khớp Hán Việt trượt vì tên đọc là "Vớt Thi Nhân"; DeepSeek đoán ra ở một lượt chạy trước). Đáp án được kiểm tay
bằng tên nhân vật và tác giả trong lời đọc.

Kết quả từng video (không kèm lời đọc của người khác): [do-cuoi/ket-qua-tiktok.jsonl](do-cuoi/ket-qua-tiktok.jsonl).

## YouTube, đo cùng dữ liệu hiện có

14 video YouTube trong kho đã rút được tên. Khớp Hán Việt kèm DeepSeek chọn ứng viên: **3 trên 14 đúng**
(魔皇大管家, 斗罗大陆IV终极斗罗, 都市极品医神), không chốt sai. 11 video còn lại chưa có đáp án để biết là do danh mục thiếu
hay do khớp trượt. Tác vụ hằng ngày không dùng DeepSeek nên chỉ khớp được 1 trong 3 truyện này.

Bộ mẫu có đáp án ở đợt đo gốc (20 video YouTube) cho 6 trên 7 với truyện có trong danh mục. Đợt này không đo lại bộ đó.

## Vì sao TikTok trượt

Đã kiểm:

- Danh mục không thiếu truyện nổi tiếng: thử 26 tên hay được nhắc thì có đủ 26 (tổng 16.107 tên, nguồn piaotia).
- Hầu hết mô tả video audio là tên tiếng Việt tự đặt. DeepSeek chỉ dịch ngược nghĩa được, không ra tên gốc.
- 16 trên 42 lời đọc bị chèn câu Whisper tự bịa ("Hãy subscribe cho kênh Ghiền Mì Gõ...") ở đoạn chỉ có nhạc.

Phỏng đoán, chưa kiểm: truyện audio trên TikTok phần lớn là truyện ngắn (kiểu Zhihu) được đặt tên lại, không phải truyện
mạng dài nên không có trong danh mục.

## Giới hạn của phép đo

- 41 video chưa nghe lời đọc (chủ yếu truyện audio dài 20 đến 60 phút), chỉ đo bằng mô tả.
- 20 video nghe ở đợt cuối chỉ lấy 5 phút đầu và 2 phút cuối, khác mặc định của radar (10 và 3 phút).
- Không có đáp án gán sẵn cho TikTok. "Đúng" là kiểm tay những gì radar khớp được, nên không biết radar đã bỏ sót bao nhiêu.
- Lượt đoán của DeepSeek không ổn định: chạy lại cùng dữ liệu thì chỉ còn 1 video trúng tên trong danh mục.

## Chi phí và thời gian

- DeepSeek: phần đoán tên tốn khoảng 100 nghìn token mỗi lượt đo, cả đợt chỉ vài xu USD.
- Nghe lời đọc chạy trên CPU (không có GPU): video dài mất khoảng 10 phút, đợt 20 video huyền huyễn và video ngắn mất khoảng 1 giờ 45 phút.
- TikTok đòi captcha nhiều lần. `tiktok-scan --wait-captcha` đã chạy được với captcha thật (người dùng tự giải).

## Đo lại

Chạy từ thư mục radar, cần `.env` có `DEEPSEEK_API_KEY` (nếu cửa sổ lệnh đã có biến môi trường cùng tên bị hỏng thì xóa
bằng `Remove-Item Env:DEEPSEEK_API_KEY`):

```powershell
.venv\Scripts\python.exe docs\do-cuoi\nghe_uu_tien.py
```

```powershell
.venv\Scripts\python.exe docs\do-cuoi\do_cuoi.py
```

Script thứ nhất ghi lời đọc vào `data/vnr.db`. Script thứ hai làm việc trên bản sao trong `data/experiments/do-cuoi/`
và ghi kết quả ở đó.
