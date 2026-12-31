# Pipeline thu thập và đồng bộ bài viết

Thu thập bài hỗ trợ công khai từ Zendesk, chuẩn hóa Markdown và đồng bộ vào
Gemini File Search. `python main.py` chạy **đúng một lượt**: đọc cấu hình → kiểm tra
kho đích → crawl → chuẩn hóa → so sánh hash → đồng bộ → lưu trạng thái → báo cáo
rồi thoát. CLI không có vòng lặp nền. Worker Render riêng chạy lịch có checkpoint;
xem [deploy cloud](cloud-deployment.md). Các lệnh assistant/API cũ vẫn có.

## Cài đặt và chạy trực tiếp

Cần Python **3.10+**; Docker dùng **Python 3.12**. Dùng dependencies hiện có trong
`requirements.txt`, gồm SDK Gemini được ghim `google-genai==2.33.0`.
Ví dụ tại thư mục repository, bằng PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Điền `API_KEY` và `VECTOR_STORE_ID` trong `.env`. Nếu chưa có kho, để trống
`VECTOR_STORE_ID` và chạy lệnh tạo kho **một lần**:

```powershell
.\.venv\Scripts\python.exe main.py create-store
```

Lệnh này gọi API Gemini thật và lưu tên kho vào `data/ai-resources.json`.
Pipeline dùng lại tên đã lưu nếu `VECTOR_STORE_ID` trống; không tự tạo kho khi
chạy sync. Nếu `.env` đang có một ID cũ, sửa hoặc xóa giá trị đó vì biến cấu hình
ưu tiên hơn state. ID phải có dạng `fileSearchStores/...`, không phải `vs_...`.

Chạy một lượt đầy đủ:

```powershell
.\.venv\Scripts\python.exe main.py
# Tương đương: .\.venv\Scripts\python.exe main.py sync
$LASTEXITCODE
```

Các chế độ riêng vẫn được giữ:

```powershell
# Chỉ thu thập/chuẩn hóa, không cần key hoặc kho Gemini.
.\.venv\Scripts\python.exe main.py scrape
# Đồng bộ inventory đã lưu và tiếp tục journal; không crawl lại.
.\.venv\Scripts\python.exe main.py upload
```

Một lượt đầy đủ có log `added`, `updated`, `skipped`, `failed`, `completed`, `discovery_pending`.
`added`/`updated` trong báo cáo là số bài xử lý thành công; bài lỗi tính vào
`failed`. `failed` còn tính lỗi crawl/kiểm tra inventory nên không nhất thiết
bằng số bài upload lỗi. Mã thoát **0** nghĩa là lượt hoàn tất; **1** khi còn lỗi
cấu hình, nguồn, bài hoặc lưu trạng thái; **130** khi bị Ctrl+C. Sai cú pháp CLI
trả mã 2. HTTP client, SDK client và khóa ghi được đóng/nhả khi thoát bình thường
hoặc có exception. Khóa OS được nhả khi process chết. File `.sync.lock` tồn tại
không có nghĩa là đang khóa; không xóa inode để bỏ qua khóa.

## Biến môi trường

Xem đầy đủ giá trị mẫu trong [.env.example](../.env.example); `.env.sample` được giữ
với cùng cấu hình để tương thích. Không ghi đè `.env` thật. Biến môi trường của
process ưu tiên hơn `.env`; cấu hình được đọc khi gọi lệnh.

