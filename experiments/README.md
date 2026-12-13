# Phép thử E1 đến E5

Script đọc riêng, không đụng luồng chính. Chỉ đọc: không đăng, không bình luận, không tải chương truyện.
Kết quả: [docs/experiments/KET-QUA-E1-E5.md](../docs/experiments/KET-QUA-E1-E5.md).

Dữ liệu thô ghi vào `data/experiments/` (hoặc `$VNR_EXP_OUT`), thư mục này không commit.
Khoá `YOUTUBE_API_KEY` và `DEEPSEEK_API_KEY` đọc từ `.env`.

```
python experiments/e1_fetch.py --db <db đã discover> --cap 300     # mô tả + bình luận
python experiments/e1_names.py --cap-usd 0.2                       # rút tên
python experiments/e2_channels.py                                  # kênh và nhịp đăng
python experiments/e3_sites.py --limit 40                          # trang dịch Việt
python experiments/e4_fanqie.py --index <index.piaotia.jsonl>      # tên Fanqie
python experiments/e5_compare.py --db <db> --e1 data/experiments/e1_names.json \
    --e3 data/experiments/e3_sites.json --catalog <catalog.jsonl> \
    --extra-index <index.piaotia.jsonl> --unihan <thư mục Unihan>   # so ba cách
```

E5 cần `yt-dlp` trong cùng môi trường Python để lấy phụ đề.
