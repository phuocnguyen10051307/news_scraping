# Article ingestion pipeline

Scraper Python lấy bài hỗ trợ từ Zendesk API, chuyển HTML sang Markdown và lưu
nguồn trích dẫn. Hiện đã viết phần scraper; chưa triển khai upload AI, đồng bộ
vector store hoặc daily job trên cloud. Chưa chạy kiểm tra theo yêu cầu workspace.

## Chạy cục bộ (Python 3.10+, PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.sample .env
.\.venv\Scripts\python.exe main.py
```

Không cần API key để scrape. Biến môi trường hệ thống ưu tiên hơn `.env`.
Mặc định lấy 30 bài tiếng Anh; `ARTICLE_LIMIT=0` lấy toàn bộ. `PRIORITY_QUERY=YouTube`
ưu tiên tối đa 3 bài có tiêu đề chứa YouTube để chuẩn bị câu hỏi mẫu. Nếu không
tìm được bài phù hợp hoặc không đủ số bài sạch, chương trình thoát mã 1.
Để tắt ưu tiên, đặt `PRIORITY_QUERY=`. Điều chỉnh timeout bằng `REQUEST_TIMEOUT`.

## Dữ liệu và cấu trúc

- `src/scraper.py`: tìm bài ưu tiên, phân trang, bỏ draft/trùng ID/sai locale;
  retry tối đa 3 lần cho lỗi kết nối, HTTP 429 và một số lỗi 5xx.
- `src/markdown.py`: giữ heading, code block, liên kết tương đối và ảnh; bỏ
  navigation/quảng cáo; chuyển iframe video thành link; thêm `Article URL:`.
- `data/articles/<article_id>.md`: tên ổn định khi tiêu đề thay đổi, UTF-8.
- `data/scrape-index.json`: danh sách bài của lần scrape thành công, URL, đường
  dẫn, thời gian cập nhật nguồn và SHA-256 của Markdown. Timestamp không nằm
  trong Markdown nên thay đổi timestamp đơn thuần không làm đổi hash.
- `data/manifest.json`: dành riêng cho trạng thái đã đồng bộ với AI; scraper
  không cập nhật file này. `src/change_tracker.py` và `src/uploader.py` còn là khung.

Index chỉ được thay sau khi đủ số bài; file Markdown từng bài được ghi nguyên tử.
Nếu scrape lỗi giữa chừng, một số file có thể đã đổi nhưng index vẫn là bản cũ;
uploader sau này cần kiểm tra lại hash trước khi dùng. Các file cũ ngoài danh sách
hiện tại được giữ lại; uploader phải đọc index, không upload mọi file trong thư mục.

## Bước tiếp theo: đồng bộ và cloud

Manifest cần lưu mỗi bài: `article_id`, `content_hash`, `remote_file_id`,
`vector_store_id`; chỉ bỏ qua khi hash và vector store đều khớp. Bài thay đổi:
upload bản mới, đợi xử lý thành công, gỡ bản cũ khỏi vector store, rồi chốt manifest.
Lưu cả tiến trình thay thế để retry không tạo bản trùng nếu job dừng giữa chừng.
Trên cloud, dùng volume bền vững cho `DATA_DIR`, không chỉ filesystem tạm của container;
tránh hai job ghi đồng thời. Sau đó thêm log `added/updated/skipped` và số file/chunk.

Dockerfile chạy `python main.py` một lần; khi dùng Docker, build image, truyền
`--env-file .env` và mount thư mục dữ liệu vào `/app/data`. Chưa triển khai cloud.
Trước khi nộp: bổ sung chiến lược chunking, link daily job logs và ảnh assistant
trả lời câu hỏi YouTube có citation. Không commit key; tên repo không chứa “optisigns”.

API tham khảo: [Articles](https://developer.zendesk.com/api-reference/help_center/help-center-api/articles/),
[Search Articles](https://developer.zendesk.com/api-reference/help_center/help-center-api/help_center_search/).