| Biến | Mặc định / yêu cầu |
| --- | --- |
| `API_KEY` / `GEMINI_API_KEY` | Bắt buộc cho sync và các lệnh Gemini; hai giá trị nếu cùng đặt phải giống nhau |
| `AI_PROVIDER` | `gemini` |
| `VECTOR_STORE_ID` | Kho `fileSearchStores/...`; bắt buộc nếu chưa lưu tên kho trong `ai-resources.json` |
| `DATA_DIR` | `data`; lưu bền vững toàn bộ thư mục, không chỉ manifest; đường dẫn tương đối tính từ gốc repository |
| `ZENDESK_BASE_URL` | `https://support.optisigns.com`; HTTP(S) origin, không path/query/credentials |
| `ZENDESK_LOCALE` | `en-us` |
| `ARTICLE_LIMIT` | Chỉ bootstrap: `30`, ít nhất 30 hoặc `0` để lấy tất cả; không giới hạn các cửa sổ cập nhật sau đó |
| `PRIORITY_QUERY` | Chỉ bootstrap: `YouTube`; để trống để tắt ưu tiên tìm tiêu đề |
| `REQUEST_TIMEOUT` | `30` giây, phải dương |
| `CRAWL_OVERLAP_SECONDS` | `3600`; số giây đọc chồng trước watermark, không âm |
| `CRAWL_MAX_PAGES` | `10` trang danh sách mỗi lượt; `0` không giới hạn; còn trang sẽ lưu vị trí để tiếp tục |
| `AI_API_TIMEOUT` | `30` giây, phải dương |
| `AI_PROCESSING_TIMEOUT` | `600` giây cho một lần xử lý bài, phải dương |
| `AI_POLL_INTERVAL` | `2` giây giữa các lần đọc trạng thái, phải dương |
| `AI_MAX_RETRIES` | `3`, từ 0 đến 5; cho đọc và xóa idempotent, không retry mù upload |
| `AI_CHUNK_TOKENS` | `400`, từ 1 đến 512 |
| `AI_CHUNK_OVERLAP` | `40`, không âm và nhỏ hơn chunk size |
| `AI_MODEL` | `gemini-3.5-flash-lite`; dùng cho assistant, không dùng trong bước sync |

Các thông số số nguyên, thời gian, chunking, key, provider và kho đích được kiểm
tra trước khi crawl trong lượt đầy đủ. Gemini có thể tính phí khi đồng bộ/hỏi đáp.
Dùng `DATA_DIR` riêng khi đổi website nguồn, locale hoặc kho đích; định danh
hiện tại của dự án là Zendesk article ID, không gồm namespace nguồn/locale.

## Định danh, hash và manifest

- Khóa bài là **Zendesk article ID**; khóa state là **tên kho + article ID**.
  Thành công tại kho khác không khiến bài bị skip trong kho đang chọn.
- SHA-256 tính từ **đúng bytes Markdown UTF-8 sẽ upload**, gồm tiêu đề, nội dung
  sau làm sạch, URL nguồn, article ID và locale. Unicode dùng NFC, xuống dòng LF,
  khoảng trắng tiêu đề được thu gọn, locale viết thường; URL chuẩn hóa scheme,
  host và cổng mặc định, bỏ fragment nhưng giữ path/query. Khoảng trắng có ý
  nghĩa trong code và Markdown được giữ. Không hash thời gian crawl, timestamp
  nguồn `updated_at`, token upload hay thông tin vận hành.
- `added`: chưa có bản thành công trong kho đích. `updated`: hash khác bản thành
  công. `skipped`: hash không đổi, trạng thái thành công và không còn intent.
  Bài từng lỗi/incomplete phải được thử lại ngay cả khi hash bằng nhau. Việc
  khôi phục một bài đã có bản thành công được tính vào `updated`; nếu bản cũ
  cùng hash còn active thì xác minh bản đó, không upload bản trùng.
- Không xóa hoặc đánh dấu bài bị xóa chỉ vì vắng mặt trong một lượt crawl.
  Crawl giới hạn chỉ là inventory của lượt đó, không phải toàn bộ nguồn.

Các file tại `DATA_DIR`:

