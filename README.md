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

## Cloud và nghiệm thu

Cấu hình [render.yaml](render.yaml) dùng **Render Background Worker + Persistent
Disk** tại `/app/data`, một instance ở Singapore. Worker gọi CLI hiện có theo
lịch **07:00 mỗi ngày, Asia/Ho_Chi_Minh (UTC+7)**. Render Cron Job không gắn được
disk nên không dùng cho kiến trúc state dạng file này. Cấu hình AWS trước đó đã
được gỡ; không cần AWS CLI/Terraform/S3 để deploy phương án Render.

Lần deploy đầu điền `SCHEDULE_ENABLED=false`; sau khi chuyển state/chuẩn bị kho
xong mới bật `true`. Worker lưu checkpoint ngày chạy và retry sau 15 phút khi
còn lỗi/backlog; sau restart tiếp tục slot dở. Timeout toàn lượt mặc định 6 giờ.
`python main.py` vẫn chạy một lượt rồi thoát; lệnh worker riêng là
`python -m src.entrypoints.scheduler`.

Khóa OS thay khóa tạo file độc quyền; file `.sync.lock` được giữ, khóa tự nhả
khi process thoát. Log JSON dùng UTC và `run_id`, có số bài thành công/bỏ qua/lỗi,
mã thoát và thời lượng. Mỗi lượt CLI ghi `DATA_DIR/runs/<run-id>.json`; lịch ghi
`scheduled-runs/` và `scheduler-state.json` trên disk. Câu trả lời thật lưu
metadata grounding, thời gian và run ID ở `answers/`, không ghi đè bằng chứng cũ.
Pipeline chặn sync nếu kho đã có tài liệu nhưng thiếu manifest/journal tương
ứng, yêu cầu khôi phục state đầy đủ hoặc dùng kho mới rỗng.

Xem [deploy và secrets](docs/cloud-deployment.md),
[kế hoạch nghiệm thu chưa thực hiện](docs/acceptance-plan.md),
[câu trả lời mẫu có nguồn](docs/sample-answer.md),
[trạng thái bàn giao/bằng chứng](docs/evidence/README.md).
Xem thêm [kết quả rà soát theo mục tiêu](docs/implementation-review.md).
**Chưa deploy:** chưa có kết nối Render/workspace xác thực hoặc quyền GitHub
của Render; code đang ở workspace, chưa push. Cần gói worker + disk trả phí.
Chưa chạy tests, import check, build/pipeline, mở giao diện hoặc chụp ảnh;
chờ yêu cầu kiểm tra riêng theo AGENTS.md.

Hướng dẫn khác: [vận hành](docs/usage.md), [nghiệp vụ đồng bộ](docs/incremental-crawling.md),
[kiến trúc](docs/architecture.md), [biến môi trường](.env.example).
