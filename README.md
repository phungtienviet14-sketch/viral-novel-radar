# viral-novel-radar

Tìm video viral review truyện chữ → lấy phụ đề → rút **ý tưởng** (tên truyện, thể loại, tóm tắt) → tìm truyện gốc tiếng Trung → đề xuất sang `truyen-dich-viet` → soạn bình luận/trả lời/kịch bản video **riêng** (luôn qua duyệt tay).

**Bàn giao và trạng thái:** [docs/BAN-GIAO.md](docs/BAN-GIAO.md). Số đo cuối và đánh giá: [docs/DO-CUOI-TIM-TRUYEN-QUA-VIDEO.md](docs/DO-CUOI-TIM-TRUYEN-QUA-VIDEO.md).

Thiết kế: [docs/PLAN.md](docs/PLAN.md). Thiết kế tổng thể 3 hệ thống nằm ở dự án (thư mục `thiet-ke/`).

## Nguyên tắc
- **Chỉ lấy ý tưởng từ video của người khác, không đăng lại.** Video riêng dựng từ `NovelIdea`; transcript người khác không vào lời nhắc, có cổng kiểm độ giống và bị xóa sau 7 ngày.
- **Mọi thứ đăng ra ngoài mặc định chạy thử (dry-run) và chờ duyệt.** Hạn mức ngày và công tắc dừng nằm trong SQLite.
- **Không tự dịch.** Radar chỉ ghi đề xuất (`outbox` hoặc `handoff --jsonl`); web dịch đưa vào hàng chờ duyệt `/admin/proposals`, dịch do người bật tay ở `truyen-dich-viet`. Xem `docs/NOI-VOI-WEB-DICH.md`.
- **Chi ít:** YouTube Data API và yt-dlp miễn phí; DeepSeek dùng để phân loại thể loại (khoảng 0,35 USD mỗi 1.000 video mới) và khi luật rút ý tưởng không đủ.

```
src/vnradar/
  discover/  YouTube API, Shorts và video dài tách riêng (điểm viral = view/giờ), TikTok = quét bằng Edge trên máy (`tiktok-scan`, xem docs/TIM-QUA-VIDEO.md) hoặc dán danh sách URL
  extract/   phụ đề qua yt-dlp; không có thì ASR faster-whisper local; không có lời đọc thì OCR Tesseract
  ideas/     transcript -> nhiều NovelIdea (luật trước, DeepSeek sau, chia đoạn)
  source/    tra truyện gốc trong danh mục JSONL (cần tên Trung)
  handoff/   ghi đề xuất (tên file = sha256 của URL nguồn)
  comment/   hàng nháp bền, duyệt tay, hạn mức ngày, dry-run, dừng khẩn cấp
  reply/     nhận câu hỏi tên truyện, soạn trả lời; YouTube đọc qua API, TikTok làm tay
  publish/   kịch bản + cổng độ giống + thư mục chờ đăng + dựng video 9:16 (giọng đọc local + ffmpeg)
  web.py     trang quản lý cục bộ (xem dưới), chỉ thư viện chuẩn
  store.py   SQLite: videos, ideas, matches, drafts, rate_log, account_state
```

## Chạy
```
pip install -e .[dev] && pytest
cp .env.example .env
vnradar index-source                # một lần (và thỉnh thoảng làm mới): chỉ mục tên truyện piaotia
vnradar discover | extract | ideas | match | handoff [--jsonl F] | video | links | queue | approve <id> | stop | resume
```
**Lọc lúc quét:** radar chỉ cần truyện chữ. `discover` quét mọi độ dài (Shorts tới video nhiều giờ) và video mới của các kênh đăng truyện chữ, rồi DeepSeek xem tiêu đề, mô tả, ảnh đại diện và 3 khung hình để gán thể loại: truyện chữ, truyện tranh, phim, hoạt hình, truyện Việt, khác. Chỉ truyện chữ được giữ; video bỏ được in ra kèm thể loại. `--no-ai` chỉ lọc bằng luật (`discover/filter.py`, 0 đồng), `--keep-all` giữ hết. `vnradar genres` phân loại video đã lưu từ trước. Số đo ở [docs/PHAN-LOAI-THE-LOAI.md](docs/PHAN-LOAI-THE-LOAI.md).

**Nguồn tra truyện gốc:** `match` dùng danh mục web dịch (`VNR_CATALOG`) cộng chỉ mục rộng hơn (`VNR_INDEX`, mặc định `data/index.piaotia.jsonl`) nếu đã dựng. `index-source` chỉ đọc tên, tác giả, link ở trang liệt kê, giãn 2 giây mỗi trang, không tải chương. Truyện khớp mà chưa có trong thư viện web dịch thì thành đề xuất.

