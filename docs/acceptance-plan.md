# Kế hoạch nghiệm thu GitHub Actions — chưa thực hiện

Lượt chuyển Actions chỉ đọc và sửa code/cấu hình/tài liệu. Theo AGENTS.md chưa
chạy tests, import checks, build, ứng dụng, Gemini, workflow hoặc browser UI.
Các bước sau chờ yêu cầu chạy kiểm tra riêng, không ghi nhận kết quả chưa có.

## Chuẩn bị

Ghi repo, default branch, commit SHA, workflow run URL/ID và event. Dùng Gemini
store và DATA_DIR thử nghiệm riêng cho các bài fault injection; không phá kho
hoặc checkpoint đang dùng. Giữ nguyên `prompts/assistant.txt`.

| Tình huống | Điều kiện đạt / bằng chứng cần thu |
| --- | --- |
| Setup | Secrets đúng provider; seed state đầy đủ, không có plaintext key/state trên nhánh state |
| Bật lịch | Schedule bỏ qua khi DAILY_SYNC_ENABLED chưa true; manual chỉ chạy trên default branch |
| Bootstrap | Ít nhất 30 bài usable, summary completed=true, exit 0; đối chiếu remote ACTIVE |
| State qua runners | Run A rồi B: manifest/journal/cursor/payload restore; remote IDs bài không đổi giữ nguyên |
| Delta | Nguồn không đổi thì skip, remote count không tăng do trùng; nguồn thay đổi thì added/updated đúng |
| Backlog | Giới hạn trang thấp: exit 1, cursor/watermark giữ đúng; manual tiếp tục xử lý hết |
| CLI lỗi | Step save vẫn chạy, lưu pending journal; job đỏ, không ghi thành công giả |
| Timeout mềm | SIGTERM cho CLI, final record/journal lưu; step save còn thời gian; không success giả |
| Cancel/mất runner | Marker running/blocked còn lại; run sau dừng trước upload, có hướng dẫn đối soát |
| Save lỗi | Job đỏ; không bỏ checkpoint hoặc tự bắt đầu với state rỗng |
| Concurrency | Manual/schedule không ghi cùng lúc; update sai blob SHA bị từ chối |
| State/key lỗi | Thiếu snapshot, sai key, schema hỏng hoặc khác store dừng trước sync |
| Seed/restore | Seed không đè checkpoint; download không đè dữ liệu local; symlink/path lạ bị chặn |
| Lịch thật | Event schedule lúc 07:30 giờ Việt Nam, ghi giờ thực tế nếu trễ; manual không thay bằng chứng |
| Logs | Run URL thật, pipeline run ID, UTC, commit SHA, counters; không in key/token |
| Citation | Configure/ask riêng: STOP, grounding_verified=true; review nguồn, screenshot thật theo đề |

Hướng dẫn ở [cloud-deployment.md](cloud-deployment.md). Không dùng cache hoặc
artifact hết hạn làm state chính. Một writer cho store; không chạy local/Render
song song với Actions. Chưa có run cloud trong lượt chỉ chỉnh sửa này.
Giữ not_run/null cho hạng mục chưa chạy.

Lưu biên bản từ [record-template.json](evidence/record-template.json) dưới
`evidence/<UTC>-<run-id>/record.json` (gitignored), đính kèm log/response/screenshot
thật khi có. Dữ liệu local cũ và [mẫu biên soạn](sample-answer.md) không chứng
minh workflow mới đã chạy. Nếu phát hiện lỗi rồi sửa, dừng sau sửa theo AGENTS.md.
