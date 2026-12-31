# Article ingestion pipeline

Thu thập tài liệu OptiSigns từ Zendesk, chuẩn hóa Markdown và đồng bộ qua Gemini
File Search API. Mỗi lệnh chạy một lượt rồi thoát.

## Cài đặt và chạy

Python 3.10+; ví dụ PowerShell với Python 3.12:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.sample .env }
```

Điền `API_KEY` và `VECTOR_STORE_ID=fileSearchStores/...` trong `.env`. Chưa có kho
thì chạy `main.py create-store` bằng Python trong `.venv`, để trống
`VECTOR_STORE_ID` để dùng ID đã lưu. Chạy pipeline:

```powershell
.\.venv\Scripts\python.exe main.py
```

Lần đầu lấy ít nhất 30 bài. Những lần sau đọc thay đổi từ watermark, chồng 3.600
giây; hash không đổi được bỏ qua. `CRAWL_MAX_PAGES=10` giới hạn trang mỗi lượt;
còn trang thì chạy lại cùng lệnh. `ARTICLE_LIMIT=30` chỉ giới hạn bootstrap.
`main.py scrape` chỉ thu thập; `main.py upload` chỉ đồng bộ inventory đã lưu.

Log có `added`, `updated`, `skipped`, `failed`, `discovery_pending`. Mã 0: hoàn tất;
1: còn lỗi hoặc backlog; 130: Ctrl+C. Giữ toàn bộ `DATA_DIR=data` để tiếp tục.

## Docker và assistant

```powershell
docker build -t news-scraping .
docker run --rm --env-file .env -e DATA_DIR=/app/data --mount type=volume,source=news-scraping-data,target=/app/data news-scraping
```

Chunking Gemini: tối đa 400 token/chunk, overlap 40. API hiện không cung cấp số
chunk trong luồng này. Prompt OptiBot giữ nguyên theo đề; dùng
`main.py configure-assistant`, rồi `main.py ask "How do I add a YouTube video?"`.

Hướng dẫn: [vận hành](docs/usage.md), [nghiệp vụ đồng bộ](docs/incremental-crawling.md),
[kiến trúc](docs/architecture.md), [biến môi trường](.env.example).
Daily job/log công khai và screenshot AI Studio: **chưa bàn giao**.
Đợt cải thiện này chưa chạy test, ứng dụng hoặc Docker build/run theo yêu cầu.
