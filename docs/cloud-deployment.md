# Daily job trên GitHub Actions

Phương án hiện tại thay Render trả phí bằng workflow
[daily-sync.yml](../.github/workflows/daily-sync.yml). Runner Ubuntu tiêu chuẩn
chạy CLI `python main.py sync` một lượt, **15:30 mỗi ngày giờ Việt Nam**
(`30 8 * * *` UTC), tránh thời điểm đầu giờ đông tải. Có nút Run workflow để
chạy thủ công. Không chạy supervisor lâu dài, không cần worker/disk Render.

Các lệnh dưới đây là hướng dẫn cho người vận hành, **chưa được thực thi trong
lượt chỉnh sửa này**. Không tự tests/build/launch/workflow theo AGENTS.md.

## Chi phí và phạm vi

- Runner tiêu chuẩn miễn phí với repo public; repo private dùng hạn mức miễn
  phí của tài khoản. Kiểm tra Billing trước khi bật; không bật runner lớn hoặc
  tăng giới hạn trả phí. [GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions).
- Không upload artifact snapshot mỗi ngày, không phụ thuộc cache state. Chỉ
  cache pip để giảm thời gian cài dependencies. Checkpoint được commit vào một
  nhánh Git riêng nên vẫn cần theo dõi kích thước repo khi chạy lâu dài.