| File/thư mục | Mục đích |
| --- | --- |
| `articles/<id>-<hash>.md` | Markdown theo phiên bản; crawl bị ngắt không làm hỏng đường dẫn của inventory cũ |
| `scrape-index.json` | Inventory đã thu thập, hash, URL, path, lỗi từng bài và lỗi nguồn của lượt gần nhất |
| `crawl-state.json` | Watermark, cửa sổ đang đọc, trang tiếp theo, inventory/lỗi chưa hoàn tất; chỉ đẩy mốc sau khi đồng bộ thành công |
| `manifest.json` | Mỗi bài/kho: ID, hash và Document ID của **bản thành công gần nhất**, URL, `status`, `last_error` |
| `upload-state.json` | Intent theo bài: hash đang thử, token, tên file, operation/Document ID, ID bản cũ, phase, lỗi gần nhất và path payload |
| `sync-payloads/` | Snapshot bytes của các intent để tiếp tục khi nguồn đã đổi hoặc bài vắng khỏi crawl mới |
| `ai-resources.json` | Kho đã chọn/tạo và cấu hình assistant |
| `.sync.lock` | Khóa chặn nhiều process cùng sửa state/scrape |
| `answers/<run-id>-<unique-id>.json` | Câu trả lời thực tế, UTC, run ID, nguồn và metadata grounding; giữ lịch sử |
| `runs/<run-id>.json` | Mỗi lượt CLI: trạng thái, UTC, thời lượng, counters, lỗi, Render IDs nếu có |
| `scheduled-runs/<run-id>.json` | Slot lịch, attempt, thời điểm dự kiến/thực tế và kết quả supervisor |
| `scheduler-state.json`, `.scheduler.lock` | Checkpoint lịch/retry và khóa một supervisor trên disk |

Bài chưa từng thành công có `content_hash` và `remote_file_id` là `null` cho đến
khi hoàn tất. Khi thử cập nhật thất bại, hai trường này vẫn giữ bản thành công
cũ; hash đang thử nằm trong journal. Các record thành công cũ chưa có `status`
được hiểu là thành công, không cần xóa state hoặc upload lại chỉ để đổi schema.
JSON được ghi qua file tạm cùng thư mục, flush/fsync rồi atomic replace; trên
Linux còn fsync thư mục chứa file. Không tự dọn các phiên bản/snapshot cũ.

## Đồng bộ và tiếp tục sau lỗi

Intent và payload được ghi bền vững **trước khi gửi upload**. Pipeline chờ Gemini
báo `STATE_ACTIVE`, xác minh metadata của đúng bài/hash/token rồi mới ghi nhận
thành công. Với bài thay đổi, bản cũ được giữ trong lúc upload/index bản mới.
Sau khi bản mới active, pipeline xóa đúng Document ID cũ rồi commit manifest.
Nếu upload/index thất bại, bản cũ vẫn còn. Nếu bước xóa chưa hoàn tất, journal
vẫn giữ cả hai ID để lượt sau tiếp tục cleanup, không upload lại bản mới.

Gemini không cung cấp transaction nguyên tử cho upload và xóa trong cơ chế
này: có thể tạm tồn tại hai phiên bản giữa lúc bản mới active và cleanup xong,
đặc biệt nếu process bị ngắt. Sau khi xóa cũ nhưng chưa commit được state, bản
mới vẫn active và journal cho phép hoàn tất commit ở lượt sau. Đây là giới hạn
của thao tác thay thế qua nhiều yêu cầu remote, không phải cập nhật nguyên tử.

Lỗi từng bài được lưu và các bài độc lập tiếp tục xử lý. Lỗi lưu state khiến
lượt dừng để giữ khả năng đối soát. Bootstrap chưa đủ/lỗi giữa chừng vẫn công bố
inventory phần đã lấy được và đồng bộ các bài hợp lệ; mã thoát vẫn khác 0.

Sau khi sửa nguyên nhân lỗi, chạy lại **cùng lệnh và cùng `DATA_DIR`/volume**:

```powershell
.\.venv\Scripts\python.exe main.py
# Hoặc chỉ tiếp tục inventory/journal hiện tại, không crawl lại:
.\.venv\Scripts\python.exe main.py upload
```

- Bài thành công không đổi được skip. Intent chưa xong được tiếp tục từ payload,
  kể cả khi bài không xuất hiện trong crawl mới. Nếu nguồn đã có hash mới hơn,
  pipeline hoàn tất intent cũ trước rồi xử lý nội dung mới nhất.
- Upload bị từ chối rõ ràng (ví dụ HTTP 429) hoặc operation/document đã thất bại
  được thử lại vào lượt sau; tài liệu staging thất bại được dọn trước khi thử.