**Cho web Tìm qua video (tim-truyen):** `vnradar solve --json <link>` giải một video YouTube/TikTok và in một dòng JSON (khuôn mục 12.3 của `docs/TIM-TRUYEN-QUA-VIDEO.md` bên web); cầu nối trên PC gọi lệnh này qua `LOOKUP_SOLVER_CMD`. `vnradar export-solutions --out data/solutions.jsonl` xuất mọi video đã giải trước (chỉ video có kết quả mới hoặc đổi; `--all` để xuất hết, `--since YYYY-MM-DD` để lọc) cho `python -m app.lookup.bridge import`. Không tốn tiền trừ khi thêm `--llm` cho `solve`. Xem [docs/TIM-QUA-VIDEO.md](docs/TIM-QUA-VIDEO.md).

**Kho tên nhân vật (tốn tiền, chạy tay):** `vnradar characters --max-cost-usd 5 --preview 5` rồi chạy thật cùng trần. Ghi tên nhân vật chính của từng truyện vào `data/characters.jsonl` (`VNR_CHARACTERS`); `match` tự dùng để khớp tên nhân vật đọc trong video. Có trần chi cứng cộng dồn, mặc định chỉ chạy giờ thấp điểm, truyện viral làm trước. Xem [docs/KHO-TEN-NHAN-VAT.md](docs/KHO-TEN-NHAN-VAT.md).

