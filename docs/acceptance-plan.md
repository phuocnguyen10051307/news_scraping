# Kế hoạch nghiệm thu Render — chưa thực hiện

Lượt chuyển Render chỉ đọc code/state/tài liệu và chỉnh sửa. Không chạy tests,
import checks, build, ứng dụng, scheduler, Gemini hoặc browser automation. Theo
AGENTS.md, sau sửa dừng và chờ yêu cầu kiểm tra riêng. Mở UI/chụp ảnh cần được cho
phép nếu phạm vi kiểm tra chỉ gồm CLI.

## Chuẩn bị

Ghi Render workspace/service/deploy/instance ID, commit SHA và disk mount thực
tế; xác nhận cùng source, locale, Gemini store và DATA_DIR. Dùng môi trường/kho
nghiệm thu riêng cho fault injection/ngắt/sửa dữ liệu; không phá journal hoặc
remote production. Giữ nguyên prompt trong prompts/assistant.txt.

| Tình huống | Cách kiểm tra khi được phép | Điều kiện đạt / bằng chứng |
| --- | --- | --- |
| Blueprint và image | Validate Blueprint, build Docker | Schema/build thành công; commit/deploy ID và log thật |
| Disk | Khởi động trên Render với/không có đúng mount | Thiếu disk phải dừng; đúng disk giữ dữ liệu sau redeploy; không dùng ephemeral filesystem |
| Khởi tạo an toàn | Deploy SCHEDULE_ENABLED=false, migrate đầy đủ state hoặc tạo kho mới rõ ràng | Chưa tự crawl/upload; manifest/journal/cursor đọc được; không dùng state rỗng với kho đã có tài liệu |
| Lịch thật | Bật true và quan sát 07:00 Asia/Ho_Chi_Minh | scheduled_for đúng +07:00, run ID nối Logs và scheduled-runs; ghi cả giờ thực tế nếu trễ |
| Bootstrap | Sync với source đủ tài liệu và scope đã xác định | Ít nhất 30 bài theo yêu cầu, completed=true, exit 0; đối chiếu remote ACTIVE và hash/IDs |
| Giữ state | Run A, redeploy worker sang instance B rồi chạy lượt tiếp | Cùng checkpoint/manifest/journal, remote IDs của bài không đổi được giữ; có bằng chứng trước/sau |
| Retry không thay đổi | Chạy lại trong điều kiện nguồn ổn định | Bài không đổi được skip; remote count/IDs không tăng do duplicate; ghi rõ thay đổi nguồn thật nếu có |
| Backlog nhiều trang | Fixture được kiểm soát với hơn 30 cập nhật, ngân sách trang thấp | Cursor giữ qua attempts; completed=false không đẩy watermark/ngày thành công; cuối cùng xử lý hết |
| Ngắt upload | Ngắt ở các phase journal trong môi trường nghiệm thu | Payload/token/operation giữ nguyên; đối soát trước re-upload; bản cũ giữ đến khi replacement active |
| Ngắt scheduler | Ngắt khi child đang chạy và sau CLI success trước commit slot | Resume pending; có record success thì khôi phục commit, thiếu record thì outcome_unknown và retry, không bịa exit code |
| Ngày chạy/retry | Trước/sau 07:00, restart cùng ngày, bỏ lỡ nhiều ngày và retry 900s | Không chạy thêm slot đã thành công; retry slot dở; catch-up mới nhất đúng watermark; không chạy trước giờ lần bật đầu |
| Khóa | Hai supervisors cùng DATA_DIR; CLI/Shell đồng thời với sync | Supervisor thứ hai bị chặn; chỉ một writer; khóa nhả sau exit mà không unlink |
| Timeout/SIGTERM | Rút timeout trong môi trường nghiệm thu, dừng service | Child nhận signal; timeout code supervisor và child phân biệt; giữ pending/journal để tiếp tục |
| Persistence lỗi | Disk đầy, JSON hỏng hoặc mất quyền ở môi trường nghiệm thu | Dừng khác 0; không ghi success giả/reset checkpoint; error/log có run ID khi đã khởi tạo được |
| Citation | Configure sau sync rồi hỏi câu bên dưới | STOP, grounding_verified=true và native supports map URL thật; đọc nguồn để xác nhận từng bước hướng dẫn |
| UI/screenshot | Chỉ khi được phép mở giao diện | Ảnh thật có câu hỏi, câu trả lời, citation; kèm UTC, response/run ID và log URL |

Lệnh manual chạy qua Shell của worker đang chạy để dùng đúng disk. Render
One-off Job/build/pre-deploy không truy cập được disk; không dùng chúng để chứng
minh giữ state. Manual sync thành công không tự commit slot của supervisor.

## Câu hỏi và citation

How do I add a YouTube video?

Mẫu đối chiếu ở [sample-answer.md](sample-answer.md) là bản biên soạn có nguồn,
không thay thế response bot thật. `grounding_verified=true` chỉ xác nhận native
supports nối được tới URL đã biết; phải review nội dung nguồn để xác nhận tính
đúng của hướng dẫn. Lưu JSON thực tế tại answers/ và log run tương ứng.

Nếu dùng Swagger local để chụp ảnh, cần state snapshot nhất quán/cùng store và
được phép khởi động API/mở UI. Worker Render không cung cấp UI công khai; không
mở API chưa có auth lên Internet chỉ để chụp ảnh. Không tạo UI/ảnh giả.

## Ghi bằng chứng

Copy [record-template.json](evidence/record-template.json) vào
`evidence/<UTC>-<run-id>/record.json` (root evidence được gitignore), điền thời
điểm UTC và local, IDs thật, deployment/log URLs, counts/remote IDs trước-sau,
response/screenshot path khi có. Có thể lưu bản trên disk hoặc kho evidence đã
được cấp quyền. Bước chưa chạy giữ not_run/null và lý do cụ thể.

State local có 30 manifest records và response YouTube cũ được đọc trong review,
nhưng chưa xác minh remote và response cũ thiếu run ID/timestamp. Không coi chúng
hay scrape-audit.json cũ là bằng chứng phiên bản Render mới đã chạy thành công.
Nếu phát hiện lỗi rồi sửa code, dừng sau chỉnh sửa và chờ yêu cầu kiểm tra phù
hợp trước khi chạy lại.
