#ifndef SERVO_MODULE_H
#define SERVO_MODULE_H

#include <Arduino.h>

/**
 * @brief Khởi tạo module Servo và cấu hình timer PWM cho ESP32.
 */
void servo_init();

/**
 * @brief Mở khóa cửa (kích hoạt servo quay 90 độ và hẹn giờ tự động đóng).
 * @param user_name Tên người dùng (tùy chọn).
 */
void unlock_door(String user_name = "");

/**
 * @brief Hàm cập nhật định kỳ trong loop() để đóng chốt servo sau 3 giây (Non-blocking).
 */
void servo_update();

/**
 * @brief Kiểm tra xem cửa hiện đang mở hay không.
 */
bool is_door_open();

#endif // SERVO_MODULE_H
