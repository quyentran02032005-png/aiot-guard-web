# Hệ Thống Kiểm Soát Ra Vào 2FA & Quản Lý Nhà Trọ Thông Minh

Hệ thống kiểm soát ra vào 2 lớp bảo mật (**Khuôn mặt Face ID + Vân tay**) và quản lý danh tính cư dân cho các khu nhà trọ, chung cư mini, kết hợp giữa vi điều khiển **ESP32**, thị giác máy tính **AI Face ID (ArcFace 512-D)** và máy chủ **Web Dashboard** thời gian thực.

---

## 1. Tổng Quan Hệ Thống

Hệ thống giải quyết trọn vẹn bài toán an ninh ra vào và quản lý cư dân phòng trọ:
* **Xác thực bảo mật 2 lớp (2FA)**: Kết hợp nhận diện khuôn mặt không chạm và cảm biến vân tay quang học. Cửa chỉ mở khi vân tay đặt vào khớp chính xác với danh tính khuôn mặt vừa quét.
* **Đăng ký Face ID tự động (Apple Face ID Style)**: Quét nhận diện trực tiếp trên Web Dashboard qua 5 hướng đầu (Trực diện, Trái, Phải, Ngẩng, Cúi) với bộ lọc chống rung mờ, không cần gán nhãn thủ công hay train lại mô hình.
* **Quản lý cư dân theo phòng trọ**: Đăng ký và quản lý thông tin cư dân gồm Họ tên, Năm sinh, Phòng ở, Mã vân tay và Số điện thoại.
* **Lưu vết bằng chứng & Xuất dữ liệu**: Tự động chụp và lưu ảnh bằng chứng mỗi lượt ra vào, hỗ trợ tải file bảng biểu CSV chuẩn UTF-8 hoặc đồng bộ trực tiếp lên Google Sheets cho chủ trọ.

---

## 2. Kiến Trúc Hệ Thống & Các Module Chức Năng

Hệ thống được thiết kế theo mô hình phân tầng module hóa rõ ràng:

```plaintext
[ CAMERA WEBCAM / IP ]                  [ CẢM BIẾN AS608 / SERVO / LCD ]
          │                                            │
          ▼                                            ▼
┌───────────────────────────────┐            ┌───────────────────────────────┐
│     MODULE AI VISION FACE ID  │            │     MODULE NHÚNG IOT (ESP32)  │
│ - SCRFD: Phát hiện & 5 điểm mốc│           │ - Quét vân tay AS608 (Ngắt IRQ)│
│ - Ước lượng góc Pose & Lọc mờ │            │ - Điều khiển chốt mở Servo 3s │
│ - ArcFace: Trích xuất vector  │            │ - Điều khiển LCD 1602 trạng thái│
│ - Vector DB: Cosine matching  │            │ - Giao tiếp HTTP Client/Server│
└───────────────┬───────────────┘            └───────────────┬───────────────┘
                │                                            │
                │ Nhận diện cư dân                           │ Xác nhận vân tay
                ▼                                            ▼
┌────────────────────────────────────────────────────────────────────────────┐
│                    MODULE MÁY CHỦ TRUNG TÂM (FLASK BACKEND)                │
│  - Điều phối quy trình xác thực 2FA (Mặt -> Lệnh Vân tay -> Mở cửa)        │
│  - Quản lý Database SQLite cư dân & Nhật ký ra vào                         │
│  - Xử lý Đăng ký Face ID từ Web & Vector Embeddings                        │
│  - Xuất dữ liệu CSV UTF-8-BOM & Đồng bộ Webhook Google Sheets              │
│  - Kênh truyền tin thời gian thực WebSocket (Socket.IO)                    │
└─────────────────────────────────────┬──────────────────────────────────────┘
                                      │
                                      ▼ WebSocket (Realtime Push)
┌────────────────────────────────────────────────────────────────────────────┐
│                    MODULE GIAO DIỆN QUẢN TRỊ (WEB DASHBOARD)               │
│  - Trang chủ: Luồng camera AI, Banner trạng thái 2FA, Nhật ký gần nhất     │
│  - Đăng ký cư dân: Hướng dẫn quét 5 góc mặt & Modal điền thông tin phòng   │
│  - Quản lý cư dân: Danh sách cư dân các phòng, tìm kiếm, xóa cư dân        │
│  - Lịch sử ra vào: Xem bằng chứng ảnh, tải CSV, đồng bộ Google Sheets      │
└────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Luồng Xử Lý Sự Kiện Xác Thực Ra Vào 2 Lớp (2FA)

Quy trình ra vào của cư dân diễn ra hoàn toàn tự động theo chu trình khép kín:

```plaintext
[Nguồn bật] 
    │
    ▼
