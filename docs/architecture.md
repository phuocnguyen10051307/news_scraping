# Tổ chức mã nguồn

Dự án chia theo trách nhiệm, với API HTTP và CLI dùng chung use case. Các gói
`__init__.py` chỉ mô tả gói, không tự dựng client, đọc key hoặc gọi mạng.

```text
main.py                          CLI; mặc định chạy một lượt scrape + sync rồi thoát
src/
  core/
    config.py                    Đọc/kiểm tra cấu hình, PROJECT_ROOT
    errors.py                    Lỗi nghiệp vụ và lỗi provider đã che thông tin nhạy cảm
    logging.py                   Chính sách log chung
  domain/
    articles.py                  Article, UploadDocument
    answers.py                   GeneratedAnswer, CitationContext
    ingestion.py                 UploadCounts, UploadSummary
    crawling.py                  ArticlePage và timestamp UTC có timezone
  clients/
    zendesk.py                   HTTP Zendesk, retry và phân trang
    gemini.py                    Google SDK, timeout/retry, chuẩn hóa câu trả lời
  converters/
    markdown.py                  Làm sạch/chuyển nội dung, giữ Article URL
  storage/
    json_files.py                Đọc JSON, ghi UTF-8 nguyên tử và fsync
    state.py                     Bản thành công, trạng thái/lỗi, journal, payload, IDs và lock
    article_index.py             Chỉ lấy bài trong index, kiểm tra path/hash/URL
    crawl_state.py               Watermark, cửa sổ discovery, inventory và vị trí tiếp tục
  services/
    knowledge.py                 KnowledgeService: điều phối sync/upload và assistant
    scraping.py                  Bootstrap/cập nhật theo watermark, checkpoint từng trang
    ingestion.py                 Upload/resume, đợi STATE_ACTIVE, thay phiên bản rồi commit
    assistant.py                 Prompt nguyên văn, cấu hình và đối chiếu URL citation
    stores.py                    Chọn/ghi nhớ/tạo kho có journal
    change_tracker.py            Phân loại added/updated/skipped theo thành công của từng kho
  entrypoints/
    cli.py                       Tham số CLI, mã thoát
    cli_output.py                In câu trả lời cho CLI
    http/
      app.py                     create_app(), metadata và đăng ký router
      routes.py                  Endpoint HTTP, gọi service và serialize kết quả
      schemas.py                 Pydantic request/response của HTTP
      dependencies.py            Tạo KnowledgeService theo request
      errors.py                  Ánh xạ lỗi sang HTTP, không lộ raw SDK errors
  api.py                         Điểm vào Uvicorn giữ nguyên
  config.py, scraper.py, ...      Các import tương thích cho đường dẫn cũ
```

Luồng chính là `CLI/HTTP → KnowledgeService → use case → clients/storage`.
`domain` và `core` không phụ thuộc các điểm vào. Converter không gọi mạng;
storage không biết HTTP hay SDK Gemini. Chi tiết gọi SDK nằm trong client.
`KnowledgeService` nhận `AISettings` và một `client_factory`; việc tạo chúng tập
trung tại `build_knowledge_service()`. Điều này cho phép thay client khi cần mà
không lặp logic ở Swagger và CLI. Chưa bổ sung hỗ trợ provider thứ hai.

Khi thêm tính năng:

- Thêm endpoint: schema ở `entrypoints/http/schemas.py`, route ở `routes.py`;
  route chỉ chuyển dữ liệu và gọi service. Không ghi JSON hoặc dùng SDK tại route.
- Thêm nghiệp vụ (ví dụ change tracker): đặt trong `services`, cho cả CLI và HTTP
  gọi cùng một hàm/service. Không dùng `HTTPException`, `print()` hoặc mã thoát CLI
  trong nghiệp vụ. Dữ liệu dùng chung đặt trong `domain`.
- Đổi Gemini/Zendesk: sửa client tương ứng; giữ timeout, retry có giới hạn và lỗi
  đã che thông tin nhạy cảm. Chuẩn hóa dữ liệu trả về trước khi dùng cho hỏi đáp.
- Thêm biến môi trường: cập nhật `core/config.py`, `.env.sample` và README;
  chỉ đọc bằng các hàm load, không đưa key vào kiểu dữ liệu HTTP hoặc log.
- Thay định dạng state: xử lý trong `storage`, giữ các bản ghi thành công. Record
  cũ không có `status` được coi là thành công; record mới chưa thành công dùng
  hash/Document ID null. Không đổi tên manifest, journal hoặc resource file.
- Worker Render ở `render.yaml` chạy `entrypoints/scheduler.py`, gọi cùng CLI/use
  case, giữ DATA_DIR trên disk và khóa OS xuyên suốt lượt. Không gọi HTTP nội bộ.
  `storage/schedule_state.py` giữ slot/retry; core/config đọc cấu hình lịch.

Các module phẳng cũ trong `src/` giữ export tương thích, không chứa bản sao logic.
Code mới import trực tiếp các gói đúng trách nhiệm; không thêm nghiệp vụ vào các
file chuyển tiếp. Giữ chúng cho đến khi có đợt đổi import được kiểm tra riêng.

Các lệnh CLI:

