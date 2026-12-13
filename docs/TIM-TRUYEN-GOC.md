# Tìm truyện gốc tiếng Trung từ tên truyện Việt

Vấn đề: tên Trung do DeepSeek đoán hay sai (dịch ngược tên Việt, lẫn truyện Hàn). Hướng đi: **không để LLM sinh tên**;
chỉ khớp với truyện CÓ THẬT trong danh mục nguồn, và cho LLM CHỌN trong vài ứng viên khi cần.

## Phương án, xếp theo độ tin cậy / chi phí

| # | Cách | Tin cậy | Chi phí | Chặn bởi? | Trạng thái |
| - | --- | --- | --- | --- | --- |
| 1 | **Hán Việt ngược trên danh mục thật**: đọc từng chữ của tên Trung trong danh mục sang Hán Việt (Unihan `kVietnamese`) rồi so với tên Việt bằng LCS | Cao với tên "convert" (âm Hán Việt); bằng 0 với tên dịch nghĩa | 0đ, ngoại tuyến | Không | **Đã làm** (`source/hanviet.py`) |
| 2 | Thêm tên tác giả (Hán Việt) làm điểm cộng, tách hai bản trùng tên | Cao khi video nhắc tác giả | 0đ | Không | **Đã làm**; cần danh mục có cột `author` |
| 2b | Tên nhân vật (Hán Việt) có trong giới thiệu Trung: bằng chứng độc lập thứ hai | Cao, nhưng chỉ khi giới thiệu có tên (thử 2 truyện piaotia: 1 có, 1 không) | 0đ | Không | **Đã làm** |
| 2c | Dịch nghĩa tên Trung cả danh mục MỘT LẦN (`vnradar index-titles`) cho tên Việt dịch nghĩa | Trung bình | vài xu/1000 truyện, chạy tay | Không | **Đã làm** (giả lập) |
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


## Khi KHÔNG tìm được (đã làm)

Không khớp không còn là "biến mất". Mỗi ý tưởng chưa khớp vào bảng `unmatched` với **lý do** và tối đa 5 **ứng viên gần nhất**:

| Lý do | Nghĩa | Hướng xử lý |
| --- | --- | --- |
| `no_title` | video không nói rõ tên | bỏ, hoặc người xem video rồi `resolve` |
| `no_index` | chưa có file Unihan/danh mục | tải Unihan, xuất danh mục |
| `not_in_catalog` | không ứng viên nào: truyện Hàn/Nhật, chưa nạp, hoặc tên Việt đổi hẳn | `resolve` nếu biết bản gốc, `dismiss` nếu không phải truyện Trung |
| `ambiguous` / `llm_declined` | có ứng viên nhưng chưa chắc | xem ứng viên, `resolve` hoặc `alias` |

Lệnh: `vnradar review` (hàng chờ + số liệu), `vnradar resolve <idea_key> <tên Trung> <URL https>` (nhập tay, kể cả truyện
chưa có trong danh mục; tự ghi bí danh nên video sau nhắc cùng tên tự khớp), `vnradar alias`, `vnradar dismiss`.
**Thử lại tự động** chỉ khi dấu vân danh mục đổi (nạp thêm truyện), không lặp vô ích. Khớp muộn kéo video về `SOURCE_MATCHED`
để đề xuất lại (đề xuất ghi theo băm URL nên không trùng).

**Bình luận trả lời khi chưa có truyện:** mặc định BỎ QUA (không bịa link, không đoán tên Trung). Bật `honest_no_link` thì
soạn nháp (vẫn chờ duyệt) chỉ nói lại đúng tên video đã nói và nói thẳng là chưa có link; yêu cầu video nói rõ tên (không phải
tên Trung LLM đoán) và độ tin cậy >= 0,7. Không bao giờ tự nhận là người dịch khi chưa có bản dịch.

## Số liệu

Đo được thật (WebFetch trang piaotia, bản lưu đệm, có thể đã đổi): danh sách "全部文章" có **523 trang x 30 = ~15.700 truyện**,
danh sách 全本 (hoàn) 105 trang = ~3.150 truyện; danh mục hiện có của truyen-dich-viet là **149 truyện, ~1% của piaotia**.
Mỗi hàng của danh sách có tên, tác giả, số chữ, ngày, trạng thái (không có giới thiệu; giới thiệu nằm ở trang `bookinfo`).
`robots.txt` của piaotia cho phép thu thập trừ vài đường dẫn (`/login.php`, `/admin/`, `/modules/article/packshow.php`,
`/files/article/attachment/`), nhưng khai báo `Content-Signal: ai-train=no` và chặn khoảng 30 bot AI huấn luyện (GPTBot, ClaudeBot...). Cào tên/tác giả
để lập chỉ mục là việc khác với huấn luyện, nhưng đây là điểm nên cân nhắc về điều khoản trước khi mở rộng.

