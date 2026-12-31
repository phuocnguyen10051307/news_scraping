# Deploy Render — đã cấu hình, chưa triển khai

Phương án hiện tại là **Render Background Worker + Persistent Disk**, một instance
ở Singapore. Cấu hình nằm trong `render.yaml`; cấu hình AWS trước đó đã được gỡ.
Không cần AWS account, AWS CLI, Terraform, ECR hay S3 backend cho phương án này.
Chưa build, deploy, bật lịch, gọi Gemini hoặc kiểm tra ứng dụng trong đợt sửa này.

## Thiết kế và lịch chạy

Render worker chạy `python -m src.entrypoints.scheduler`. Supervisor gọi nguyên
CLI `python main.py sync` trong subprocess; CLI mặc định vẫn chạy một lượt rồi
thoát. Lịch **07:00 mỗi ngày, Asia/Ho_Chi_Minh (UTC+7)** được tính bằng ZoneInfo,
không phụ thuộc timezone hệ điều hành. `tzdata` cung cấp dữ liệu múi giờ cho image
Python slim. Supervisor kiểm tra lịch mỗi 30 giây khi rảnh; không cam kết chính
xác đến giây khi platform có sự cố/redeploy.

Worker + disk là dịch vụ trả phí, chạy liên tục kể cả lúc chờ. Blueprint chọn
plan `0.5c-512mb`, disk 1 GiB; chưa benchmark RAM hoặc đo chi phí thực tế.
[Blueprint specification](https://render.com/docs/blueprint-spec),
[Background workers](https://render.com/docs/background-workers).

**Không dùng Render Cron Job:** dịch vụ cron không gắn được persistent disk.
Không có trường `schedule` cron trong Blueprint worker này; lịch thuộc supervisor
của dự án. [Giới hạn Cron Job](https://render.com/docs/cronjobs).

## State, phục hồi và chống trùng

Disk `pipeline-state` mount vào `/app/data`, cùng giá trị DATA_DIR. Giữ toàn bộ
checkpoint crawl, manifest, journal upload, Markdown theo hash, payload, resource
IDs và bằng chứng. Khi chạy trên Render, code từ chối DATA_DIR khác `/app/data`
hoặc đường dẫn không phải mount point. Kiểm tra mount point không thay thế việc
xác nhận disk thật trong Dashboard.

- `scheduler-state.json`: ngày đã hoàn tất, slot dở, attempt, retry time và run ID.
- `scheduled-runs/<run-id>.json`: giờ dự kiến/thực tế, kết quả supervisor, mã thoát
  child và đường dẫn record CLI. Kết quả timeout/shutdown có mã supervisor riêng.
- `runs/<run-id>.json`: lịch sử CLI, UTC, thời lượng, counters, tối đa 10 lỗi ứng
  dụng gần nhất và Render service/instance/commit IDs nếu có.
- `answers/`: response thật cùng native grounding và citation, giữ nguyên lịch sử.

Khóa `.scheduler.lock` giữ một supervisor, `.sync.lock` giữ một writer CLI/API/
Shell. Không unlink lock để bỏ qua writer; nâng cấp phải dừng process dùng khóa
sentinel cũ trước. Hash và journal upload hiện có vẫn quyết định skip/resume;
không tự tạo lại kho hoặc xóa state khi retry.

Nếu remote store đã có tài liệu nhưng không có manifest thành công hoặc journal
của kho đó, sync/upload dừng trước khi upload để yêu cầu khôi phục state đầy đủ.
Chốt này không chứng minh một bản backup cũ khớp toàn bộ remote: nếu restore làm
mất intent đã gửi, vẫn phải đối soát remote trước khi tiếp tục. Remote upload/xóa
không là transaction nguyên tử, có thể tạm có hai phiên bản trước cleanup.

Slot chỉ thành công khi CLI trả 0 và record trên disk xác nhận
`counts.completed=true`. Lỗi/backlog retry sau 900 giây, không đẩy ngày thành
công. Retry tiếp tục journal/cursor cũ; các lỗi cấu hình kéo dài cần người vận
hành sửa hoặc tắt lịch. Chưa đặt giới hạn số lần retry tổng cộng.

Sau restart, attempt dở được đối chiếu record CLI. Có bằng chứng thành công thì
commit slot; thiếu bằng chứng giữ `outcome_unknown` và retry sau khoảng chờ,
không bịa kết quả. Nếu tắt nhiều ngày, worker xử lý slot dở rồi slot đến hạn mới
nhất; watermark nguồn bao phủ khoảng gián đoạn, không giả lập một run cho từng
ngày đã bỏ lỡ. Lần bật đầu trước 07:00 thì chờ 07:00; bật sau 07:00 thì chạy slot
hôm đó ngay. Manual CLI run không tự đánh dấu slot lịch thành công.

Mỗi lượt bị giới hạn mặc định 6 giờ. Khi timeout hoặc Render gửi SIGTERM,
supervisor chuyển SIGTERM xuống child, chờ tối đa 20 giây rồi kill. Journal và
checkpoint vẫn dùng để resume; SIGKILL không bảo đảm có record kết thúc. Không
đặt shutdown delay riêng vì Render không cho thay delay khi gắn disk.
[Disk limitations](https://render.com/docs/disks#disk-limitations-and-considerations).

## Biến môi trường và secrets

| Biến | Giá trị / cách dùng |
| --- | --- |
| API_KEY | Key Gemini nhập ở Environment của Render; Blueprint `sync: false`, không ghi giá trị vào Git/log |
| VECTOR_STORE_ID | Kho `fileSearchStores/...` hiện tại sau khi migrate state; có thể trống nếu đã lưu trong ai-resources.json hoặc sẽ create-store rõ ràng |
| DATA_DIR | `/app/data`, phải đúng mount disk |
| SCHEDULE_ENABLED | `false` khi deploy lần đầu; `true` để kích hoạt sau khi state/kho sẵn sàng |
| SCHEDULE_TIMEZONE | `Asia/Ho_Chi_Minh` |
| SCHEDULE_AT | `07:00`, định dạng HH:MM |
| SCHEDULE_RETRY_SECONDS | `900`, hợp lệ 60..86400 |
| SCHEDULE_RUN_TIMEOUT_SECONDS | `21600`, hợp lệ 60..86400 |
| AI_MODEL | Chỉ cho configure-assistant/ask; dùng cấu hình hiện có hoặc model được tài khoản hỗ trợ |
| Các biến Python còn lại | Xem .env.example/.env.sample; không đổi website/locale/kho khi dùng lại cùng state |

PIPELINE_RUN_ID do supervisor cấp cho child để nối log và file bằng chứng;
không tự đặt. Render service/instance/commit IDs được ghi theo allowlist, không
serialize toàn bộ environment. API key thật và file `.env` vẫn được giữ local,
không sửa hoặc đưa vào image. `sync: false` yêu cầu nhập lúc tạo Blueprint và
cho phép giữ các chỉnh sửa Dashboard về sau.
[Environment variables and secrets](https://render.com/docs/configure-environment-variables).

## Các bước triển khai tiếp theo — chưa thực hiện

1. Kết nối Render và cấp quyền cho repo GitHub
   `phuocnguyen10051307/news_scraping`. Các thay đổi hiện ở workspace, chưa push;
   Render không thấy code local cho đến khi commit/push nhánh được chọn. Chọn
   workspace có billing cho worker và disk; không cần tạo dịch vụ AWS.
2. Khi được yêu cầu kiểm tra/build/deploy riêng, dùng New → Blueprint từ repo và
   file `render.yaml`. Điền API_KEY, VECTOR_STORE_ID và **SCHEDULE_ENABLED=false**.
   Auto-deploy được đặt off. Tạo Blueprint vẫn build/launch worker lần đầu, nên
   không thực hiện bước này trong đợt chỉ chỉnh sửa code hiện tại.
3. Xác nhận disk 1 GiB ở `/app/data`. Trong lúc lịch tắt, chuyển **toàn bộ DATA_DIR
   cũ** bằng SSH/SCP vào disk của instance đang chạy; dừng writer cũ trước khi
   snapshot/copy. Không chuyển `.env`. Giữ cả file ẩn và đường dẫn payload.
   Không chạy trên bản state sao chép chưa nhất quán.
4. Dùng **Shell của worker đang chạy**, không dùng Render One-off Job để init,
   sync hoặc hỏi trên disk. Build/pre-deploy/one-off không truy cập được disk
   này. Nếu không dùng kho cũ, chọn kho mới rỗng và chạy `python main.py
   create-store` rõ ràng. Không tự tạo thêm kho khi đã có state cần khôi phục.
   [Shell access](https://render.com/docs/ssh), [Disk access](https://render.com/docs/disks).
5. Khi được phép chạy nghiệm thu, dùng cùng Shell và cùng DATA_DIR:

   ```sh
   python main.py sync
   python main.py configure-assistant
   python main.py ask "How do I add a YouTube video?"
   ```

   Lưu response/counters/run IDs thật. Nếu sync còn backlog/lỗi thì xử lý và
   resume trước khi gọi bước assistant. Các lệnh trên là hướng dẫn chưa chạy.
6. Đặt SCHEDULE_ENABLED=true và Save and deploy để kích hoạt. Việc đổi env có
   hiệu lực sau deploy; worker đọc cấu hình lúc khởi động. Quan sát một slot
   thật 07:00 để nghiệm thu, không lấy manual run làm bằng chứng lịch tự động.
   Muốn dừng xử lý, đặt false và deploy lại; SIGTERM sẽ ngắt child nếu đang chạy.

Nếu đổi giờ/timezone khi đã có scheduler-state, code dừng vì scope không khớp;
phải tắt worker và review checkpoint lịch trước khi chuyển cấu hình. Giữ nguyên
manifest/journal/crawl-state khi đổi lịch, không xóa toàn bộ DATA_DIR.

## Logs, bằng chứng và giới hạn

Render Logs nhận stdout/stderr JSON UTC của worker và CLI, có run ID chung cho
mỗi attempt. Filter theo run ID hoặc các event `scheduled_run_started`,
`pipeline_summary`, `upload_summary`, `run_finished`, `scheduled_run_finished`.
Worker đang live không đồng nghĩa sync thành công; xem cả checkpoint lịch và
run records. Các lỗi build/platform trước khi Python khởi động cần xem Deploys/
Events của Render. Log Dashboard có retention theo plan; export bằng chứng cần
thiết trước khi hết hạn. [Render logging](https://render.com/docs/logging).

Run/answer records không tự hết hạn; theo dõi dung lượng disk và tăng/archival
trước khi đầy. Backup disk không là bằng chứng remote Gemini đồng bộ cùng mốc;
restore cần đối soát journal và remote. Không có alarm/email/missing-run monitor
ngoài platform trong Blueprint này; cần theo dõi Logs/Events/checkpoint khi vận
hành. Chưa kiểm tra restore, timeout, restart hoặc retry bằng execution.

Không có web URL công khai cho Background Worker. Link bàn giao sẽ là trang
service, deploy và logs trong Dashboard sau khi tạo thật, kèm run ID, commit SHA,
deploy ID và đường dẫn evidence trên disk. Không dựng URL/run ID giả.

## Phần đang bị chặn

Chưa xác nhận kết nối Render/workspace, quyền GitHub của Render hoặc billing.
Chưa push code, tạo service/disk, migrate state, bật lịch hay có run cloud.
Lượt hiện tại chỉ review tĩnh và chỉnh sửa; build/launch/tests/UI chờ yêu cầu
riêng theo AGENTS.md. Không cần gửi API key hoặc token vào chat.
