# Kết quả thử E1 đến E5: tìm tên truyện cho radar

Đo ngày 12 và 13/12/2026 trên 211 video mà một lần quét trước đã tìm được. Chỉ đọc: không đăng, không bình luận, không tải chương truyện.

## Kết luận ngắn

- Tên tác phẩm hay nằm trong **mô tả** (52/211 video) hơn là trong **bình luận** (câu trả lời có tên ở 10 video, bình luận tự ghi tên ở 5 video).
- Luồng hiện tại (`main` sau PR 9) tìm đúng 3/7 truyện có đáp án và không nhận nhầm. Bản trước đó (commit `a61bf6a`) đúng 0/7.
- Cách dùng tên từ bình luận và mô tả đúng 1/7, kém luồng hiện tại, vì bình luận hiếm khi nêu tên.
- Trang dịch Việt có nhiều truyện đang nổi (9/17 tên Fanqie), nhưng ở những trang truyện đã mở không thấy tên gốc tiếng Trung.
- Muốn tìm truyện gốc tốt hơn thì cần cả hai thứ: tên Việt đúng và chỉ mục tên Trung rộng. Thiếu một trong hai vẫn trượt.

## E1. Tên trong mô tả và bình luận

Mỗi video đọc mô tả và tối đa 100 luồng bình luận đầu (65 video còn trang sau). 2 video tắt bình luận.

| | Tất cả | Truyện | Hoạt hình | Phim | Khác |
|---|---|---|---|---|---|
| Video | 211 | 64 | 35 | 108 | 4 |
| Có tên trong mô tả | 52 | 15 | 14 | 23 | 0 |
| Có người hỏi tên | 76 | 29 | 21 | 25 | 1 |
| Hỏi đúng chữ "truyện" | 39 | 20 | 14 | 5 | 0 |
| Câu hỏi có trả lời | 21 | 9 | 5 | 7 | 0 |
| Trả lời có tên | 10 | 5 | 2 | 3 | 0 |
| Bình luận tự ghi tên | 5 | 4 | 0 | 1 | 0 |
| Có tên ở bất kỳ đâu | 63 | 22 | 15 | 26 | 0 |

Đọc tay 15 video: 14 đúng, 1 sai (`2f8tcGpOF5Q`: tên trong câu trả lời là truyện khác được đem ra so sánh). "Đúng" nghĩa là có người thật sự nêu tên đó cho video, chưa phải đã kiểm là truyện gốc.

Chi phí: 218 đơn vị YouTube, DeepSeek khoảng 0,057 USD.

## E2. Kênh

134 kênh. 46 kênh có ít nhất 1 video truyện, 11 kênh có từ 2 video. Danh sách 30 kênh: [E2-30-kenh.csv](E2-30-kenh.csv).

| Kênh | Video truyện trong tập | Người đăng ký | Video/tuần (8 tuần) | Video/tuần (4 tuần) |
|---|---|---|---|---|
| Lâm Anh Review | 5 | 212.000 | 29,6 | 47,0 |
| Tiểu Miêu Sub | 3 (thêm 4 hoạt hình) | 37.300 | 41,5 | 45,5 |
| Báo Đốm Review | 3 | 142.000 | 27,6 | 34,2 |
| Tuệ Anh Review | 3 | 55.500 | 20,1 | 27,2 |
| Khói Review | 3 | 102.000 | 1,5 | 1,5 |

Chi phí: 48 đơn vị YouTube. Đọc danh sách video mới của một kênh tốn 1 đơn vị cho 50 video, còn `search.list` tốn 100 đơn vị mỗi lượt.

## E3. Trang dịch Việt

Dùng `wikidichvn.com` và `metruyenchu.com.vn` (robots.txt cho phép, điều khoản không nói về máy). Loại `xtruyen.vn` (điều khoản cấm) và `truyenyy.mobi` (robots chặn). `metruyencv.com` đã đóng. Nhiều trang khác không vào được từ mạng này nên không thử.

40 tên, 81 yêu cầu, cách nhau 3 giây.

| | Số tên |
|---|---|
| Trang trả về tên khớp | 3 |
| Trong đó đúng tác phẩm sau khi soát | 2 |
| Có tên tác giả | 3 |
| Có tên gốc tiếng Trung | 0 |

Kết quả sai: tên "Ta có thể thấy lộ tuyến tiến hóa" khớp một truyện của tác giả khác. Truyện đúng của video là 《全球御兽：我能看见进化路线》 của 柠檬复制体.

## E4. Truyện đứng đầu Fanqie

**Chưa lấy được 巅峰榜 tháng 12/2026.** Bảng đó chỉ có trong app, còn trang thống kê bên thứ ba chặn vì giới hạn tần suất. Thay bằng 17 tên gộp từ ba bảng của bên thứ ba (tháng 5, 10 và 11/2026), nên đây không phải "top 20 tháng 12".

