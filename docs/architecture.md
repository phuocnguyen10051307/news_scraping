# Tổ chức mã nguồn

CLI và HTTP dùng chung `KnowledgeService`. Các package `__init__.py` không tự
đọc key hoặc gọi mạng. Domain/core không phụ thuộc điểm vào; converter không
gọi SDK, storage không biết HTTP; giao tiếp Gemini nằm ở client.

| Thành phần | Trách nhiệm |
| --- | --- |
| `main.py`, `src/entrypoints/cli.py` | One-shot sync, tham số, mã thoát và run records |
| `src/entrypoints/http/` | API/Swagger, dependency/schema, dùng chung services |
| `src/core/` | Settings, lỗi đã che nhạy cảm, JSON logging và run context |
| `src/domain/` | Article, UploadDocument, Answer, crawl/upload summary |
| `src/clients/` | Zendesk HTTP/retry và Google SDK adapter |
| `src/converters/markdown.py` | Chuẩn hóa nội dung, giữ links/headings/code và Article URL |
| `src/storage/` | Atomic JSON, inventory, watermark, manifest/journal/payload, OS locks |
| `src/services/` | Crawl, phân loại hash, upload/resume/cleanup, assistant và store |
| `.github/workflows/daily-sync.yml` | Lịch 15:30 Việt Nam/manual, một workflow writer, timeout |
| `scripts/actions_state.py` | Seed/restore/lưu snapshot mã hóa trên pipeline-state |
| `requirements-actions.txt` | Thêm thư viện Fernet cho adapter triển khai; Docker/local CLI không cần |

Luồng: `CLI/HTTP → KnowledgeService → services → clients/storage`.
`build_knowledge_service()` dựng settings và client factory ở một nơi. Module
phẳng cũ như `src/scraper.py` giữ export tương thích, không sao chép nghiệp vụ.
Giữ nguyên Gemini và prompt đề bài; chưa hỗ trợ provider thứ hai.

## Đồng bộ nghiệp vụ

`main.py` hoặc `main.py sync` chạy một lượt rồi thoát; `scrape` không cần key AI,
`upload` chỉ dùng inventory đã có. `KnowledgeService.sync()` giữ OS writer lock,
kiểm tra kho trước crawl rồi upload/resume cả journal còn dở. Cả CLI/API dùng
cùng use case, không gọi HTTP nội bộ để đồng bộ.

CrawlState giữ cửa sổ discovery, watermark, inventory tích lũy và trang tiếp
theo. Bootstrap áp dụng ARTICLE_LIMIT; lượt sau đọc thay đổi từ watermark trừ
khoảng overlap. Hết ngân sách trang trả completed=false/discovery_pending=true,
giữ cursor và watermark cho lượt sau. Cửa sổ không thay đổi có thể hoàn tất
với 0 bài. Checkpoint ràng buộc source/locale/store; dùng DATA_DIR riêng khi đổi.

Manifest ghi hash/Document ID thành công gần nhất và trạng thái lần thử mới.
Journal giữ payload bất biến, token/operation và ID cũ/mới. Sau bản mới ACTIVE,
xác minh metadata, cleanup bản cũ rồi commit. Remote không có transaction đa bước,
có thể tạm giữ hai phiên bản. Không suy ra bài bị xóa từ crawl thiếu.
Store đã có documents nhưng không có manifest/journal tương ứng sẽ bị chặn.

## Adapter GitHub Actions

Workflow gọi nguyên CLI trên Ubuntu runner. Trước sync, helper tải snapshot
Fernet từ `.pipeline/checkpoint.json` trên nhánh `pipeline-state`, kiểm tra repo/
store, restore DATA_DIR mới và commit marker running. Không có snapshot thì
phải seed local state, không tự khởi tạo với kho remote có sẵn.

Kết thúc CLI (kể cả lỗi) lưu snapshot với pending journal/cursor. Final CLI record
hợp lệ cho phép ready để retry; cancel/mất runner hoặc không có final record thì
running/blocked, lượt sau dừng để đối soát. Contents API dùng expected blob SHA
để chống ghi đè checkpoint đã thay đổi. Concurrency chặn hai workflow writers.
Đây không phải distributed lock cho local/Render: không dùng chung store với
writer khác sau khi bàn giao cho Actions.

Chỉ snapshot các JSON nghiệp vụ và thư mục Markdown/payload/answer/run đã liệt
kê, không copy `.env`, log thô hoặc symlink. State nén/mã hóa bằng thư viện,
không cache/artifact TTL. Chưa hứa exactly-once: runner mất có thể làm mất intent
mới chưa checkpoint lên GitHub; marker khiến pipeline dừng thay vì upload lại
với state cũ. Khôi phục thủ công phải đối soát remote trước.

CLI timeout 20 phút, job tối đa 30 phút; step save còn thời gian chạy khi CLI
lỗi/timeout mềm. Lịch 15:30 Việt Nam không đảm bảo chính xác hoặc catch-up nếu
GitHub bỏ lượt. Supervisor cũ `src/entrypoints/scheduler.py` và schedule-state
được giữ để tương thích, không dùng trong workflow; render.yaml đã gỡ.

## Logs, assistant và Docker

JSON log UTC/run ID dùng chung CLI/API. CLI ghi `runs/<run-id>.json` gồm counters,
mã thoát, thời lượng và GitHub/Render platform IDs theo allowlist, không dump env.
Workflow summary nối run ID với link Logs, không upload plaintext state artifact.

Assistant lưu lịch sử `answers/` và last response cùng native grounding,
timestamp/run ID. Configure/ask là lệnh riêng, daily sync không phát sinh chat.
HTTP có health/status/ask/upload/assistant configure và Swagger; dành localhost,
chưa có xác thực truy cập công khai.

Docker Python 3.12 chạy `python main.py` một lượt. Không copy secrets/state vào
image; local Docker cần volume DATA_DIR để resume. Actions chạy Python trực tiếp,
không build image trong daily job. Xem [runbook](cloud-deployment.md),
[vận hành](usage.md), [nghiệp vụ incremental](incremental-crawling.md).

Đợt sửa này chưa tests, import check, build, scraper, Gemini, app/UI hoặc workflow
theo AGENTS.md. Không ghi nhận kết quả execution khi mới viết adapter.
