# Đo gốc: tìm truyện qua video (13/12/2026)

Số liệu nền của radar **trước** khi làm các bước trong `docs/TIM-TRUYEN-QUA-VIDEO.md` của repo `nexagnet/tim-truyen`
(mục 8, bước P2), cùng danh sách kênh review và trang dịch ứng viên (bước P3).

## Bộ video mẫu

File [`lookup-gold.jsonl`](lookup-gold.jsonl): **29 video**, gồm 20 video YouTube (12 video dài, 8 Shorts) và 9 video
TikTok do chủ dự án dán. Số liệu ở mục "Kết quả" là của 20 video YouTube: 12 video truyện chữ Trung có đáp án, 7 video
không phải truyện chữ (truyện tranh, manga, truyện Hàn, chuyện đời thường) và 1 video chưa xác định được truyện gốc.
TikTok đo riêng ở mục "TikTok".

Còn lệch so với thiết kế:

- Chủ dự án dán 10 link TikTok. Một link là bài ảnh, công cụ tải không đọc được nên không vào file mẫu.
- Tỷ lệ 10 Shorts và 10 video dài: hiện là 8 và 12, vì giữ đủ 13 video E5.

Đáp án do Claude gán từ mô tả, bình luận, phụ đề, kết quả tra trang dịch và đợt thử E5. Chưa có người duyệt lại.

## Cách đo

Radar ở `main` tại commit `ca150fe`, cơ sở dữ liệu riêng, chạy trên PC: `extract`, `ideas`, `match` (mặc định và thêm
`--use-llm`), rồi `handoff` để tra link bản dịch. Danh mục khớp tên: 153 truyện của web cộng 16.122 tên từ piaotia.

## Kết quả

| Chỉ số (mục 8.2) | Mặc định | Có `--use-llm` | Mục tiêu |
|---|---|---|---|
| Tìm đúng, trên truyện chữ **có trong danh mục** | 4/7 (57%) | 6/7 (86%) | ≥ 80% |
| Tìm đúng, trên **mọi** truyện chữ có đáp án | 4/12 (33%) | 6/12 (50%) | |
| Chốt sai | 0 | 0 | ≤ 2% |
| Từ chối đúng (không phải truyện chữ, hoặc ngoài danh mục) | 12/12 | 12/12 | ≥ 90% |
| Truyện tìm đúng có link đọc | 4/4 | 6/6 | ≥ 70% |
| Đúng trong top 3 | chưa đo (radar chỉ trả một đáp án) | | ≥ 90% |

Thời gian cho 20 video: lấy chữ 162 giây, rút ý tưởng 63 giây, khớp 6 giây, tra link 74 giây (khoảng 15 giây mỗi video).
Chi phí DeepSeek khoảng 0,01 USD cho cả 20 video.

Bộ mẫu nhỏ: một video đổi kết quả làm tỷ lệ lệch 8 đến 14 điểm.

### Từng video truyện chữ

| Video | Truyện | Mặc định | `--use-llm` | Radar bị gì |
|---|---|---|---|---|
| `uQ414Ewa-7o` | 仙逆 | đúng | đúng | |
| `MarOywAzo9c` | 仙逆 | đúng | đúng | |
| `K35y73E8G8E` | 蛊真人 | đúng | đúng | |
| `uG_OaA15nng` | 仙逆 | đúng | đúng | |
| `FU523eFRkyo` | 魔皇大管家 | chờ duyệt | đúng | AI đoán tên Trung đảo chữ |
| `fW2gtAvz0H0` | 顶级气运，悄悄修炼千年 | chờ duyệt | đúng | không đoán được tên Trung |
| `3Qe3POCQzLc` | 全球御兽：我能看见进化路线 | trượt | trượt | tên nằm trong mô tả, radar không đọc |
| `6LXHWicPnMA` | 高武进化 | trượt | trượt | như trên, và ngoài danh mục |
| `stW-Cdn-zgM` | 全民转职：驭龙师 | trượt | trượt | như trên, và ngoài danh mục |
| `F1VFBXsfpLY` | 丧尸美人 | trượt | trượt | tên chỉ có trong bình luận, ngoài danh mục |
| `_B7MhA5q5Qo` | 模拟犯罪十万次 | trượt | trượt | video không nói tên, ngoài danh mục |
| `J9dd9u_AHC4` | 我的力气每天增加一百斤 | trượt | trượt | video không nói tên, ngoài danh mục |

### Link bản dịch

10 trên 12 truyện chữ có link ở ít nhất một trong 4 trang radar tra (chưa thấy: 高武进化 và 丧尸美人). Với hai video
không nói tên, khi đã biết đúng tên Việt thì radar tra ra link ngay, tác giả khớp.

## TikTok

10 link, chạy `add-urls`, `extract`, `ideas`, `match`, `match --use-llm`, `handoff` (sau PR 20). **Radar không nhận ra
video nào (0/10), cũng không chốt sai video nào.**

| Bước | Kết quả |
|---|---|
| Lấy được chữ | 7/10. Hỏng: 1 bài ảnh, 1 video không ra chữ, 1 video OCR quá 900 giây |
| Rút được ý tưởng | 4/10, cả 4 đều không có tên truyện |
| Khớp tên | 0/10 |
| Mô tả video có ghi tên truyện | **8/10**, radar không đọc mô tả TikTok |

