#ifndef CONFIG_H
#define CONFIG_H

#include <Arduino.h>

// =============================================================================
// CẤU HÌNH PHẦN CỨNG & SƠ ĐỒ CHÂN (PINOUT)
// =============================================================================

// 1. Cảm biến vân tay quang học AS608 (Giao tiếp UART2)
// Sơ đồ kết nối chéo:
// ESP32 RX2 (GPIO 16) <--- AS608 TX
// ESP32 TX2 (GPIO 17) ---> AS608 RX
#define AS608_RX_PIN        16      // Chân RX2 của ESP32 kết nối với chân TX của AS608
#define AS608_TX_PIN        17      // Chân TX2 của ESP32 kết nối với chân RX của AS608
#define AS608_TCH_PIN       32      // Chân cảm ứng phát hiện ngón tay (Touch / Interrupt)
#define AS608_BAUD_RATE     57600   // Tốc độ Baud mặc định của AS608

// 2. Màn hình LCD 1602 giao tiếp I2C
#define LCD_SDA_PIN         21      // Chân dữ liệu I2C SDA
#define LCD_SCL_PIN         22      // Chân xung nhịp I2C SCL
#define LCD_I2C_ADDR        0x27    // Địa chỉ I2C mặc định (thường là 0x27 hoặc 0x3F)
#define LCD_COLS            16      // Số cột của LCD
#define LCD_ROWS            2       // Số dòng của LCD

// 3. Động cơ Servo chốt khóa cửa (Điều khiển PWM)
#define SERVO_PIN           13      // Chân phát xung PWM điều khiển Servo
#define SERVO_LOCK_ANGLE    0       // Góc đóng chốt cửa (độ)
#define SERVO_UNLOCK_ANGLE  90      // Góc mở chốt cửa (độ)
#define DOOR_UNLOCK_TIME_MS 3000    // Thời gian giữ mở khóa trước khi tự động đóng (3 giây)

// 4. Tham số quy trình xác thực 2 bước (2FA: Khuôn mặt -> Vân tay)
#define FINGERPRINT_WAIT_TIMEOUT_MS 20000 // Thời gian tối đa chờ quét vân tay sau khi nhận diện mặt (20s)

// =============================================================================
// CẤU HÌNH KẾT NỐI MẠNG & SERVER BACKEND
// =============================================================================

// Cấu hình mạng WiFi
#define WIFI_SSID           "A3k54ndh"
#define WIFI_PASS           "123456789"
#define WIFI_TIMEOUT_MS     10000   // Thời gian timeout khi kết nối WiFi (ms)

// Cấu hình URL Server Backend / API (Địa chỉ IPv4 của máy tính chạy Flask)
#define SERVER_URL          "http://192.168.1.33:5000"
#define DEVICE_SECRET_TOKEN "guard_secret_2026"  // Token bí mật xác thực 2 chiều giữa ESP32 và Flask

// =============================================================================
// CẤU HÌNH CHẾ ĐỘ NGOẠI TUYẾN DỰ PHÒNG (FAIL-SAFE OFFLINE MODE - YKIEN1)
// =============================================================================
// Thời gian mất kết nối WiFi/Server liên tục để tự động kích hoạt chế độ vân tay độc lập (ms)
#define OFFLINE_FALLBACK_TIMEOUT_MS 45000   // 45 giây
#define NETWORK_CHECK_INTERVAL_MS   3000    // Chu kỳ kiểm tra kết nối mạng (3 giây)
#define OFFLINE_BUFFER_MAX          20      // Số lượt mở cửa ngoại tuyến tối đa lưu tạm để đồng bộ bù

#endif // CONFIG_H
