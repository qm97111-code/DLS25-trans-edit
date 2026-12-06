# DLS25 Editor (Android, offline)

Sửa dữ liệu DLS 25 ngay trên điện thoại, không root/Shizuku/ADB.

1. Chọn tệp: APK game (+ tùy chọn `profile.json`, `players.dat`, `teams.dat`, `teamplayerlinks.dat`, `debug.keystore`; có thể là zip/tar từ ZArchiver).
2. Nạp dữ liệu → sửa cầu thủ / đội / chuyển nhượng (chỉ là nháp).
3. Áp dụng → app dựng APK mới ký v2/v3 (+ thư mục `private/` nếu nhập đủ 4 tệp dữ liệu), rồi lưu ra Download.
4. Cài APK mới (gỡ game cũ hoặc xóa dữ liệu nếu chữ ký khác).

Build: đẩy lên GitHub, workflow `Build APK` chạy test rồi `flet build apk`; tải APK ở mục Artifacts.
Bật "Quyền truy cập mọi tệp" cho app để lưu ra Download.