```powershell
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe main.py sync
.\.venv\Scripts\python.exe main.py scrape
.\.venv\Scripts\python.exe main.py upload
.\.venv\Scripts\python.exe main.py configure-assistant
.\.venv\Scripts\python.exe main.py ask "How do I add a YouTube video?"
.\.venv\Scripts\python.exe -m uvicorn src.api:app --host 127.0.0.1 --port 3000
```

`main.py` không tham số và `sync` chạy một lượt đầy đủ; `scrape` chỉ lấy/chuẩn hóa,
`upload` chỉ dùng inventory/journal có sẵn. `KnowledgeService.sync()` giữ cùng
một lock xuyên suốt lượt, kiểm tra kho trước khi crawl, rồi đồng bộ cả intent cũ
không còn xuất hiện trong inventory mới. CLI vẫn one-shot. Worker riêng giữ
vòng lặp lịch 07:00 Asia/Ho_Chi_Minh và chạy CLI trong subprocess, chia sẻ run ID.
Disk giữ nguyên JSON, atomic replace/fsync, journal và payload. Khóa advisory
giữ inode; `.scheduler.lock` khóa supervisor, `.sync.lock` khóa writer của CLI/
API/Shell. Các writer phải cùng dùng phiên bản mới. Nếu remote có tài liệu mà
không có manifest/journal theo kho, sync/upload dừng trước khi ghi thêm remote.

`scheduler-state.json` chỉ đánh dấu slot thành công sau khi CLI trả 0 và có run
record bền vững với `counts.completed=true`. Chết sau commit CLI nhưng trước
checkpoint lịch thì phục hồi từ run record; thiếu bằng chứng thì giữ kết quả
unknown và retry, không tự suy ra thành công. Mỗi attempt lưu ở `scheduled-runs/`.

`CrawlState` giữ một cửa sổ discovery đang xử lý, gồm inventory tích lũy và trang
tiếp theo. `scrape-index.json` là bản chiếu của checkpoint và được tái sinh trước
upload nếu cần. Bootstrap áp dụng `ARTICLE_LIMIT`; những cửa sổ sau đọc từ
watermark trừ khoảng đọc chồng, có ngân sách trang mỗi lần gọi. Watermark chỉ
commit sau khi đọc xong và mọi phiên bản trong cửa sổ đồng bộ thành công.
Hết ngân sách trang trả `discovery_pending=true`, `completed=false`; lần gọi
`sync` tiếp theo đọc tiếp. `upload` chỉ đồng bộ phần đã có. Cửa sổ không có bài
thay đổi được phép hoàn tất với 0 bài. Checkpoint gắn với nguồn/locale/kho;
đổi scope dùng `DATA_DIR` riêng. Xem [quy tắc và khôi phục](incremental-crawling.md).

HTTP giữ `/health`, `/status`, `/ask`, `/upload`, `/assistant/configure` và Swagger
`/docs`. Response upload có thêm `added`, `updated`; giữ các trường cũ, với
`changed_unsupported=0`. Assistant/status chỉ tính record có bản thành công,
không tính những record mới đang pending/failed với hash và Document ID null.
Response upload còn có `discovery_pending` để phân biệt backlog discovery với
lỗi upload. HTTP 207 có thể xuất hiện khi hết ngân sách trang dù `failed=0`.

Manifest lưu hash/Document ID thành công gần nhất cùng trạng thái và lỗi lần thử
gần nhất. Journal giữ hash đang thử, payload bất biến, operation/token và cả ID
bản cũ/mới khi thay phiên bản. Sau khi bản mới active và xác minh metadata,
cleanup bản cũ rồi commit thành công; journal cho phép tiếp tục nếu bị ngắt
giữa các bước. Remote upload/xóa không phải transaction nguyên tử; có thể tạm
tồn tại hai phiên bản đến khi cleanup hoàn tất. Không suy luận xóa từ crawl thiếu.
Đọc JSON và ghi atomic/fsync vẫn dùng chung trong `storage/json_files.py`.

Docker dùng Python 3.12, chạy `python main.py` một lượt và dành `/app/data` cho
volume. Phải giữ cả crawl checkpoint, manifest, journal, payload và resource IDs khi đổi container.
Xem cấu hình, các giới hạn khôi phục journal cũ và lệnh vận hành trong
[README](../README.md) và [.env.example](../.env.example).

Log chung là JSON UTC. CLI tạo context `run_id`, log bắt đầu/kết thúc kể cả khi
bị SIGTERM; summary có các trường số bài để lọc trong Render Logs. CLI còn lưu
`runs/<run-id>.json` gồm UTC, platform IDs, counters và lỗi ứng dụng đã che nhạy
cảm trên persistent disk. Không giả định retention log Dashboard là vô hạn.
Câu trả lời giữ bản lịch sử ở `answers/` cùng native grounding metadata,
timestamp, run ID, response ID. Supervisor chuyển SIGTERM xuống child, chờ tối
đa 20 giây trước khi kill; lịch chưa xong được giữ để retry sau restart.
Xem [thiết kế cloud và vận hành](cloud-deployment.md).

Theo yêu cầu workspace, đợt chỉnh sửa này chưa chạy test, kiểm tra import, server,
scraper, API AI, trình duyệt tự động hoặc Docker build/run.
