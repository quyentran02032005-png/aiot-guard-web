#ifndef FINGERPRINT_MODULE_H
#define FINGERPRINT_MODULE_H

#include <Arduino.h>

/**
 * @brief Khởi tạo module vân tay AS608 qua HardwareSerial(2) và kiểm tra kết nối cảm biến.
 * @return true nếu kết nối thành công, false nếu lỗi (kèm báo lỗi trên LCD).
 */
bool init_fingerprint();

/**
 * @brief Quét và trích xuất ID vân tay (tách biệt logic quét khỏi logic mở cửa).
 * Chỉ thực hiện giao tiếp UART khi chân TCH ở mức HIGH.
 * 
 * @return int:
 *   > 0 : ID vân tay tìm thấy trong cơ sở dữ liệu AS608.
 *   -1  : Không có ngón tay chạm vào cảm biến (TCH == LOW).
 *   -2  : Có ngón tay nhưng không tìm thấy trong bộ nhớ (vân tay lạ).
 *   -3  : Lỗi chụp ảnh hoặc trích xuất đặc trưng.
 */
int scan_fingerprint_id();

/**
 * @brief Đăng ký (lưu) vân tay mới vào bộ nhớ flash của cảm biến AS608.
 * Quy trình: Đặt tay lần 1 -> Nhấc tay ra -> Đặt tay lần 2 -> Ghép mẫu -> Lưu ID.
 * @param id Mã ID vân tay muốn lưu (1 - 127).
 * @return true nếu lưu thành công, false nếu thất bại/timeout.
 */
bool enroll_fingerprint(int id);

/**
 * @brief Xóa mẫu vân tay tại ID chỉ định trong AS608.
 * @param id Mã ID cần xóa.
 * @return true nếu xóa thành công.
 */
bool delete_fingerprint(int id);

#endif // FINGERPRINT_MODULE_H
