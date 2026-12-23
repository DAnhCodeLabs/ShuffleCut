# ShuffleCut cho Premiere Pro

Panel chạy ngay trong Premiere Pro 26.5 trở lên: cắt, chia nhỏ, xáo trộn clip trong bin và ghi vào một Sequence trống.

## Mở panel

**Cách 1, chạy từ thư mục dự án:** trong Adobe UXP Developer Tool, bấm **Add Plugin**, chọn `premiere\dist\manifest.json`, rồi **Load**.

**Cách 2, cài vào Premiere:** nhấp đúp `premiere\release\ShuffleCut-Premiere-1.1.0.ccx`. Creative Cloud sẽ chép panel vào thư mục plugin của Adobe, nằm ngoài dự án.

Sau đó mở `Window > UXP Plugins > ShuffleCut`.

## Cách dùng

1. Mở Project và tạo sẵn một Sequence **trống**.
2. Trong Project panel, chọn bin chứa video nguồn (tool đọc cả bin con).
3. Trong ShuffleCut, chọn Sequence đích rồi bấm **Phân tích**.
4. Xem tab **Kế hoạch** và **Cảnh báo**, bấm **Ghi vào Sequence**, rồi **Ghi ngay**.
5. Kiểm tra kết quả và tự lưu Project. Tool không tự lưu.

Khi đang ghi, bấm **Hủy ghi** để dừng và hoàn tác. Đừng sửa Sequence đích trong lúc này.

Log chỉ nằm trong bộ nhớ và mất khi tắt Premiere. Bấm **Lưu log…** để lưu ra file. Nếu panel là cửa sổ rời, hộp thoại lưu có thể nằm phía sau panel (lỗi đã biết của Adobe).

## Lệnh

| Lệnh | Tác dụng |
|---|---|
| `dev.bat build` | Build panel vào `dist` |
| `dev.bat qa` | Kiểm tra mã |
| `dev.bat package` | Kiểm tra rồi tạo file `.ccx` trong `release` |

Lệnh dùng Node.js trong `premiere\node` nếu có, nếu không thì dùng Node.js trên máy.

Sửa mã xong: build rồi bấm **Reload** trong UXP Developer Tool. Sửa quyền trong manifest thì phải **Unload** rồi **Load** lại.
