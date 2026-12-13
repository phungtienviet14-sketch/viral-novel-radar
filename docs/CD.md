# Tự động cập nhật radar trên máy Windows (CD)

Khi một thay đổi được merge vào `main` và CI xanh, máy của bạn tự kéo bản mới về trong vòng khoảng 10 phút, cài lại phụ thuộc nếu cần, kiểm nhanh, và quay về bản cũ nếu có gì hỏng. Bạn không phải gõ `git pull` nữa.

## Cách hoạt động

Một tác vụ Task Scheduler tên `vnradar-cd` chạy `deploy\cd.ps1 run` mỗi 10 phút (và một lần khi bạn đăng nhập). Mỗi vòng:

1. **Tạm dừng?** Có file `data\deploy\PAUSE` thì không làm gì.
2. **Thư mục có đang được sửa không?** Chỉ cập nhật khi thư mục đang ở nhánh `main` và không có file đã sửa mà chưa commit. Nếu một phiên Claude Code hay chính bạn đang làm việc trong thư mục (nhánh khác, file đang sửa), vòng đó bỏ qua, không đụng gì.
3. **Có bản mới không?** `git fetch` rồi so với `origin/main`. Bản mới phải nối tiếp thẳng bản đang chạy (fast-forward); máy có commit riêng chưa lên GitHub thì bỏ qua.
4. **CI đã xanh chưa?** Hỏi GitHub các job CI của đúng commit đó (repo công khai nên không cần khoá). Phải có job `test` và mọi job đều xanh. Đang chạy thì chờ vòng sau; đỏ thì không cập nhật.
5. **Đang có lệnh vnradar chạy?** (vd. `vnradar extract` đang nghe giọng nói) thì hoãn tới vòng sau, để không đổi code giữa chừng.
6. **Cập nhật:** `git merge --ff-only`; nếu `pyproject.toml` đổi thì `pip install -e .[...]` với đúng các nhóm đang cài trên máy (`asr`, `tts`, `dev`).
7. **Kiểm nhanh:** nạp các module chính và chạy `vnradar --help`. Không gọi YouTube hay DeepSeek, không tốn tiền.
8. **Trang quản lý:** nếu bạn cài kèm tác vụ `vnradar-web`, trang được tắt mở lại và phải trả lời ở `http://127.0.0.1:8765`.
9. **Hỏng ở bước 6 đến 8:** quay về bản cũ (`git reset --hard` về commit trước, cài lại nếu cần), ghi bản hỏng vào danh sách để không thử lại, chờ bản sửa mới hơn.

Dữ liệu (`data\vnr.db`, `data\publish`, `.env`) nằm ngoài git nên không bị đụng. Radar không có migration: SQLite tự tạo bảng khi mở.

**Vì sao không dùng GitHub Actions self-hosted runner?** Repo công khai: runner trên máy nhà có thể bị PR của người lạ chạy code trên máy bạn. Kiểu "máy tự kéo" không mở cổng nào, không cần lưu khoá nào trên GitHub, và chỉ lấy code đã vào `main`.

## Cài một lần

Cần PowerShell 7 (`pwsh`). Kiểm: mở Terminal, gõ `pwsh -v`. Chưa có thì:

```powershell
winget install --id Microsoft.PowerShell --source winget
```

Trong thư mục radar trên máy (thư mục bạn đã `git clone`):

```powershell
cd <thư mục viral-novel-radar>
git checkout main
git pull
pwsh -File .\deploy\cd.ps1 install            # chỉ tự cập nhật
pwsh -File .\deploy\cd.ps1 install -WithWeb   # tự cập nhật + mở trang quản lý khi đăng nhập
```

`-IntervalMinutes 15` nếu muốn thưa hơn. Python được chọn theo thứ tự: biến môi trường `VNR_CD_PYTHON`, `.venv\Scripts\python.exe` trong thư mục repo, rồi `python` trên PATH. Nếu bạn cài radar vào một môi trường khác, đặt `VNR_CD_PYTHON` thành đường dẫn `python.exe` của môi trường đó (Cài đặt Windows > Biến môi trường).

## Dùng hằng ngày

```powershell
pwsh -File .\deploy\cd.ps1 status     # trạng thái + 15 dòng log cuối
pwsh -File .\deploy\cd.ps1 run        # chạy một vòng ngay, không chờ
pwsh -File .\deploy\cd.ps1 pause      # tạm dừng (vd. trước khi tự sửa code trên main)
pwsh -File .\deploy\cd.ps1 resume     # bật lại, xoá danh sách bản hỏng
pwsh -File .\deploy\cd.ps1 uninstall  # gỡ tác vụ
```

Log: `data\deploy\cd.log`. Trạng thái: `data\deploy\state.json`.

| Trạng thái | Nghĩa |
|---|---|
| `moi_nhat` | Đang chạy bản mới nhất |
| `da_cap_nhat` | Vừa cập nhật xong |
| `cho_ci` | Có bản mới, CI chưa xong |
| `ci_do` | Bản mới có CI đỏ, không cập nhật |
| `hoan` | Đang có lệnh vnradar chạy, để vòng sau |
| `bo_qua` | Thư mục đang ở nhánh khác hoặc có file đang sửa |
| `loi_da_quay_ve` | Bản mới hỏng khi kiểm, đã quay về bản cũ |
| `cho_ban_sua` | Đang chờ bản mới hơn bản đã hỏng |
| `tam_dung` | Có file PAUSE |
| `loi` | Vòng CD tự nó lỗi (vd. mất mạng); vòng sau thử lại |

## Giới hạn

- Máy tắt hoặc chưa đăng nhập thì không cập nhật; bật lên là vòng đầu tiên chạy ngay.
- Trang quản lý bạn tự mở bằng tay (`vnradar web`) không được khởi động lại; log nhắc bạn mở lại.
- GitHub cho máy chưa đăng nhập 60 lượt hỏi mỗi giờ; CD chỉ hỏi khi có commit mới nên dư. Có `GITHUB_TOKEN` trong biến môi trường thì CD dùng nó.