- Gemini File Search/model vẫn có chính sách phí riêng; hosting miễn phí không
  đồng nghĩa API miễn phí. [File Search pricing](https://ai.google.dev/gemini-api/docs/file-search#pricing).
- GitHub Actions là cloud runner cho batch job, không cung cấp website/AI Studio
  để chat hay chụp screenshot. Chưa có bằng chứng nghiệm thu hoặc bảo đảm điểm chấm.

## 1. Đưa cấu hình lên GitHub

Commit/push các thay đổi lên nhánh mặc định `main`. Workflow chỉ nhận schedule
và workflow_dispatch, không chạy khi push hoặc pull request. Chưa đặt biến
`DAILY_SYNC_ENABLED` thì schedule bị bỏ qua; manual vẫn được phép.

Nếu đã tạo dịch vụ Render, tắt lịch và dừng writer đó trước khi seed. Gỡ file
Render trong repo không xóa dịch vụ/disk đã tạo trên tài khoản Render hoặc dừng
phí của chúng; phải xử lý dịch vụ đã tạo trong dashboard Render.

## 2. Tạo secrets và chuẩn bị state local

Trên repo: Settings → Secrets and variables → Actions → Secrets:

| Secret | Giá trị |
| --- | --- |
| `API_KEY` | Key Gemini đang dùng; không dùng key OpenAI |
| `VECTOR_STORE_ID` | Tên kho Gemini `fileSearchStores/...` đang có state local |
| `STATE_ENCRYPTION_KEY` | Fernet key tạo một lần ở bước dưới, giữ nguyên cho các lượt sau |

ID `vs_...` trong cấu hình Render cũ thuộc OpenAI, không phải kho Gemini. Đọc ID
thực tế trong `data/ai-resources.json`. Không đăng key/token vào chat hoặc commit.

Để seed từ máy Windows, cần GitHub CLI (`gh`) đã đăng nhập đúng tài khoản với
quyền đọc/ghi Contents của repo. Các lệnh này chỉ chuẩn bị/publish state, không
scrape, không upload hoặc tạo kho Gemini. Dừng mọi CLI/API local đang ghi `data`
trước khi làm; giữ nguyên cả payload và crawl checkpoint.

Chạy nhóm lệnh đầu tiên **một lần** để tạo key mã hóa, lưu bản local trong thư
mục gitignored và tạo secret. Nếu file key đã có thì dùng lại, không ghi đè:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-actions.txt
gh auth login
$env:GITHUB_REPOSITORY = 'phuocnguyen10051307/news_scraping'
$env:GH_TOKEN = gh auth token
$env:VECTOR_STORE_ID = (Get-Content -Raw -Encoding utf8 .\data\ai-resources.json | ConvertFrom-Json).vector_store_id
New-Item -ItemType Directory -Force .\.actions-state | Out-Null
if (!(Test-Path .\.actions-state\encryption-key.txt)) {
    .\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())" | Set-Content -Encoding ascii .\.actions-state\encryption-key.txt
}
$env:STATE_ENCRYPTION_KEY = (Get-Content -Raw .\.actions-state\encryption-key.txt).Trim()
$env:STATE_ENCRYPTION_KEY | gh secret set STATE_ENCRYPTION_KEY
$env:VECTOR_STORE_ID | gh secret set VECTOR_STORE_ID
.\.venv\Scripts\python.exe scripts/actions_state.py seed --data-dir .\data
Remove-Item Env:GH_TOKEN
Remove-Item Env:STATE_ENCRYPTION_KEY
```

Kiểm tra từng lệnh thành công trước khi chạy lệnh kế tiếp. Giữ bản key local
an toàn; GitHub không cho đọc ngược secret. Khi chạy lại, dùng key cũ, không đổi
secret trong khi checkpoint còn mã hóa bằng key cũ. Điền `API_KEY` trực tiếp ở
GitHub. Script không đọc/copy `.env` hoặc key Gemini vào snapshot.

Script tạo nhánh `pipeline-state` từ nhánh mặc định và chỉ commit checkpoint
đã mã hóa tại `.pipeline/checkpoint.json`. Seed từ chối ghi đè checkpoint đã có.
Không bật lịch nếu seed thất bại. Nếu repo có rule cấm tạo nhánh hoặc ghi trực
tiếp lên nhánh state, cho phép bot ghi riêng nhánh đó, giữ bảo vệ `main`.

Chưa có local state thì phải tạo kho Gemini/local resources theo hướng dẫn
local trước. Workflow không tự tạo store mới hoặc tự xóa dữ liệu cũ để chạy được.

## 3. Chạy manual và bật lịch

1. Settings → Actions → General: cho phép GitHub Actions và các action chính
   thức `actions/checkout`, `actions/setup-python`. Workflow yêu cầu Contents
   write để lưu state; chính sách tổ chức cũng phải cho phép quyền đó.
2. Actions → **Daily article sync** → Run workflow → chọn nhánh mặc định.
3. Xem bước restore, sync, save. Lượt đầu chưa thể xem là thành công nếu bước
   save checkpoint lỗi, dù upload đã xong. Summary có run ID, counters và link log.
4. CLI trả 1 khi còn backlog/lỗi. Nếu checkpoint lưu thành công và phase ready,
   chạy lại manual để tiếp tục cùng journal/cursor, không tạo kho hoặc xóa state.
5. Khi manual hoàn tất, tạo repository variable (tab Variables)
   **`DAILY_SYNC_ENABLED=true`**. Bỏ biến hoặc đặt `false` để tắt những lịch sau.
   Tắt biến không ngắt run đang hoạt động; nên chờ run đó lưu state xong.
6. Quan sát một lượt có event **schedule** thật để chứng minh daily job. Manual
   run không chứng minh trigger lịch. Lưu URL run, UTC, SHA commit và run ID.

[Workflow và logs](https://github.com/phuocnguyen10051307/news_scraping/actions/workflows/daily-sync.yml).
GitHub có thể delay/bỏ lịch khi đông tải; schedule chỉ trên default branch và
repo public không hoạt động 60 ngày sẽ bị tự tắt. Không cam kết đúng phút hoặc
catch-up mọi ngày bị lỡ; watermark tiếp tục từ cửa sổ đã hoàn tất gần nhất.
[Scheduled workflow limits](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).

## State và lỗi giữa các lượt

`scripts/actions_state.py` dùng Fernet từ thư viện cryptography. Chỉ snapshot
các JSON nghiệp vụ đã liệt kê và Markdown/payload/answer/run records; loại
`.env`, log thô, lock và symlink. Snapshot nén giới hạn 8 MiB (file nghiệp vụ
cộng tối đa 20 MiB), phù hợp bài nhỏ, không thay object storage cho hệ thống lớn.
Khóa phải giữ bí mật ngay cả khi repo public; Contents nhánh state chỉ có
ciphertext. Thời điểm và lịch sử commit vẫn công khai.
[Fernet](https://cryptography.io/en/latest/fernet/).

Luồng mỗi run:

1. Tải checkpoint, xác thực/giải mã, kiểm tra repo và store, phục hồi DATA_DIR
   mới. Không có snapshot thì dừng, không tự bắt đầu với state rỗng.
2. Commit phase `running` trước khi gọi CLI. SHA file là điều kiện cập nhật để
   chặn ghi đè snapshot đã thay đổi. GitHub concurrency giữ một workflow writer.
3. CLI có tối đa 20 phút; timeout gửi SIGTERM, chờ 30 giây rồi kill. Job tối đa
   30 phút để dành thời gian lưu state. Không tự retry liên tục để tránh tăng usage.
4. Nếu CLI kết thúc bình thường (kể cả trả lỗi), step save vẫn lưu journal/cursor
   hiện tại và đặt phase `ready`. CLI run record được giữ trong snapshot, log và
   summary có counters. Không suy ra zero nếu lỗi sớm chưa có counters.
5. Cancel, runner mất, job hết timeout hoặc save lỗi có thể để lại `running`.
   Nếu không có final CLI record, save đặt `blocked`. Lượt sau từ chối upload.

Remote upload và commit GitHub không phải transaction nguyên tử. Snapshot trước
lượt không chứa mọi intent phát sinh sau đó nếu runner bị mất; **không hứa
exactly-once**. Chốt `running/blocked` ngăn tự động dùng backup cũ để upload trùng.
Không dùng local/Render writer đồng thời với Actions; khóa local không khóa được
hai máy. Không xóa nhánh state để sửa lỗi. Không tự rerun job cũ sau khi đã có
lượt mới chạy; dùng Run workflow trên code mặc định hiện tại.

### Khôi phục sau gián đoạn

Tắt `DAILY_SYNC_ENABLED`. Nạp lại `GH_TOKEN`, `GITHUB_REPOSITORY` và key mã hóa
cũ vào môi trường local, rồi tải vào thư mục mới, không ghi đè `data` hiện có:

```powershell
.\.venv\Scripts\python.exe scripts/actions_state.py download --data-dir .\evidence\recovery-data
```

Lệnh in phase và checkpoint SHA; không gọi Gemini. Nếu phase running/blocked,
đối soát remote documents/operations với manifest/journal và log run bị ngắt
trước khi sync. Giữ backup các bản local, không suy ra remote bằng 30 records cũ.
Sau khi đã phục hồi DATA_DIR đầy đủ, nhất quán với remote và đúng kho, publish
bằng SHA vừa đọc để tránh đè một bản mới hơn:

```powershell
.\.venv\Scripts\python.exe scripts/actions_state.py seed --data-dir .\evidence\reconciled-data --replace-sha CHECKPOINT_SHA_DA_DOI_SOAT
```

Đây là bước khôi phục thủ công sau đối soát, không chạy tự động. Mất key thì
không thể giải mã; cần bản key/state backup. Branch history giữ snapshot cũ,
nhưng không restore bản cũ rồi sync mà chưa đối soát remote.

## Bằng chứng cần nộp

- Một URL scheduled run thật với counters added/updated/skipped và exit 0.
- Lượt chạy tiếp dùng lại remote IDs, giữ watermark/journal khi lỗi/backlog.
- Run/commit SHA, UTC, pipeline run ID; copy log cần thiết trước khi hết retention.
- Screenshot assistant trả lời câu YouTube có citation, thực hiện riêng theo đề.

Hiện mới viết cấu hình/helper/tài liệu. Chưa push, seed remote, thêm secrets,
bật lịch hoặc chạy xác minh. Không tạo link run/ID/screenshot giả.