LCD hiển thị "FACE RECOGNITION" & Camera AI sẵn sàng
    │
    ▼
Cư dân đứng trước Camera
    │
    ├──> AI nhận diện đúng khuôn mặt cư dân: "Tran The Long" (Phòng 101, Vân tay ID: 1)
    │    Lưu ảnh bằng chứng vào captured_proofs/
    │
    ▼
Server phát lệnh sang ESP32 & đẩy thông báo lên Dashboard
    │
    ▼
Màn hình LCD chuyển sang: "VAN TAY"
Dashboard hiện popup chờ vân tay kèm ảnh và tên cư dân
    │
    ▼
Cư dân đặt ngón tay lên cảm biến AS608
    │
    ├──> ĐÚNG vân tay (Khớp ID = 1):
    │    - Servo gạt chốt mở cửa trong 3.5 giây.
    │    - LCD hiển thị lời chào: "XIN CHAO" / "Tran The Long".
    │    - Server ghi nhận lịch sử ra vào và cập nhật lên Dashboard.
    │    - Hết 3.5 giây, servo khóa lại, LCD quay về "FACE RECOGNITION".
    │
    └──> SAI vân tay hoặc QUÁ GIỜ (15 giây):
         - Cửa giữ nguyên trạng thái khóa.
         - LCD báo "SAI VAN TAY" / "HET GIO".
         - Hệ thống tự động thiết lập lại sau 2.5 giây.
