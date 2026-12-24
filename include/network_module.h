#ifndef NETWORK_MODULE_H
#define NETWORK_MODULE_H

#include <Arduino.h>

// Biến cờ và thông tin nhận diện được cập nhật từ Server
extern bool g_request_fingerprint;
extern String g_expected_user_name;
extern int g_expected_finger_id;
extern int g_request_enroll_id;

/**
 * @brief Khởi tạo WiFi và thiết lập WebServer cổng 80 tiếp nhận lệnh từ AI.
 */
void network_init();

/**
 * @brief Xử lý lắng nghe các yêu cầu HTTP trong vòng lặp loop().
 */
void network_handle();

/**
 * @brief Gửi thông tin điểm danh thành công 2 lớp lên Server Backend.
 */
bool send_verified_attendance(const String& name, int finger_id);

/**
 * @brief Báo cáo lỗi khi vân tay quét không khớp với khuôn mặt.
 */
bool send_verification_failed(const String& expected_name, int scanned_id);

/**
 * @brief Báo cáo hết thời gian chờ quét vân tay.
 */
bool send_verification_timeout(const String& expected_name);

/**
 * @brief Gửi tiến trình lấy mẫu vân tay AS608 thời gian thực lên Web Dashboard.
 */
bool send_enroll_progress(int id, int step, int percent, const String& msg);

/**
 * @brief Kiểm tra nhanh xem Server Backend có phản hồi (heartbeat) hay không.
 */
bool is_server_online();

/**
 * @brief Kiểm tra trạng thái kết nối Wi-Fi.
 */
bool is_wifi_connected();

/**
 * @brief Thử kết nối lại Wi-Fi ngầm (non-blocking).
 */
void reconnect_wifi_nonblocking();

/**
 * @brief Ghi nhận một lượt mở cửa trong chế độ ngoại tuyến vào bộ nhớ đệm (ykien1).
 */
void record_offline_open(int finger_id);

/**
 * @brief Đồng bộ toàn bộ các lượt mở cửa ngoại tuyến lên Server khi mạng phục hồi.
 */
void flush_offline_opens_to_server();

#endif // NETWORK_MODULE_H
