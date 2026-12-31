# Rà soát theo mục tiêu trước khi chuyển Render

> Tài liệu lịch sử: phương án hiện tại đã chuyển sang GitHub Actions theo yêu
> cầu tránh phí Render. Xem [runbook mới](cloud-deployment.md) và
> [trạng thái bàn giao](evidence/README.md). Các mô tả render.yaml bên dưới
> thuộc phiên bản trước, không phải cấu hình đang triển khai.

Đây là review tĩnh theo yêu cầu người dùng, không phải báo cáo tests hoặc
end-to-end. Đã đọc README, code/config, diff các sửa đổi trước, manifest/journal
và metadata response local; áp dụng AGENTS.md từ hội thoại trước khi sửa.

## Kết luận

Các cải thiện state, chống trùng, logs và bằng chứng đúng mục tiêu. Phương án
AWS phù hợp về kỹ thuật nhưng quá nhiều bước hạ tầng/quyền cho nhu cầu hiện tại
và không được đề bắt buộc. Đã chuyển sang Render theo lựa chọn của người dùng,
gỡ cấu hình AWS và thay tài liệu bàn giao; không cần tiếp tục thiết lập AWS.

| Mục tiêu | Kết quả đọc code trước chuyển | Điều chỉnh trong lượt này |
| --- | --- | --- |
| Deploy cloud | Terraform AWS có đầy đủ thành phần nhưng chưa deploy, thao tác phức tạp | Render Blueprint một Background Worker + Disk; chưa triển khai thật |
| Lịch hằng ngày | Lịch AWS chỉ là cấu hình, chưa có lượt chạy | Supervisor gọi CLI hiện có lúc 07:00 Asia/Ho_Chi_Minh, slot/retry bền vững |
| Giữ state | JSON atomic/fsync, watermark, manifest/journal và payload đã có | Giữ toàn bộ trên /app/data; chặn Render mount sai; thêm checkpoint lịch và lịch sử run |
| Tránh trùng | Hash/token/operation hỗ trợ retry, nhưng state rỗng nối vào kho cũ có thể upload trùng | Chặn kho có tài liệu khi không có manifest thành công/journal theo kho; yêu cầu migrate đầy đủ |
| Khóa sau kill | Đã thay sentinel bằng OS advisory lock, phù hợp phục hồi | Giữ cơ chế; thêm khóa supervisor riêng, không cản child lấy writer lock |
| Log và kết quả | Log JSON/run ID có counters nhưng chỉ dựa vào log platform có retention | Lưu CLI/scheduled-run records trên disk, không suy ra zero counters khi lỗi sớm |
| Gián đoạn/treo | AWS Scheduler chỉ retry lỗi giao RunTask; lỗi container chờ hôm sau/manual | Worker retry lỗi/backlog sau 15 phút, timeout toàn lượt 6h, chuyển SIGTERM xuống child |
| Citation | URL thật đã đọc; mẫu biên soạn chưa chứng minh output bot | Giữ mẫu có nhãn rõ, kế hoạch đối chiếu native grounding và ảnh thật khi được phép |
| Tuân thủ AGENTS | Trước đó chưa tests/build/launch theo yêu cầu | Lượt này cũng dừng sau chỉnh sửa, chưa execution verification |

Sửa import SyncError và lưu lịch sử answers từ lượt trước được giữ lại. Không
đổi prompt, provider Gemini hoặc thuật toán hash/watermark của pipeline.
Worker là adapter lịch riêng; CLI/API vẫn dùng cùng KnowledgeService.

## Những điều chưa được chứng minh

- Manifest local có 30 records, journal 0 pending không chứng minh remote còn
  đúng 30 tài liệu active hoặc bản mới đã chạy. Chưa gọi provider để đối chiếu.
- Response YouTube cũ có STOP và URL nguồn nhưng thiếu run ID/timestamp và cờ
  grounding_verified của schema hiện tại; không dùng như bằng chứng mới.
- Chưa kiểm tra Blueprint schema, syntax/import, timezone trên image, quyền disk,
  locks, retry, timeout, signal hay persistence qua redeploy bằng chạy thực tế.
- Chưa có kết nối Render/workspace xác thực, code chưa push; chưa có deployment,
  lịch bật, log/run ID hoặc screenshot mới. Worker live sau deploy cũng chưa đủ
  chứng minh sync theo lịch thành công.
- Không hứa exactly-once cho remote API nhiều bước. Disk backup cũ có thể lệch
  remote; restore cần đối soát. Chưa cấu hình external missing-run alert; vận
  hành phải theo dõi platform events, logs và checkpoint.

Tiêu chí và bước chạy cần được cho phép riêng nằm trong
[acceptance-plan.md](acceptance-plan.md). Sau sửa code, dừng để người dùng quyết
định đợt kiểm tra tiếp theo; không ghi nhận kết quả chưa thực hiện.
