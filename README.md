# Article ingestion pipeline

Thu thập tài liệu OptiSigns từ Zendesk, chuẩn hóa Markdown và đồng bộ qua Gemini
File Search API. CLI chạy một lượt rồi thoát; GitHub Actions gọi CLI hằng ngày.

## Cài đặt và chạy local

Python 3.10+; ví dụ PowerShell với Python 3.12:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.sample .env }
.\.venv\Scripts\python.exe main.py
```

Trước khi chạy, điền `API_KEY` Gemini và `VECTOR_STORE_ID=fileSearchStores/...`
trong `.env`; ID OpenAI `vs_...` không dùng được. Nếu chưa có kho, chạy
`main.py create-store` bằng Python của `.venv`, để trống `VECTOR_STORE_ID` để
sử dụng ID đã lưu. `main.py scrape` chỉ crawl, `main.py upload` chỉ upload inventory.

Bootstrap lấy ít nhất 30 bài. Những lượt sau đọc từ watermark chồng 3.600 giây;
hash không đổi được skip. `CRAWL_MAX_PAGES=10` giới hạn trang mỗi lượt; còn backlog
thì chạy lại cùng lệnh. Log có `added`, `updated`, `skipped`, `failed` và
`discovery_pending`. Mã 0: hoàn tất; 1: lỗi/backlog; 130: Ctrl+C. Giữ cả `data/`.

## Docker và assistant

```powershell
docker build -t news-scraping .
docker run --rm --env-file .env -e DATA_DIR=/app/data --mount type=volume,source=news-scraping-data,target=/app/data news-scraping
```

Chunking: tối đa 400 token/chunk, overlap 40. API không trả số chunk trong luồng
này; log ghi rõ khi không có số liệu, không ước lượng thành kết quả embedding.
Prompt giữ nguyên theo đề: chạy `main.py configure-assistant`, rồi
`main.py ask "How do I add a YouTube video?"`. [Mẫu có nguồn](docs/sample-answer.md)
chỉ là bản biên soạn; **chưa có screenshot nghiệm thu**.

## Daily job trên GitHub Actions

[Workflow](.github/workflows/daily-sync.yml) chạy **15:30 mỗi ngày, giờ Việt Nam**,
hoặc bấm Run workflow. [Job logs và lịch sử chạy](https://github.com/phuocnguyen10051307/news_scraping/actions/workflows/daily-sync.yml).
Runner tiêu chuẩn miễn phí cho repo public; repo private chịu quota tài khoản.
Phí API Gemini tách riêng. Không cần worker/disk Render; cấu hình Render đã gỡ.

Theo [hướng dẫn triển khai](docs/cloud-deployment.md): thêm repository secrets
`API_KEY`, `VECTOR_STORE_ID`, `STATE_ENCRYPTION_KEY`; seed state local đã mã hóa
vào nhánh `pipeline-state`; chạy manual trước; đặt repository variable
`DAILY_SYNC_ENABLED=true` để bật lịch. Workflow phục hồi manifest/journal/cursor/
payload trước mỗi lượt, lưu cả khi CLI lỗi. Nếu bị cancel/mất runner trước khi
lưu xong, lượt sau dừng để đối soát, không tự dùng state cũ rồi upload lại.

Chỉ dùng một writer cho kho đã bàn giao. Không chạy local/Render song song với
Actions. Nhánh state chứa snapshot mã hóa, không dùng artifact/cache làm state
chính. Lịch GitHub có thể trễ/bỏ lượt và tự tắt sau 60 ngày không hoạt động trên
repo public; xem [giới hạn và khôi phục](docs/cloud-deployment.md).

**Trạng thái:** đã viết cấu hình, chưa push/kích hoạt/chạy xác minh bản Actions.
Chưa có run cloud hoặc screenshot mới. Theo AGENTS.md, không chạy tests,
import checks, build, ứng dụng hoặc workflow trong lượt chỉnh sửa này.
Xem [nghiệm thu](docs/acceptance-plan.md), [bằng chứng](docs/evidence/README.md),
[vận hành](docs/usage.md), [kiến trúc](docs/architecture.md), [.env.example](.env.example).