Cả 9 video đọc được mô tả đều là review truyện tranh. Một truyện chắc chắn có bản truyện chữ (全球御兽：我能看见进化路线,
tên ghi ngay trong mô tả) và radar bỏ lỡ. `add-urls` chỉ lưu địa chỉ video, không lấy tiêu đề hay mô tả.

Thời gian: 32 phút cho 10 video, trong đó 15 phút là lần OCR quá giờ.

### Đo lại sau khi radar đọc mô tả TikTok

Chạy lại trên mô tả và lời đã lấy ở lần trên (không mở TikTok lần nữa). Tên truyện đứng đầu mô tả giờ được đọc:

| Bước | Trước | Sau |
|---|---|---|
| Rút được tên truyện | 0/10 | **8/10** (bài ảnh không đọc được, 1 video mô tả là câu giật tít) |
| Khớp tên Trung | 0/10 | 0/10, không chốt sai |

Nút thắt còn lại là khớp tên: các tên này là bản **dịch nghĩa**, không phải phiên âm Hán Việt. Ví dụ "Toàn Cầu Ngự
Thú, Ta Có Thể Thấy Được Lộ Tuyến Tiến Hoá" chính là 全球御兽我能看见进化路线, đã có trong chỉ mục piaotia mà radar
chưa nối được.

## Việc nên làm trước, theo số liệu

1. **Đọc tên truyện trong mô tả và bình luận**, cho cả video dài và TikTok. 3 video truyện chữ trượt có tên ngay trong mô tả
   (`Tên:`, `Tên Truyện:`). PR 13 mới làm việc này cho Shorts.
2. **Mở rộng danh mục.** 5 trên 12 truyện không có trong danh mục khớp tên.
3. **Tìm theo cốt truyện và tên nhân vật** cho video không nói tên (kho tên nhân vật, lệnh `vnradar characters`).

## Kênh review ứng viên (YouTube)

Đọc qua YouTube Data API chính thức. Số video truyện chữ lấy từ đợt thử E2
(`docs/experiments/E2-30-kenh.csv`, nhánh của PR 11).

| Kênh | `channel_id` | Video truyện chữ trong đợt E2 |
|---|---|---|
| Lâm Anh Review | `UCfF2CT8ixxPXGV-O9KfrZQg` | 5 |
| Tiểu Miêu Sub | `UCOrMxPUMmPd570SNXB1SfhA` | 3 (thêm 4 hoạt hình) |
| Báo Đốm Review | `UCCA3pTQAJHKujiDZcXfjfpA` | 3 |
| Khói Review | `UCRyCic12u5g-b742zBR-_ug` | 3 |
| Tuệ Anh Review | `UC0EwSdt4pH83i4P6Dv8UpCQ` | 3 |
| MinhKhue Review | `UCX5eXP70oTYA17N-7t9JDvw` | 2 |
| Mạt Thế Review | `UCsnMWZdxFN3sQ7nGFygsOWQ` | 2 |
| Mễ Lạc Review | `UCP0FzR9sme0lqUrM3OL_GIQ` | 2 |
| Mỡ Mỡ Review | `UCQvnidsIYFF6y9q9tX3Ct_Q` | 2 |
| Tiểu Kiều Review | `UCTKs59miAVtjsoh_vIbt_Uw` | 2 |

Kênh Shorts gặp khi chọn video mẫu (chưa đếm tỷ lệ): Trùm Sơn Tặc, Đạo Hữu Truyền Kỳ, Tiểu Yến Thi Review,
Bạch Ngọc Sách Channel, Góc Truyện, Tiên Hiệp Review.

Kênh **TikTok** trong 10 link: `@hhn405` (6 video), `@manhuatruyen.nctt`, `@dn.nghin.truyn`, `@khikysama`. Phần lớn là
review truyện tranh.

## Trang dịch ứng viên

Kiểm `robots.txt` từ PC ngày 13/12/2026. "Cho phép" nghĩa là cho tác nhân `vnradar` đọc.

| Trang | `robots.txt` | Ghi chú |
|---|---|---|
| truyenfull.live | cho phép | radar đang dùng, đọc không cần đăng nhập |
| truyenhoan.com | cho phép | radar đang dùng, có một lần không kết nối được |
| wetruyen.com | cho phép | radar đang dùng |
| metruyenchu.com.vn | cho phép | radar đang dùng, nhiều truyện mới nhất |
| webnovel.vn | cho phép | tự ghi là có bản quyền, chưa xác minh |
| waka.vn | cho phép | sách điện tử có bản quyền, chưa xác minh |
| wikidichvn.com | cho phép | đợt E3 đã dùng |
| truyenchu.com.vn | cho phép `vnradar`, chặn ClaudeBot | có khai `ai-train=no`, cần cân nhắc |
| truyenyy.mobi | chặn tác nhân của Claude | không dùng |
| xtruyen.vn | cho phép | điều khoản cấm truy cập tự động, không dùng |
| metruyencv.com | cho phép | đợt E3 ghi là đã đóng |
| santruyen.com | cấm | không dùng |
| dtv-ebook.com.vn | trả 403 | không dùng |

PC không vào được (DNS trả `127.0.0.1`, không tìm đường vòng): truyenwikidich.net, wikicv.net, truyenfull.vision,
truyenfull.today, truyenfull.vn, truyen.tangthuvien.vn, tangthuvien.net, dtruyen.com, truyencom.com,
bachngocsach.net.vn. Không kết nối được: sstruyen.vn, truyenqq.vn.

Radar chỉ lưu link và siêu dữ liệu, không tải chương.