**Tỉ lệ không tìm được = (truyện không có trong danh mục) + (có nhưng khớp chưa đủ chắc).** Số thứ nhất hiện rất cao:
nếu truyện viral phân bố đều trong piaotia thì khớp tên hoàn hảo cũng chỉ ra khoảng 1%. Đó là giả định, chưa đo; truyện viral
có thể tập trung ở nhóm nổi tiếng nên thực tế có thể cao hơn hoặc thấp hơn. Số thứ hai chưa đo được vì chưa có dữ liệu thật:
`vnradar eval-match` (bộ đáp án `docs/gold-template.jsonl`) sẽ cho con số thật; `vnradar review` in tỉ lệ chưa khớp theo lý do của hệ thống đang chạy.

**Cách giảm dần, theo thứ tự hiệu quả/chi phí:**
1. Lập chỉ mục danh sách piaotia (523 yêu cầu cho tên + tác giả, ~25 phút nếu 3 giây một yêu cầu): trần tăng ~100 lần.
2. Giới thiệu chỉ tải khi có ứng viên (không tải hết 15.700 trang `bookinfo`).
3. Bí danh và nhập tay tích lũy: truyện viral bị nhắc lặp lại nên mỗi cặp xác nhận một lần dùng mãi.
4. Dịch nghĩa tên danh mục một lần cho nhóm tên dịch nghĩa.
5. Thêm nguồn thứ hai (truyen-dich-viet đã có crawler `biquge.py`).
6. Tự thử lại khi danh mục đổi (đã làm).

## Đo thật (2026-12-13)

**Khớp truyện gốc** trên `docs/gold-catalog-50.jsonl` (40 tên Việt của truyện có trong danh mục 153 truyện, gán tay không
dùng Unihan, cộng 10 truyện không có trong danh mục), Unihan 18.0:

| Cách | Khớp đúng (trên 40 truyện có) | Khớp sai | Từ chối đúng (trên 10 truyện vắng) |
| --- | --- | --- | --- |
| Chỉ Hán Việt | 16 tự chấp nhận, 17 vào hàng chờ có đúng đáp án, 7 sót | 0 | 10 |
| Thêm tên dịch nghĩa (`index-titles`) | 23 tự chấp nhận, 17 vào hàng chờ, 0 sót | 0 | 10 |
| Thêm LLM chọn (`match --use-llm`) | 40 | 0 | 10 |

Trước khi sửa lời nhắc chọn, LLM từng nhận truyện đồng nhân (斗破苍穹之无上之境) làm bản gốc của "Đấu Phá Thương Khung".

`kVietnamese` thiếu nhiều: 86 trên 934 lượt chữ trong tên danh mục không có âm (65/153 tên bị ảnh hưởng, ví dụ 蛊, 问, 谁).
Một bảng Hán Việt đầy đủ hơn sẽ tăng phần khớp 0 đồng.

**Video YouTube thật** (mẫu 60 video, 58 có phụ đề): sau khi sửa lời nhắc, 7 video nói ra tên truyện thật; 48 ý tưởng
còn lại chỉ có cốt truyện (`no_title`). Trước khi sửa, 41/58 "tên truyện" chỉ là tiêu đề video chép lại và 53 tên Trung do
LLM tự dịch. Không video nào trong mẫu trùng danh mục 153 truyện; video "Cổ Chân Nhân" (ngoài mẫu) khớp đúng 蛊真人.

### Sau khi có chỉ mục piaotia (16.122 tên, `vnradar index-source`)

Cùng bộ 50 tên trên, không dùng LLM: tự chấp nhận đúng tăng từ 23 lên 27 trên 40 nhờ bù âm Hán Việt cho các chữ Unihan
thiếu (42% tên trong chỉ mục có ít nhất một chữ thiếu âm), 13 vào hàng chờ, 0 sót, 0 nhận sai. Hai trong 10 tên "vắng"
thật ra có trên piaotia và được nhận đúng.

So tên Trung do LLM đoán: ngưỡng giống chữ nâng từ 0,6 lên 0,9, vì với 16.000 tên thì 九天剑法 bị khớp nhầm sang 九天剑魔.

**Từ khoá quét** (ngưỡng 30 view/giờ, 30 kết quả mỗi từ): "truyện audio huyền huyễn tu tiên" cho 28 video viral, hầu hết
là truyện chữ; "review truyện chữ", "review truyện tiên hiệp", "review truyện huyền huyễn" mỗi từ 2 đến 4. Từ khoá
"đọc truyện ngôn tình" toàn truyện đêm khuya người Việt. Mặc định của `discover` đổi theo số này.

**Chạy thử 16 video** từ lần quét đó: 15 có phụ đề, 15 ý tưởng, 2 đề xuất. "Ngã Dục Phong Thiên" đúng (我欲封天). Đề
xuất còn lại là truyện đồng nhân Đấu La nên khớp về 斗罗大陆: radar chưa phân biệt được đồng nhân với truyện gốc, người
duyệt cần để ý. Phần lớn video còn lại dùng tên tiếng Việt do kênh tự đặt nên không tra được.

