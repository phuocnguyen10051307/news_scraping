# Tổ chức mã nguồn

Dự án chia theo trách nhiệm, với API HTTP và CLI dùng chung use case. Các gói
`__init__.py` chỉ mô tả gói, không tự dựng client, đọc key hoặc gọi mạng.

```text
main.py                          Điểm vào CLI giữ nguyên
src/
  core/
    config.py                    Đọc/kiểm tra cấu hình, PROJECT_ROOT
    errors.py                    Lỗi nghiệp vụ và lỗi provider đã che thông tin nhạy cảm
    logging.py                   Chính sách log chung
  domain/
    articles.py                  Article, UploadDocument
    answers.py                   GeneratedAnswer, CitationContext
    ingestion.py                 UploadCounts, UploadSummary
  clients/
    zendesk.py                   HTTP Zendesk, retry và phân trang
    gemini.py                    Google SDK, timeout/retry, chuẩn hóa câu trả lời
  converters/
    markdown.py                  Làm sạch/chuyển nội dung, giữ Article URL
  storage/
    json_files.py                Đọc JSON, ghi UTF-8 nguyên tử và fsync
    state.py                     Manifest, journal, resource IDs, process lock
    article_index.py             Chỉ lấy bài trong index, kiểm tra path/hash/URL
  services/
    knowledge.py                 KnowledgeService: điều phối chung cho các điểm vào
    scraping.py                  Scrape và lưu inventory
    ingestion.py                 Upload/resume, đợi STATE_ACTIVE rồi commit
    assistant.py                 Prompt nguyên văn, cấu hình và đối chiếu URL citation
    stores.py                    Chọn/ghi nhớ/tạo kho có journal
    change_tracker.py            Chỗ dành cho thay phiên bản, chưa triển khai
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
- Thay định dạng state: xử lý trong `storage`, cần kế hoạch migration giữ các bản
  ghi thành công. Refactor hiện tại không đổi schema hoặc tên file state.
- Thêm scheduled job sau này: gọi use case/service, giữ `DATA_DIR` bền vững và
  khóa ghi. Không gọi HTTP nội bộ chỉ để dùng lại nghiệp vụ.

Các module phẳng cũ trong `src/` giữ export tương thích, không chứa bản sao logic.
Code mới import trực tiếp các gói đúng trách nhiệm; không thêm nghiệp vụ vào các
file chuyển tiếp. Giữ chúng cho đến khi có đợt đổi import được kiểm tra riêng.

Các lệnh cũ vẫn là giao diện được duy trì:

```powershell
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe main.py upload
.\.venv\Scripts\python.exe main.py configure-assistant
.\.venv\Scripts\python.exe main.py ask "How do I add a YouTube video?"
.\.venv\Scripts\python.exe -m uvicorn src.api:app --host 127.0.0.1 --port 3000
```

HTTP giữ `/health`, `/status`, `/ask`, `/upload`, `/assistant/configure`, Swagger
`/docs` và các trường JSON hiện có. Đường dẫn `.env`, `prompts/assistant.txt`,
`DATA_DIR`, manifest, journal và resource IDs không đổi; không cần tạo kho hoặc
upload lại chỉ vì đổi cấu trúc source. Không sửa prompt hay dữ liệu đã đồng bộ.

Theo quy tắc workspace, đợt tổ chức lại này chưa chạy test, kiểm tra import, server,
scraper hay API AI. Bằng chứng CLI 30/30 và câu hỏi mẫu trước đây thuộc bản trước
refactor; cần xác nhận lại sau refactor khi người dùng cho phép chạy kiểm tra.