- Nếu mất phản hồi upload/operation, pipeline tìm lại bằng tên file và đối chiếu
  metadata. Khi chưa xác định duy nhất một kết quả, bài vẫn báo lỗi và sẽ đối
  soát lại ở lượt sau; không gửi lại mù để tránh trùng. Nếu trạng thái mơ hồ kéo
  dài, đối soát operation/tài liệu theo journal trước khi can thiệp riêng intent
  đó; không xóa toàn bộ manifest/journal hoặc tạo lại kho.
- Journal từ phiên bản cũ thiếu payload được bổ sung snapshot nếu bytes hiện tại
  vẫn khớp hash/URL. Nếu không còn bytes cũ thì phải đối soát riêng intent đó;
  pipeline giữ journal và báo lỗi, không đoán lại nội dung.
- `upload` vẫn báo lượt chưa hoàn tất nếu inventory còn ghi lỗi crawl/chuẩn hóa.
  Chạy lại lượt đầy đủ để lấy inventory mới sau khi sửa lỗi nguồn.
- Không xóa `.sync.lock`: phiên bản mới giữ inode và dùng khóa OS, tự nhả khi
  process chết. Nếu báo busy, chờ writer cũ kết thúc rồi
  retry. Lần nâng cấp đầu phải dừng toàn bộ process dùng cơ chế khóa cũ trước
  khi chạy phiên bản mới. Giữ manifest, journal, payload và resource IDs.

## Docker: một lượt rồi thoát

Dockerfile dùng `python:3.12-slim`, cài `requirements.txt` và mặc định chạy
`python main.py`. Chỉ copy mã nguồn, dependencies và prompt; `.env` thật, secrets,
Git, virtualenv và dữ liệu cục bộ không được đưa vào image. Container không chạy
server hoặc scheduler. Các lệnh sau là hướng dẫn cho người vận hành:

```powershell
docker build -t news-scraping .
docker volume create news-scraping-data
```

Dùng kho đã khai báo trong `.env`, hoặc tạo kho một lần bằng cùng volume:

```powershell
docker run --rm --env-file .env -e DATA_DIR=/app/data --mount type=volume,source=news-scraping-data,target=/app/data news-scraping python main.py create-store
```

Chạy một lượt; lặp lại chính lệnh này để tiếp tục sau lỗi:

```powershell
docker run --rm --env-file .env -e DATA_DIR=/app/data --mount type=volume,source=news-scraping-data,target=/app/data news-scraping
$LASTEXITCODE
```

`-e DATA_DIR=/app/data` ghi đè `DATA_DIR=data` trong env-file, bảo đảm đúng mount.
Volume giữ **toàn bộ** manifest/journal/payload/resource IDs dù container bị xóa.
Không xóa volume khi cần tiếp tục; không chạy đồng thời nhiều container với cùng
volume. `.env` được truyền lúc chạy, không copy vào image.

Nếu muốn dùng lại dữ liệu đang có trên máy thay vì volume mới, mount thư mục đó:

```powershell
$pipelineData = (Resolve-Path .\data).Path
docker run --rm --env-file .env -e DATA_DIR=/app/data --mount "type=bind,source=$pipelineData,target=/app/data" news-scraping
```

Thay `.\data` nếu cấu hình trước đó dùng đường dẫn khác. Volume mới không tự có
manifest cũ: muốn tiếp tục kho cũ, dùng đúng thư mục đã đồng bộ hoặc sao chép toàn
bộ thư mục đó vào volume trước. Không chỉ chuyển riêng `manifest.json`.

## Assistant và HTTP API hiện có

Sau khi đã đồng bộ ít nhất một bài thành công, có thể dùng các lệnh cũ:

```powershell
.\.venv\Scripts\python.exe main.py configure-assistant
.\.venv\Scripts\python.exe main.py ask "How do I add a YouTube video?"
```

Cấu hình assistant dùng `prompts/assistant.txt`, model trong env và kho đã chọn.
Không tự cấu hình assistant trong một lượt sync. HTTP API vẫn có các endpoint
`/health`, `/status`, `/upload`, `/assistant/configure`, `/ask`, và Swagger `/docs`.
API là chế độ riêng, chỉ khởi động khi cần bằng lệnh:

```powershell
.\.venv\Scripts\python.exe -m uvicorn src.api:app --host 127.0.0.1 --port 3000
```

