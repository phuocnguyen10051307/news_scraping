# Thu thập thay đổi và điều kiện hoàn tất đồng bộ

## Phạm vi

Một nguồn Zendesk công khai, một locale và một kho Gemini cho mỗi `DATA_DIR`.
Không thêm database hoặc provider. Theo yêu cầu chuyển Render, worker lịch riêng
gọi cùng lệnh CLI một lượt và giữ DATA_DIR trên Persistent Disk; xem
[runbook cloud](cloud-deployment.md). Không suy luận xóa từ bài vắng mặt,
draft, lỗi 404 hoặc mất quyền truy cập; phiên bản thành công cũ vẫn được giữ.

## Bootstrap và cửa sổ cập nhật

- Chưa có checkpoint: lấy `ARTICLE_LIMIT` bài dùng được, mặc định 30; `0` lấy toàn
  bộ lịch sử công khai. Priority search chỉ dùng lúc bootstrap. Bootstrap hữu hạn
  là tập tài liệu ban đầu, không phải lời khẳng định đã thu thập toàn bộ lịch sử.
- Có watermark: đọc danh sách sắp `updated_at` giảm dần, giữ các bài có timestamp
  lớn hơn hoặc bằng `watermark - CRAWL_OVERLAP_SECONDS`. Dừng sau trang chạm
  timestamp cũ hơn giới hạn, hoặc hết danh sách. Mốc bằng nhau vẫn được giữ.
- Watermark là thời điểm bắt đầu cửa sổ đã hoàn tất, không phải timestamp bài mới
  nhất. Thay đổi xảy ra trong lúc quét sẽ tiếp tục thuộc cửa sổ sau.
- `ARTICLE_LIMIT` không áp dụng cho các cửa sổ cập nhật. `CRAWL_MAX_PAGES` giới hạn
  số trang danh sách mỗi lần gọi (mặc định 10, 0 không giới hạn); mỗi trang yêu
  cầu tối đa 100 bài. Một cửa sổ có thể trải qua nhiều lần chạy.
- Mặc định đọc chồng 3.600 giây. Các bài đọc lại được so hash với manifest của kho
  đích; chỉ bản mới/thay đổi được upload. Lượt không có bài mới vẫn hợp lệ.

## Trạng thái bền vững

`crawl-state.json` là nguồn trạng thái của cửa sổ đang đọc: nguồn/locale/kho,
watermark thành công, thời điểm bắt đầu, giới hạn thời gian, URL trang tiếp,
những trang đã đọc, inventory tích lũy và các lỗi cần xử lý. Giới hạn bootstrap
được giữ theo cửa sổ; thay `ARTICLE_LIMIT` không tự thay phạm vi một cửa sổ dở.

Markdown theo hash được ghi trước; sau đó checkpoint được ghi nguyên tử bằng
cơ chế JSON/fsync hiện có. `scrape-index.json` được sinh từ checkpoint. Nếu bị
ngắt giữa hai lần ghi, lượt sau tái sinh index từ checkpoint, thay vì đoán tiến
độ từ index có thể cũ. Sau mỗi trang đã xử lý, URL tiếp theo được lưu cùng
inventory; trang chưa checkpoint có thể được đọc lại an toàn.

Lỗi chuẩn hóa hoặc thiếu metadata được lưu theo ID và thử lại qua endpoint bài
cụ thể, kể cả bài đã nằm ngoài khoảng đọc chồng. Mỗi lượt thử tối đa 100 ID lỗi,
xoay các ID vẫn lỗi về cuối hàng để không chặn các bài lỗi khác. Bài không có ID
hợp lệ khiến trang đó được giữ lại để đọc lại; các bài độc lập hợp lệ vẫn có thể
được đồng bộ. Nếu cursor bị từ chối với 400/404/410, lượt sau đọc lại từ đầu
cùng giới hạn thời gian và giữ inventory đã có. Lỗi nguồn hoặc cursor không
được dùng làm lý do đẩy watermark.

Snapshot của một cửa sổ được giữ đến khi mọi phiên bản trong đó hoàn tất. Nếu
nguồn thay đổi thêm trong khi upload đang lỗi, hoàn tất intent/snapshot cũ trước,
rồi lấy các thay đổi tiếp theo trong cửa sổ sau. Trang phản hồi chậm có timestamp
cũ hơn phiên bản đã thu thập không được ghi đè phiên bản mới hơn trong cửa sổ.

## Điều kiện commit

Chỉ đẩy watermark khi:

