# Article ingestion pipeline — hướng dẫn cài đặt và sử dụng

Lấy bài hỗ trợ Zendesk, chuyển thành Markdown, upload vào Gemini File Search và
hỏi OptiBot qua CLI hoặc API. API cục bộ: **http://localhost:3000**;
Swagger để thử các endpoint: **http://localhost:3000/docs**.

**Máy hiện tại đã cài dependencies, upload 30 bài và cấu hình assistant:** xem ngay
[bước 5 — khởi động API](#5-khởi-động-api-mỗi-khi-sử-dụng). Máy mới làm từ bước 1.
Các ví dụ dùng Windows PowerShell và `DATA_DIR=data` mặc định.

## 1. Tải dự án và mở đúng thư mục

Cần Python **3.10+**, kết nối Internet và key Gemini Developer API/Google AI Studio.
Nếu dùng Git, mở PowerShell tại thư mục muốn lưu dự án rồi chạy:

```powershell
git clone https://github.com/phuocnguyen10051307/news_scraping.git news-scraping
cd news-scraping
```

Hoặc vào [repository](https://github.com/phuocnguyen10051307/news_scraping), chọn
**Code → Download ZIP**, giải nén rồi mở PowerShell tại thư mục chứa `main.py`,
`requirements.txt` và `src`. Repository riêng tư cần tài khoản có quyền truy cập.
Nếu dự án đã nằm trên máy, không clone lại; ví dụ máy hiện tại:

```powershell
cd C:\Users\admin\news-scraping
```

## 2. Cài môi trường và thư viện

Chạy tại thư mục dự án. Ví dụ dưới dùng Python 3.10; thay `-3.10` bằng phiên bản
3.11/3.12 nếu đó là bản đang cài trên máy. Không cần activate virtualenv.

```powershell
if (!(Test-Path .\.venv\Scripts\python.exe)) {
    py -3.10 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Tạo virtualenv thất bại; kiểm tra Python đã cài.' }
}
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Cài dependencies thất bại; dừng tại đây.' }
if (!(Test-Path .env)) { Copy-Item .env.sample .env }
```

SDK được ghim `google-genai==2.33.0` để hỗ trợ Python 3.10; không tự nâng lên SDK
3.x nếu vẫn dùng Python 3.10. Không copy đè `.env` đã có.

## 3. Điền cấu hình Gemini

Mở `.env` bằng trình soạn thảo và điền key của bạn vào `API_KEY`. Không gửi key
qua chat, Swagger hoặc commit lên Git. Các biến cần biết:

| Biến | Cách dùng |
| --- | --- |
| `API_KEY` | Key Gemini của bạn; có thể dùng `GEMINI_API_KEY` thay thế, tránh đặt hai key khác nhau |
| `AI_PROVIDER` | `gemini` |
| `AI_MODEL` | Mặc định `gemini-3.5-flash-lite`; cần model có hỗ trợ File Search và tài khoản được phép dùng |
| `VECTOR_STORE_ID` | Tên đầy đủ `fileSearchStores/...`; để trống trong `.env` khi muốn dùng ID lưu cục bộ |
| `DATA_DIR` | Mặc định `data`; nếu đổi, điều chỉnh đường dẫn đọc state trong các lệnh dưới |
| `ARTICLE_LIMIT` | Mặc định `30`; `0` lấy tất cả, giá trị khác phải ít nhất 30 |
| `PRIORITY_QUERY` | Mặc định `YouTube`; để trống để tắt ưu tiên tìm bài YouTube |

Xem timeout, retry và chunking trong [.env.sample](.env.sample). Scraper không cần
key AI. Biến môi trường PowerShell ưu tiên hơn `.env`; `VECTOR_STORE_ID` từ môi
trường/`.env` ưu tiên hơn ID trong `data/ai-resources.json`. ID **`vs_...` của OpenAI
không dùng được với Gemini**.

## 4. Chuẩn bị dữ liệu và assistant lần đầu

Repo không chứa `.env`, bài Markdown đã sinh hoặc state đồng bộ. Máy mới cần
thực hiện bước này; máy đã có dữ liệu và assistant có thể bỏ qua.

**Lấy tài liệu:** lệnh chỉ scrape, không tự upload hoặc hỏi AI.

```powershell
.\.venv\Scripts\python.exe main.py
if ($LASTEXITCODE -ne 0) { throw 'Scrape chưa hoàn tất; kiểm tra log trước khi upload.' }
```

Dữ liệu nằm tại `data/articles/<article_id>.md`; inventory/hash tại
`data/scrape-index.json`. Mặc định lấy 30 bài, ưu tiên tối đa 3 tiêu đề YouTube.

**Tạo kho Gemini nếu chưa có:** chạy lệnh sau, rồi lấy ID vừa lưu. Lệnh này dùng
API thật. Nếu đã có kho Gemini, bỏ khối tạo kho và điền tên kho vào `.env`.

```powershell
.\.venv\Scripts\python.exe main.py create-store
if ($LASTEXITCODE -ne 0) { throw 'Chưa tạo được kho Gemini; dừng tại đây.' }
$aiState = Get-Content .\data\ai-resources.json -Raw | ConvertFrom-Json
$env:VECTOR_STORE_ID = $aiState.vector_store_id
```

**Upload và cấu hình assistant:**

```powershell
.\.venv\Scripts\python.exe main.py upload
if ($LASTEXITCODE -ne 0) { throw 'Upload chưa hoàn tất; giữ state và kiểm tra log.' }
.\.venv\Scripts\python.exe main.py configure-assistant
if ($LASTEXITCODE -ne 0) { throw 'Cấu hình assistant thất bại; kiểm tra log.' }
```

Lần upload đầu với 30 bài hợp lệ, kết quả mong đợi là `successful=30 failed=0`.
Lần sau, cùng hash và cùng kho sẽ được bỏ qua. Assistant dùng nguyên văn
`prompts/assistant.txt` và công cụ `file_search`; cấu hình lưu cục bộ, gửi kèm
mỗi câu hỏi. Đổi model hoặc prompt thì chạy lại `configure-assistant`.

## 5. Khởi động API mỗi khi sử dụng

Mở PowerShell tại thư mục dự án. Nếu dùng kho đã lưu cục bộ, lấy lại ID để tránh
dùng nhầm ID cũ trong `.env`, rồi khởi động server:

```powershell
cd C:\Users\admin\news-scraping  # thay bằng thư mục dự án trên máy bạn
if (Test-Path .\data\ai-resources.json) {
    $aiState = Get-Content .\data\ai-resources.json -Raw | ConvertFrom-Json
    if ($aiState.vector_store_id) { $env:VECTOR_STORE_ID = $aiState.vector_store_id }
}
.\.venv\Scripts\python.exe -m uvicorn src.api:app --host 127.0.0.1 --port 3000
```

Giữ terminal mở. Vào **http://localhost:3000/docs** trên trình duyệt; nếu cần có
thể dùng **http://127.0.0.1:3000/docs**. Truy cập `/` cũng chuyển tới Swagger.
Khởi động server hoặc mở docs không tự scrape, upload hay gọi AI.
Dừng server bằng **Ctrl+C**; lần sau chỉ cần thực hiện lại bước 5.

## 6. Test bằng Swagger

Với từng endpoint, bấm **Try it out → Execute**:

| Endpoint | Cách dùng và kết quả cần xem |
| --- | --- |
| `GET /health` | Kiểm tra server; mong đợi HTTP 200 và `status: "ok"`, không gọi AI |
| `GET /status` | Đọc state cục bộ; với bộ dữ liệu đã hoàn tất, kiểm tra `synced_articles: 30` và `assistant_configured: true` |
| `POST /ask` | Nhập câu hỏi JSON bên dưới; xem `answer`, `source_urls`, `grounding_verified` |
| `POST /upload` | Chủ động upload/tiếp tục upload các bài trong index vào kho đã cấu hình |
| `POST /assistant/configure` | Cấu hình lại assistant sau upload hoặc khi đổi model/prompt |

Body mẫu cho **POST `/ask`**:

```json
{"question": "How do I add a YouTube video?"}
```

HTTP 200 xác nhận nhận được kết quả, chưa đủ chứng minh có citation. Kiểm tra
`grounding_verified=true` và URL bài gốc trong `source_urls`; cờ này xác nhận câu
trả lời đầy đủ có grounding được đối chiếu, không bảo đảm mọi nội dung đều đúng.
`data/assistant-last-response.json` lưu câu trả lời, token usage và grounding gốc.
Không nhập API key vào Swagger. Upload/index và hỏi Gemini có thể phát sinh phí.

## 7. Test bằng PowerShell hoặc dùng CLI

Giữ server ở terminal thứ nhất, mở terminal thứ hai để gọi HTTP:

```powershell
Invoke-RestMethod -Uri 'http://localhost:3000/health'
$payload = @{ question = 'How do I add a YouTube video?' } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri 'http://localhost:3000/ask' `
  -ContentType 'application/json' -Body $payload | ConvertTo-Json -Depth 20
```

Để hỏi qua CLI, không cần khởi động server; dùng cấu hình Gemini như bước 3/5:

```powershell
.\.venv\Scripts\python.exe main.py ask "How do I add a YouTube video?"
```

Không chạy nhiều lệnh AI cùng lúc hoặc scrape đồng thời upload. API và CLI dùng
chung state; nếu đang giữ lock thì yêu cầu khác bị từ chối để tránh ghi chồng.

## 8. Khi gặp lỗi và tiếp tục công việc

| Hiện tượng | Cách xử lý |
| --- | --- |
| Không tìm thấy `python.exe`, `uvicorn` hoặc SDK | Vào đúng thư mục, thực hiện lại bước 2 bằng Python trong `.venv` |
| Port 3000 đang được dùng | Dừng phiên server cũ bằng Ctrl+C trước khi khởi động lại |
| ID có tiền tố `vs_...` | Dùng kho Gemini `fileSearchStores/...`; lấy lại ID theo bước 5 |
| HTTP 207 khi upload | Xem số bài lỗi/thay đổi chưa hỗ trợ; giữ state và giải quyết lỗi rồi gọi lại upload |
| HTTP 409 | Xem `detail`: kiểm tra cấu hình assistant/kho hoặc có lệnh khác đang giữ lock |
| HTTP 422 | Gửi đúng JSON; câu hỏi không rỗng và tối đa 4.000 ký tự |
| HTTP 429 / 502 / 504 | Kiểm tra quota, quyền key/model, mạng hoặc timeout Gemini theo `detail`; không tự gửi dồn nhiều câu hỏi |
| HTTP 503 | Kiểm tra cấu hình và các file state cục bộ; không đưa bí mật vào log chia sẻ |

Sau upload bị ngắt, chạy lại `main.py upload` hoặc POST `/upload` để tiếp tục từ
`data/upload-state.json`. Không xóa toàn bộ manifest/journal hoặc tạo lại kho.
Nếu journal báo `failed` hoặc kết quả không rõ, đối soát Document/operation trước
khi bỏ riêng entry lỗi đã sao lưu. Nếu `.sync.lock` còn sau khi tiến trình chết,
chỉ bỏ lock sau khi chắc chắn không còn tiến trình đồng bộ đang chạy.

`manifest.json` chỉ ghi tài liệu sau `STATE_ACTIVE`; mỗi record có ID bài, hash,
Document ID và store ID. Giữ cả thư mục `DATA_DIR` khi chuyển máy/triển khai để
tiếp tục đúng trạng thái. Bài đổi nội dung hiện giữ bản cũ và báo chưa hỗ trợ thay
phiên bản. Chunking do Gemini thực hiện: mặc định tối đa **400 token/chunk,
overlap 40**; không tự chia theo heading/code. API không trả số chunk thì log rõ
không có số liệu, không suy diễn.

## Kiến trúc và trạng thái

Xem [tổ chức src và cách mở rộng](docs/architecture.md). Dockerfile hiện vẫn chạy
scraper một lần, chưa phải lệnh khởi động API. Chưa có change tracker thay phiên
bản, deploy cloud, daily job hoặc frontend. API hiện dành cho localhost, chưa có
xác thực truy cập công khai.

Log người dùng đã cung cấp chứng minh scrape/upload 30 bài và CLI trả lời YouTube
có nguồn ở bản trước refactor. Sau tổ chức lại `src`, chưa chạy kiểm tra import,
test suite, server hay kiểm tra endpoint. Hướng dẫn này không phải bằng chứng đã
chạy thành công ở bản hiện tại. Tài liệu tham khảo:
[Gemini File Search và chunking](https://ai.google.dev/gemini-api/docs/file-search),
[Document states](https://ai.google.dev/api/file-search/documents).
