# ShuffleCut cho DaVinci Resolve

Cắt, chia nhỏ, xáo trộn clip trong Media Pool và ghi vào một Timeline trống.

## Cách dùng

1. Trong Resolve, mở Project, tạo sẵn một Timeline **trống** và chọn folder chứa video trong Media Pool (tool đọc cả folder con).
2. Mở `Workspace > Scripts > ShuffleCut`.
3. Chọn Timeline đích, bấm **Phân tích**, xem tab **Kế hoạch** và **Cảnh báo**.
4. Bấm **Ghi vào Timeline**, rồi **Ghi ngay**. Khi đang ghi, nút này đổi thành **Hủy ghi**: bấm để dừng và hoàn tác.
5. Kiểm tra kết quả và tự lưu Project. Tool không tự lưu.

Log và kế hoạch nằm trong `davinci\data`. Khi báo lỗi, gửi file `data\logs\shufflecut.log`.

## Lệnh

| Lệnh | Tác dụng |
|---|---|
| `dev.bat setup` | Tạo Python riêng trong `davinci\python` (chỉ cần khi mới tải mã nguồn về) |
| `dev.bat menu` | Thêm ShuffleCut vào menu Scripts của Resolve. Chạy lại nếu bạn chuyển thư mục dự án |
| `dev.bat remove-menu` | Gỡ khỏi menu đó |
| `dev.bat test`, `dev.bat qa` | Kiểm tra mã |

## Về Python

- `davinci\python` là Python 3.14 riêng của dự án, dùng để kiểm tra mã.
- Khi mở từ menu, Resolve tự dùng Python đã cài trên máy (bản Free không cho chọn Python khác), nên máy vẫn cần có Python 3.10 trở lên, 64-bit.
- File duy nhất nằm ngoài dự án là `ShuffleCut.py` trong thư mục Scripts của Resolve, vì Resolve chỉ đọc menu ở đó.

## Giới hạn

- Clip VFR/retime, compound, multicam và Fusion generator không được hỗ trợ hoặc chưa được kiểm chứng.
- Giao diện có thể khựng ngắn khi Resolve xử lý một lệnh.