1. Đã đọc hết phạm vi cửa sổ, hoặc bootstrap đã đạt số bài yêu cầu.
2. Không còn lỗi nguồn/chuẩn hóa và đã hoàn tất priority của bootstrap.
3. Mọi bài trong inventory có hash thành công khớp trong manifest và không còn
   upload intent của bài đó ở kho đích.
4. Không còn lỗi upload/validation của lượt đang hoàn tất.

Hash/Document ID trong manifest luôn mô tả bản thành công gần nhất. Bản mới phải
active và đúng metadata trước khi xóa bản cũ; intent được giữ nếu cleanup chưa
hoàn tất. Không có transaction remote nguyên tử cho upload/xóa: có thể tạm có
hai bản. Retry tiếp tục thao tác dở thay vì upload bản mới lần nữa.

## Cách tiếp tục

```powershell
.\.venv\Scripts\python.exe main.py
```

`discovery_pending=True` nghĩa là còn phạm vi cần đọc hoặc phải đọc lại. Khi hết
ngân sách trang nhưng không có lỗi khác, `failed=0` vẫn đi cùng `completed=False`
và mã thoát 1. Chạy lại cùng lệnh, cùng `DATA_DIR`/volume. `upload` không đọc tiếp
trang hoặc thử lại lỗi nguồn; chỉ xử lý inventory/journal đã có.

`scrape` không cần Gemini và không tự đẩy watermark. Nếu đã đọc xong cửa sổ,
chạy `upload` hoặc `sync` để hoàn tất trước khi mở cửa sổ mới. Lỗi upload cũng
không làm mất inventory. Giữ cả thư mục dữ liệu khi đổi container, gồm checkpoint,
manifest, journal, payload và resource IDs; không xóa state để retry.

Repository cũ chưa có checkpoint sẽ bootstrap một lần khi chạy `sync`/`scrape`
bản mới; manifest/Document ID cũ được dùng lại để bỏ qua hash đã thành công.
Không giả lập watermark lịch sử từ thời điểm sửa file trên máy. Nếu cần lấy hết
lịch sử, chọn `ARTICLE_LIMIT=0` trước khi bắt đầu bootstrap bằng `DATA_DIR` riêng.
Đổi nguồn, locale hoặc kho phải dùng `DATA_DIR` riêng để tránh dùng nhầm mốc.

## Giới hạn và tiêu chí nghiệp vụ

Cơ chế dựa trên danh sách public có `updated_at` và phân trang đúng thứ tự của
Zendesk. Khoảng đọc chồng giảm rủi ro dữ liệu thay đổi trong khi phân trang;
không phải snapshot transaction hoặc bảo đảm tuyệt đối trước dữ liệu bị sửa
lùi timestamp, nội dung bị ẩn, hoặc độ trễ xuất hiện dài hơn khoảng đọc chồng.
Không tự xóa tài liệu khi nguồn không trả bài.

Các tình huống nghiệm thu cần có bằng chứng khi được phép chạy:

- Hơn 30 bài thay đổi: tất cả bài trong cửa sổ cuối cùng được ghi nhận, qua nhiều
  lượt nếu vượt ngân sách trang; mốc không nhảy qua phần chưa đọc.
- Không có thay đổi, timestamp bằng giới hạn, bài chỉ đổi timestamp: không tạo
  bản trùng và không yêu cầu thêm 30 bài để hoàn tất cửa sổ cập nhật.
- Ngắt trước/sau checkpoint hoặc commit upload: đọc lại hoặc tiếp tục an toàn;
  lỗi một bài không ghi hash thành công mới và không làm mất bản cũ.
- Assistant: câu hỏi có tài liệu trả lời kèm nguồn hỗ trợ; câu hỏi mơ hồ cần làm
  rõ; câu hỏi ngoài tài liệu thừa nhận thiếu thông tin. Giữ tối đa 5 bullet và
  3 nguồn theo prompt. Đây là tiêu chí nghiệm thu, chưa phải khẳng định mọi
  trường hợp đã được chứng minh hoặc được cưỡng chế bằng mã.

Đợt cải thiện này chưa chạy test, kiểm tra import, pipeline, trình duyệt tự động,
server hoặc Docker theo yêu cầu workspace.

Tham khảo: [Zendesk List Articles](https://developer.zendesk.com/api-reference/help_center/help-center-api/articles/),
[phân trang cursor và giới hạn khi dữ liệu thay đổi](https://developer.zendesk.com/documentation/api-basics/pagination/paginating-through-lists-using-cursor-pagination/).
Luồng này dùng danh sách công khai; không gọi incremental export cần quyền
agent/admin, theo [hướng dẫn incremental exports](https://developer.zendesk.com/documentation/help_center/help-center-api/understanding-incremental-article-exports/).
