# Kho tên nhân vật

Video review thường không đọc tên truyện, nhưng luôn đọc tên nhân vật ("Lâm Phong", "Tiêu Viêm"). Kho tên nhân vật ghi
tên nhân vật chính (chữ Hán) của từng truyện trong danh mục, để bước khớp Hán Việt ngược (`vnradar match`) tính được tên
đó như một bằng chứng. Thiết kế chung: `docs/TIM-TRUYEN-QUA-VIDEO.md` của web Tìm Truyện, mục 5 và bước P7.

## Lệnh

```bash
vnradar characters --max-cost-usd 5 --preview 5 --text data/excerpts.jsonl
vnradar characters --max-cost-usd 5 --text data/excerpts.jsonl
```

- `--max-cost-usd` bắt buộc. Là trần **cộng dồn mọi lần chạy**, ghi trong sổ chi `data/characters.cost.json`. Trước mỗi
  lượt gọi, lệnh tính chi phí xấu nhất của lượt đó; nếu cộng vào số đã chi mà vượt trần thì dừng, không gọi.
- `--preview N`: chỉ làm N truyện ưu tiên nhất, in chi phí thật từng truyện và ước tính phần còn lại. Kết quả vẫn được
  giữ, lần chạy thật làm tiếp từ đó.
- Mặc định chỉ chạy giờ thấp điểm. Giờ cao điểm DeepSeek (giá gấp đôi): thứ Hai đến thứ Sáu, 01:00-04:00 và
  06:00-10:00 UTC (08:00-11:00 và 13:00-17:00 giờ Việt Nam). Cuối tuần cả ngày thấp điểm. Đang chạy mà sang giờ cao
  điểm thì lệnh dừng; chạy lại cùng lệnh để làm tiếp. `--allow-peak` để chạy cả giờ cao điểm.
- Model `deepseek-flash`, tắt chế độ suy nghĩ. Giá tính theo `usage` DeepSeek trả về và bảng giá thấp điểm
  (input 0,15 USD, input trúng cache 0,003 USD, output 0,6 USD mỗi triệu token). DeepSeek đổi giá thì truyền
  `--price-in`, `--price-in-hit`, `--price-out`.
- Kết quả: `data/characters.jsonl` (đổi bằng `VNR_CHARACTERS`). `vnradar match` tự gắn kho này vào danh mục.

## Thứ tự làm

Truyện viral nhất trước: tổng lượt xem các video radar đã khớp vào truyện. Sau đó tới truyện có trong thư viện web dịch
(nhiều chương dịch trước), rồi phần còn lại của danh mục. Hết tiền giữa chừng thì phần quan trọng đã xong.

## Chống bịa tên

- Truyện có phần đầu truyện trong `--text` (xuất từ web dịch): mỗi truyện một lượt, chỉ giữ tên **có thật trong đoạn
  văn**. Ghi `basis: "text"`.
- Truyện không có đoạn văn: hỏi theo lô 10 truyện, hai lượt độc lập (`--votes 2`), chỉ giữ tên cả hai lượt cùng nêu
  (`basis: "knowledge"`) hoặc tên có trong giới thiệu (`basis: "blurb"`). Model được dặn để trống khi không biết truyện.
- Khi khớp, tên nhân vật chỉ là điểm cộng: `decide` vẫn đòi tên truyện khớp và tác giả, nên một tên sai không tự chốt
  được truyện.

## File `--text`

Mỗi dòng `{"url": "<link nguồn của truyện, giống danh mục>", "text": "<vài nghìn chữ đầu truyện>"}`. Web dịch xuất
bằng `python -m scripts.export_excerpts --out data/excerpts.jsonl` (chỉ đọc chương đã cào sẵn, không gọi mạng).
Không có file thì mọi truyện đi theo cách "không có đoạn văn".

## Ước tính chi phí

Một truyện có đoạn văn 4.000 chữ: khoảng 3.000 token input và 150 token output, cỡ 0,0005 USD. Một lô 10 truyện
không có đoạn văn, hai lượt: cỡ 0,001 USD. Khoảng 2.000 truyện tốn dưới 1 USD ở giờ thấp điểm. Chạy `--preview` trước
để thấy số thật.