```

---

## 4. Tính Năng Đăng Ký Danh Tính Cư Dân Mới (Face ID Web Enrollment)

Dành cho người mới chuyển đến khu trọ, thực hiện trực tiếp trên Web Dashboard:
1. Bấm nút **"➕ Đăng Ký Cư Dân Mới (Face ID)"** trên thanh điều hướng.
2. Màn hình Camera hiển thị vòng tròn định vị khuôn mặt và thanh tiến trình:
   * Hệ thống tự động phát hiện góc mặt và hướng dẫn: **Trực diện -> Quay trái -> Quay phải -> Ngẩng lên -> Cúi xuống**.
   * Thu thập đủ 15 mẫu vector chất lượng cao (không nhòe mờ).
3. Sau khi quét mặt thành công, hộp thoại **Đăng Ký Cư Dân Mới** tự động mở ra:
   * **Xem trước ảnh đại diện** vừa chụp.
   * **Họ và tên**: Nhập họ tên đầy đủ.
   * **Ở phòng số**: Nhập số phòng trọ (Ví dụ: Phòng 101, Phòng 202,...).
   * **Năm sinh**: Năm sinh của cư dân.
   * **Mã ID vân tay**: Tự động gợi ý mã ID trống tiếp theo trên cảm biến AS608 (1, 2, 3...).
   * **Số điện thoại**: Số liên hệ của người thuê.
4. Bấm **"Lưu Cư Dân"**: Hệ thống tự động tính toán centroid vector 512 chiều lưu vào Vector DB và cập nhật hồ sơ vào SQLite. Người mới đã có thể ra vào bằng cả khuôn mặt và vân tay.

---

## 5. Xuất Dữ Liệu Bảng Biểu & Đồng Bộ Google Sheets

* **Tải file CSV tương thích 100%**: File CSV được gắn mã nhận dạng UTF-8 BOM (`\ufeff`), mở bằng Microsoft Excel hoặc Google Sheets không bị lỗi font tiếng Việt.
* **Đồng bộ tự động qua Webhook Google Sheets**: Hỗ trợ nhập Google Apps Script Webhook URL để tự động đẩy nhật ký ra vào lên bảng tính Google Sheets của chủ trọ.

---

## 6. Cấu Trúc Thư Mục Dự Án

```plaintext
DACN/
├── face_id_system/              # Module AI Face ID chuẩn Apple
│   ├── config.py                # Ngưỡng cosine, độ phân giải camera, thư mục model
│   ├── core/
│   │   ├── engine.py            # Wrapper InsightFace (SCRFD + ArcFace 512-D)
│   │   ├── pose_quality.py      # Ước lượng Yaw/Pitch & Lọc mờ Laplacian
│   │   └── tracker.py           # IoU Tracker + Làm mượt nhãn đa số
│   ├── database/
│   │   ├── db_manager.py        # Vector DB lưu users.json và embeddings.npz
│   │   └── storage/             # Nơi lưu trữ vector khuôn mặt
│   ├── ui/
│   │   └── hud_renderer.py      # Giao diện vòng tròn Face ID HUD trên camera
│   └── recognize.py             # Luồng nhận diện realtime & Web Enrollment
│
├── src/                         # Mã nguồn C++ cho ESP32
│   ├── main.cpp                 # Điểm khởi chạy chính
│   ├── lcd_module.cpp           # Điều khiển LCD I2C 1602
│   ├── servo_module.cpp         # Điều khiển chốt mở cửa Servo
│   ├── fingerprint_module.cpp   # Giao tiếp cảm biến vân tay AS608
│   └── network_module.cpp       # HTTP Client/Server kết nối Flask
├── include/                     # File cấu hình chân kết nối và thông số ESP32
│   └── config.h
├── platformio.ini               # Cấu hình nạp firmware PlatformIO
│
├── captured_proofs/             # Thư mục lưu ảnh chụp bằng chứng mỗi lượt ra vào
├── templates/                   # Giao diện Dashboard HTML
│   ├── index.html               # Trang chủ: Camera trực tiếp & Nhật ký thời gian thực
│   ├── residents.html           # Quản lý danh sách cư dân các phòng trọ
│   └── logs.html                # Lịch sử ra vào đầy đủ & Xuất Google Sheets
├── static/
│   ├── style.css                # Giao diện phẳng 2D hiện đại, chuẩn Plus Jakarta Sans
│   └── script.js                # Xử lý WebSocket Socket.IO và sự kiện giao diện
├── app.py                       # Máy chủ Flask trung tâm điều phối hệ thống
├── db_handler.py                # Quản lý SQLite (bảng residents và access_logs)
└── requirements.txt             # Thư viện Python cần thiết
```

---

## 7. Hướng Dẫn Khởi Chạy

### 1. Nạp code cho ESP32
1. Mở thư mục dự án bằng VS Code (đã cài PlatformIO).
2. Vào file `include/config.h`, cập nhật Wi-Fi và địa chỉ IP máy tính chạy server:
   ```cpp
   #define WIFI_SSID   "TEN_WIFI"
   #define WIFI_PASS   "MAT_KHAU"
   #define SERVER_URL  "http://IP_MAY_TINH:5000"
   ```
3. Cắm cáp USB nối ESP32 với máy tính, nhấn biểu tượng **Upload** trên PlatformIO để nạp code.

### 2. Khởi chạy Máy chủ Flask & Dashboard
1. Cài đặt các thư viện Python:
   ```bash
   pip install -r requirements.txt
   ```
2. Cấu hình IP của ESP32 trong file `app.py`:
   ```python
   ESP32_IP = "192.168.1.19"   # Địa chỉ IP của ESP32 hiển thị trên LCD
   ```
3. Khởi chạy server:
   ```bash
   python app.py
   ```
4. Mở trình duyệt web truy cập:
   * **Màn hình Kiosk cửa cho Người thuê (Terminal 2FA)**: `http://localhost:5000/kiosk` *(Nhận diện khuôn mặt + Vân tay AS608 mở cửa, có nút Hủy/Quét lại)*
   * **Trung Tâm Quản Trị Chủ Trọ**: `http://localhost:5000/` (Tự động chuyển tới `/login` nếu chưa đăng nhập)
     * **Tên đăng nhập mặc định**: `admin`
     * **Mật khẩu mặc định**: `admin123`
     * *(Khuyến nghị đổi thông qua biến môi trường `ADMIN_USERNAME`, `ADMIN_PASSWORD` và `DEVICE_SECRET`)*
   * **Các phân hệ quản trị dành riêng cho Chủ trọ**:
     * **Bảng điều khiển trực tiếp (Dashboard)**: `http://localhost:5000/` *(Giám sát CCTV, chuyển luồng RTSP, mở cửa từ xa, xem nhật ký thời gian thực)*
     * **Quản lý cư dân theo phòng**: `http://localhost:5000/residents` *(Sơ đồ ma trận phòng, thẻ cư dân VIP, tạm khóa quyền mở cửa, chỉnh sửa/xóa đồng bộ ESP32)*
     * **Nhật ký & Bằng chứng ảnh**: `http://localhost:5000/logs` *(Xem bằng chứng ảnh chụp, bộ lọc đa tiêu chí, tải CSV UTF-8 BOM, đồng bộ Google Sheets)*
     * **Cổng Tải Hệ Thống & Firmware**: `http://localhost:5000/download` *(Công khai — cho phép người khác tải trọn bộ mã nguồn, bản chạy 1-click và firmware ESP32)*