| | Số tên trên 17 |
|---|---|
| Có trên piaotia | 3 |
| Có bản dịch Việt ở hai trang E3 | 9 |

Truyện độc quyền Fanqie phần lớn không có trên piaotia. Tên tác giả Hán Việt trên trang dịch trùng tác giả gốc ở ba truyện đã đối chiếu (三九音域, 杀虫队队员, 沐潇三生), nên có thể dùng tác giả để kiểm kết quả.

Tên Hán Việt để tra là viết tay từ tên Trung, nên con số 9 là mức tối thiểu.

## E5. So ba cách tìm truyện gốc

**Chỉ có 13 video có đáp án, không phải 30**: 7 truyện Trung và 6 tác phẩm Hàn hoặc Nhật (đáp án đúng là "không nhận"). Phần lớn tên video là tên kênh tự đặt lại nên không lần ra được truyện gốc. 7 đáp án dương gồm những video dễ lần nhất, nên tỉ lệ thật trên toàn tập sẽ thấp hơn.

| Cách | Đúng (7 truyện Trung) | Từ chối đúng (6) | DeepSeek |
|---|---|---|---|
| (a) Luồng hiện tại, `main` sau PR 9 (danh mục 153 và chỉ mục piaotia 16.103) | **3** | 6 | 0,027 USD (53 lượt) |
| (a) Bản trước đó, `a61bf6a` (chỉ danh mục 153) | 0 | 6 | 0,026 USD (49 lượt) |
| (b) Tên E1 + Hán Việt, danh mục và chỉ mục piaotia | 1 | 6 | 0,001 USD (12 lượt, gồm cả dòng dưới) |
| (b) như trên, cài sẵn đáp án còn thiếu vào chỉ mục | 3 | 6 | |
| (c) Tên E1 + trang dịch Việt (đúng trang truyện, không ra tên Trung) | 2 | 6 | 0 USD |

Ghi chú:

- (b) và (c) dùng tên E1 lấy từ cả mô tả lẫn bình luận. Trong 7 video truyện Trung, chỉ 1 tên đến từ bình luận, 4 tên đến từ mô tả, 2 video không có tên nào.
- Chỉ 4/7 video (3 truyện: 仙逆, 魔皇大管家, 全球御兽) có truyện gốc trong chỉ mục. (a) bản mới đúng 3 video trong đó và trượt 全球御兽 vì không rút được tên Việt.
- (b) trượt 魔皇大管家 và một video 仙逆 vì E1 không có tên, trượt 全球御兽 vì tên chỉ là một mẩu.
- (c): ngoài 2 trang đúng còn 1 trang sai (ví dụ ở E3).
- (a) bản trước dịch ngược tên Việt ra tên Trung không có thật (đúng 2/7, đều là 仙逆). Bản mới không bịa nữa, và khớp được 魔皇大管家 qua âm Hán Việt.
- Có 2 video ngoài 13 video này mà người xem hoặc chủ kênh ghi thẳng tên gốc tiếng Trung trong bình luận. Chưa kiểm được độc lập nên không tính.
- Cả hai bản chạy bằng `deepseek-flash` tắt suy luận, không phải tên model `deepseek-chat` đang ghi trong `llm.py`.

Bộ đáp án và bằng chứng: [`experiments/gold_e5.jsonl`](../../experiments/gold_e5.jsonl).

Giá DeepSeek ở đây tính theo giá giờ cao điểm, nên là mức trên. Tổng cả E1 và hai lần chạy E5 khoảng 0,11 USD.

## Lỗi đáng nhớ

- piaotia bắt cách ít nhất 20 giây giữa hai lần tìm. Hỏi nhanh hơn thì nhận trang báo lỗi, và lần chạy đầu đã đọc nhầm thành "không có truyện". Script đã sửa để ghi "chưa hỏi được".
- Khớp tên Việt gần giống trên trang dịch có thể trỏ sang truyện khác. Cần đối chiếu thêm tác giả hoặc tên nhân vật.
- Biến môi trường `DEEPSEEK_API_KEY` cũ trong tiến trình đè lên `.env` và gây lỗi 401.

## Đề xuất (chưa làm)

1. Cho bước rút ý tưởng đọc cả mô tả video (hiện chỉ đọc tiêu đề và phụ đề).
2. Khi mô tả hay bình luận ghi tên chữ Hán thì dùng thẳng làm tên gốc để tra.
3. Dùng tên tác giả Hán Việt từ trang dịch để kiểm lại kết quả khớp.
4. Theo dõi kênh qua danh sách video mới thay vì `search.list`.
