# Thuế điện tử – Hóa đơn · Bảng kê · Tờ khai · Giấy nộp tiền

## Người dùng
1. Tải **ThueDienTu-Setup-x.y.z.exe** (mục Releases hoặc Actions → Artifacts) → chạy cài đặt (không cần quyền admin, không cần Python).
2. Mở **Thue dien tu** trên Desktop.
3. Lần đầu ứng dụng tự mở **Quản lý MST** → thêm MST + mật khẩu (lưu 1 lần, an toàn trong Windows). Thêm/sửa/xóa MST bất cứ lúc nào bằng nút "Quản lý MST".
4. Chọn MST, khoảng ngày → tab **Tải dữ liệu** → Bắt đầu tải. Xem/lọc/xuất Excel ở các tab còn lại.

- Dữ liệu tải về: `Documents\ThueDienTu\<MST>\` (đổi bằng nút "Thư mục lưu").
- Cấu hình/phiên đăng nhập: `%APPDATA%\ThueDienTu\`.
- Tờ khai/GNT dùng Microsoft Edge có sẵn trên Windows.

## Lập trình viên
- Chạy từ mã nguồn: `pip install -r requirements.txt && python server.py`
- Build bộ cài (Windows): `pip install pyinstaller` + Inno Setup 6, rồi `./build.ps1`
- Mỗi lần push lên `main`, GitHub Actions tự build + tự kiểm tra; tag `v*` tạo Release.