---

## 8. Đóng Gói & Đưa Hệ Thống Lên Web Online 24/7 (Cloud Deployment)

Để người khác có thể mở link web dùng ngay kể cả khi máy tính cá nhân của bạn **đã tắt**, hoặc tải về tự chạy:

### Cách 1: Đưa lên Cloud 24/7 với Render / Railway / VPS (Docker)
Dự án đã tích hợp sẵn `Dockerfile`, `docker-compose.yml` và `render.yaml`:
* **Trên Render.com**: Push repo lên GitHub → tạo **Blueprint** (tự động đọc `render.yaml`) hoặc **Web Service (Docker)** → nhận đường link HTTPS công khai (ví dụ `https://aiot-guard.onrender.com`).
* **Trên VPS / Server riêng**:
  ```bash
  docker compose up -d --build
  ```
* **Tính năng khi chạy Cloud**:
  * Người truy cập bấm **"Bật Webcam Trình Duyệt"** tại `/kiosk` hoặc Dashboard để quét Face ID trực tiếp từ camera trình duyệt.
  * Khi chưa kết nối ESP32 thật, hệ thống tự chuyển sang **Chế độ Mô Phỏng Vân Tay trên Web** (`ESP32_MODE=auto`) để trải nghiệm trọn vẹn quy trình 2FA.
  * Truy cập `/download` để tải trực tiếp gói cài đặt về máy (`AIoT_Guard_System_Package.zip`, `AIoT_Guard_ESP32_Firmware.zip`).

### Cách 2: Đóng gói bản tải về trên Windows
Chạy lệnh sau để tạo các file đóng gói sẵn trong thư mục `dist/`:
```bash
python build_package.py
# Hoặc thêm --exe nếu đã cài PyInstaller để đóng gói thành AIoT_Guard.exe
python build_package.py --exe
```
Người nhận chỉ cần tải file `.zip` về, giải nén và chạy **`start_local.bat`**.
