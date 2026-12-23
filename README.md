# ShuffleCut

Cắt, chia nhỏ và xáo trộn clip, rồi ghi vào một Timeline/Sequence trống. Có hai bản độc lập, cùng giao diện và cùng quy tắc:

| Bản | Chạy trong | Hướng dẫn |
|---|---|---|
| [`davinci/`](davinci/README.md) | DaVinci Resolve, dạng script trong menu | Python, tkinter |
| [`premiere/`](premiere/README.md) | Adobe Premiere Pro 26.5+, dạng panel UXP | TypeScript |

## Quy tắc dựng

1. Cắt 1 giây ở mỗi đầu clip.
2. Bỏ clip còn dưới 5 giây.
3. Giữ nguyên clip dưới 20 giây; clip dài hơn được chia đều thành đoạn 10–20 giây.
4. Xáo trộn toàn bộ, hai đoạn cùng clip không đứng liền nhau.

Tool chỉ ghi vào Timeline/Sequence trống do bạn chọn, tự kiểm tra lại sau khi ghi, hoàn tác nếu lỗi và không bao giờ tự lưu Project.

## Sau khi tải mã nguồn về

```powershell
.\davinci\dev.bat setup    # Tạo Python riêng trong davinci\python (cần Python 3.14 trên máy)
.\davinci\dev.bat menu     # Thêm ShuffleCut vào menu Scripts của Resolve
.\premiere\dev.bat build   # Build panel vào premiere\dist (cần Node.js trên máy)
```