```
`discover` mặc định chỉ lấy video 30 ngày gần đây (`--days`), ngưỡng viral 100 view/giờ (`--min-vph`; video truyện chữ thường đạt 100–900). Nó quét nhiều từ khóa (`--query`, lặp lại được), tìm Shorts trước rồi tới video dài (`--kind shorts|long|all`). Mỗi video có `Video.kind` là `short` (tối đa 3 phút, hoặc URL `/shorts/`) hay `long`, có ngưỡng viral riêng (`--min-vph-short`) và được xếp hạng riêng theo từng loại. `extract --kind shorts` chỉ lấy chữ của Shorts. `ideas --max-chunks N` giới hạn số lượt gọi DeepSeek mỗi video.
Chưa có đăng trả lời qua API (cần OAuth kênh riêng của bạn).

`.env` tự nạp từ thư mục đang chạy (không commit).

**Tự cập nhật trên máy Windows:** `pwsh -File .\deploy\cd.ps1 install -WithWeb` một lần; sau đó mỗi lần `main` có bản mới đã qua CI, máy tự kéo về, kiểm và quay về bản cũ nếu hỏng. Xem [docs/CD.md](docs/CD.md).

## Tra bản dịch có sẵn (trước khi cho AI dịch)
```
vnradar translations                                    # mọi truyện đã khớp tên Trung
vnradar translations --title "Tiên Nghịch" --zh 仙逆 --author "Nhĩ Căn"
vnradar translations --file data/translation-targets.jsonl   # mỗi dòng {"title_vi","title_zh","author_vi","alt_titles"}
vnradar translations --show                              # xem lại kết quả đã lưu, không gọi mạng
vnradar own-translation "Cổ Chân Nhân" --zh 蛊真人          # bạn đã có file dịch: không tra, không gắn link người khác
```
Tra trên truyenfull.live, truyenhoan.com, wetruyen.com, metruyenchu.com.vn: đọc robots.txt, giãn 3 giây mỗi lượt, không đăng nhập, gặp chặn thì bỏ trang đó. **Chỉ lưu link, số chương, tình trạng, độ tin cậy; không tải hay chép nội dung.** Trang chặn bot hoặc máy không vào được thì không tra, không né. "Chưa thấy" chỉ có nghĩa là chưa thấy trên các trang này; bản "convert" và bản dịch người cũng không được phân biệt.

`handoff` tự tra trước khi đề xuất (`--no-check` để bỏ); đề xuất ở `/admin/proposals` ghi "ĐÃ CÓ BẢN DỊCH: ..." kèm link. Kết quả nằm ở bảng SQLite `translations` (mỗi truyện một JSON, xem `TranslationCheck` trong `models.py`). Link xếp theo số chương; link "low" (trùng tên, khác tác giả) không bao giờ vào đề xuất hay trả lời.

## Lấy chữ từ video và dựng video (cài một lần)
```
pip install -e .[dev,asr,tts]
# ffmpeg và tesseract phải nằm trên PATH. Windows: winget install Gyan.FFmpeg ; scoop install tesseract
# tải vie.traineddata (tessdata_fast) vào thư mục TESSDATA_PREFIX
```
`vnradar extract` thử lần lượt: phụ đề có sẵn, rồi nhận giọng nói (10 phút đầu, video dài thêm 3 phút cuối) bằng faster-whisper (mặc định `large-v3-turbo`, tải khoảng 1,6 GB ở lần đầu; `VNR_ASR_MODEL=small` nhanh hơn nhưng hay sai tên; video không phải tiếng Việt thì đặt `VNR_ASR_LANG=` rỗng), rồi OCR chữ trên hình (video dưới 10 phút, `--no-ocr` để tắt).

```
vnradar video                                   # liệt kê ý tưởng
vnradar video "youtube:ID#0" --preview          # bản xem thử, truyện chưa đủ chương
vnradar video "youtube:ID#0" --url https://... --chapters 25     # gói chờ đăng
vnradar video --rebuild <mã thư mục>            # dựng lại sau khi sửa kịch bản trên trang quản lý
```
Kết quả nằm ở `data/publish/<mã>/video.mp4` (1080x1920). Kịch bản chỉ viết từ ý tưởng (tên, thể loại, tóm tắt tự viết), rồi so độ giống với transcript gốc; vượt 10% thì không dựng. **Lệnh không đăng gì**: bạn xem file rồi tự kéo thả vào YouTube Studio.

Giọng đọc (`--engine`): `vieneu` (mặc định nếu đã cài, VieNeu-TTS v3 Turbo, Apache-2.0) hoặc `piper` (nhanh hơn, giọng vi_VN-vais1000, dữ liệu CC BY 4.0: ghi nguồn "VAIS1000" trong mô tả video).

## Trang quản lý (chạy cục bộ)
```
vnradar web            # rồi mở http://127.0.0.1:8765  (đổi cổng: --port 9000)
```
Một lệnh, không cần cài thêm gì, không gọi API nào và không tốn tiền. Các trang (tiếng Việt):
- **Link bản dịch**: mỗi truyện tìm được kèm link đọc bản dịch Việt có sẵn (số chương, đủ bộ hay đang ra) và video viral nguồn; link trùng tên khác tác giả ghi riêng, truyện bạn đã có file thì ghi "bạn đã có file dịch". Trang chỉ hiện kết quả đã tra bằng `vnradar translations`, không tự tra.
- **Tổng quan**: truyện có link bản dịch, số video, video bị loại, ý tưởng, truyện đã khớp, đề xuất, việc chờ duyệt; truyện đã khớp và 10 video đang lên; quota, chi phí, chế độ dry-run; số liệu theo từng đợt quét.
- **Video**: mọi video đã biết (nguồn, Shorts/video dài, lượt xem, xem/giờ, ngày), hạng viral riêng từng loại, ý tưởng và kết quả khớp; lọc theo nguồn, loại, trạng thái, đợt; tìm không dấu.
- **Video bị loại**: lý do (phim, truyện tranh, truyện Việt…) và ai loại (bộ lọc lúc quét, bộ lọc hiện tại, nhãn thử nghiệm, người duyệt).
- **Truyện tìm được**: gộp theo truyện: tên Việt, tên Trung, tác giả, thể loại, đã khớp/có ứng viên/chưa khớp, độ tin cậy, video nguồn.
- **Chờ duyệt**: ý tưởng chưa tìm được truyện gốc, kèm lý do và tối đa 5 ứng viên. Chọn ứng viên, nhập tay tên Trung + URL https, hoặc loại (dùng lại `resolve`/`alias`/`dismiss`; lần sau cùng tên Việt tự khớp).
- **Đề xuất dịch**: đề xuất đã ghi ra file (radar không biết web dịch đã nhận hay chưa).
- **Bình luận**, **Video nháp**: sửa, duyệt, từ chối. Sửa kịch bản thì kiểm lại độ giống với transcript; không còn transcript hoặc độ giống cao thì phải tích ô xác nhận mới duyệt được. Thư mục chờ đăng là `VNR_PUBLISH_DIR`, mặc định `data/publish`.
- **Quota & chi phí**, **Thử nghiệm**: quota YouTube và lượt DeepSeek theo ngày, chi phí đo được của các phép thử, kết quả E1–E5.

**Số liệu của các lần chạy khác** (DB thử nghiệm, `data/experiments`, file `proposals*.jsonl`) chỉ hiện sau khi nhập:
```
vnradar import data/experiments <thư mục chứa các vnr.db hoặc proposals cũ>
```
Lệnh chỉ đọc file nguồn và ghi vào `data/history.db`. Kho này tách khỏi `vnr.db` nên `extract`/`ideas`/`handoff` không bao giờ chạy lại dữ liệu cũ, và không giữ transcript. Video bị bỏ lúc `discover` từ nay cũng được ghi vào đây.

**Duyệt chỉ là đánh dấu "đã duyệt" trong SQLite. Trang này không đăng bình luận hay video, và không gọi YouTube/DeepSeek.** Đăng thật vẫn là lệnh riêng, mặc định dry-run.

**An toàn: trang KHÔNG có đăng nhập.** Vì vậy nó chỉ bind `127.0.0.1` (từ chối `0.0.0.0` và mọi địa chỉ khác), kiểm header `Host` (chống DNS rebinding), kiểm `Origin` và mã CSRF cho mọi thao tác ghi, và escape mọi dữ liệu lấy từ video. Đừng đặt sau reverse proxy hay port-forward ra ngoài. Chi phí DeepSeek chỉ là ước tính (`VNR_LLM_COST_PER_CALL`, mặc định 0,0005 USD/lượt) vì radar chưa ghi số token.
