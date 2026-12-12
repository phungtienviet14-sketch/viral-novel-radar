# Nối với web dịch (truyen-dich-viet)

Hai chiều, đều qua file, chạy tay ở PC có `DATABASE_URL` của web dịch. Không chiều nào gọi dịch.

1. **Danh mục + trạng thái bản dịch (web dịch -> radar).** Ở repo truyen-dich-viet:
   `python -m scripts.export_catalog --out <radar>/data/catalog.jsonl --site-url https://<tên-miền>`.
   Mỗi dòng có `title_zh, title_vi, author, blurb, site, url, novel_id, translated_chapters, web_url`.
   Radar dùng cho `vnradar match` (tra truyện gốc) và `vnradar links` (truyện nào đã dịch, link web để đưa vào trả lời/bình luận).
   Link chỉ được dùng khi `translated_chapters >= --min-chapters` (mặc định 20); chưa đủ thì trả lời trung thực không link.
   Xuất lại danh mục sau mỗi lần dịch thêm để radar thấy.
2. **Đề xuất (radar -> web dịch).** `vnradar handoff --jsonl proposals.jsonl` ghi mỗi truyện **chưa nằm trong thư viện** một dòng
   (`source_url, title_zh, title_vi, author, blurb<=300 ký tự, evidence`). Ở repo truyen-dich-viet:
   `python -m scripts.import_proposals proposals.jsonl`, rồi duyệt ở `/admin/proposals`.
   Truyện đã nằm trong thư viện không đề xuất lại; xem `vnradar links`.

Giới hạn: `catalog.jsonl` là ảnh chụp lúc xuất; radar không tự biết bản dịch mới nếu không xuất lại.