`POST /upload` dùng cùng logic hash/replace/resume; trả 207 nếu còn lỗi. Response
có thêm `added`, `updated`, `discovery_pending`; giữ `successful`, `failed`, `skipped`, `completed` và
`changed_unsupported` để tương thích (`changed_unsupported` hiện bằng 0).
API hiện dành cho localhost, chưa có xác thực truy cập công khai.

Xem [kiến trúc](architecture.md). Đợt chỉnh sửa này **chưa chạy test, ứng dụng,
kiểm tra import, trình duyệt tự động, development server hoặc Docker build/run**
theo yêu cầu; các lệnh trong tài liệu là hướng dẫn, không phải bằng chứng đã chạy.

Log hiện là JSON, timestamp UTC có offset và `run_id` cho toàn bộ lượt CLI.
`run_started`/`run_finished` có command, mã thoát và thời lượng;
`pipeline_summary`/`upload_summary` có `added`, `updated`, `skipped`, `failed`,
`successful`, `processed=successful+skipped`. Lỗi validation/crawl có thể được
tính trong `failed`, nên đây không phải số tài liệu remote duy nhất. Khi lỗi sớm
chưa có summary thì không suy diễn số bài bằng 0. SIGTERM trả 143 và giải phóng
context; SIGKILL không bảo đảm có log kết thúc, cần xem Deploys/Events của Render
và các record còn dở trong `runs/`, `scheduled-runs/`.

## Daily job GitHub Actions

Cloud hiện dùng `.github/workflows/daily-sync.yml`, gọi CLI một lượt lúc 07:30
giờ Việt Nam, hoặc manual từ Actions. Trước khi bật repository variable
`DAILY_SYNC_ENABLED=true`, tạo ba secrets và seed snapshot mã hóa từ DATA_DIR
local theo [runbook](cloud-deployment.md). State lưu trên nhánh `pipeline-state`,
không phải cache/artifact. Không chạy local song song sau khi bàn giao store cho
Actions. Chưa kích hoạt/chạy workflow trong lượt sửa này.

## Supervisor cũ (không dùng trong GitHub Actions)

`python -m src.entrypoints.scheduler` chạy lâu dài, gọi cùng CLI lúc 07:00
Asia/Ho_Chi_Minh. Chỉ dùng khi đã có yêu cầu launch; không tự bật trong CLI/API.
`SCHEDULE_ENABLED=false` mặc định giữ worker chờ để chuẩn bị disk/state; `true`
kích hoạt lịch. `SCHEDULE_RETRY_SECONDS=900` điều khiển retry khi lỗi/backlog,
`SCHEDULE_RUN_TIMEOUT_SECONDS=21600` giới hạn toàn lượt. Xem đầy đủ biến môi
trường, catch-up sau restart và cách migrate ở [runbook](cloud-deployment.md).
Chỉ ghi ngày thành công khi cả CLI và run record xác nhận completed.

## Thu thập thay đổi qua nhiều lượt

Lần đầu chưa có `crawl-state.json` sẽ bootstrap theo `ARTICLE_LIMIT`; manifest và
Document ID thành công cũ vẫn được giữ. Sau khi bootstrap được đồng bộ xong,
các lượt tiếp theo dùng watermark trừ `CRAWL_OVERLAP_SECONDS`, không còn bị chặn
ở 30 bài. Lượt không có thay đổi có thể hoàn tất với 0 bài.

`CRAWL_MAX_PAGES` chỉ giới hạn số trang danh sách trong một lần gọi, không giới
hạn tổng số bài của cửa sổ. Khi còn trang, summary có `discovery_pending=True`,
`completed=False`, mã thoát 1 dù `failed=0`; chạy lại `main.py` để tiếp tục.
`upload` chỉ xử lý dữ liệu đã thu thập, không đọc tiếp trang hoặc sửa lỗi nguồn.

`scrape` có thể chạy trước mà không cần Gemini, nhưng watermark chỉ được commit
sau `upload`/`sync` thành công. Snapshot một cửa sổ được giữ đến khi hoàn tất,
tránh thay inventory làm mất bài chưa upload. Giữ cả `crawl-state.json` trong
volume. Xem [quy tắc nghiệp vụ và khôi phục](incremental-crawling.md).
