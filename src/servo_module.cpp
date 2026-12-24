#include "servo_module.h"
#include "config.h"
#include "lcd_module.h"
#include <ESP32Servo.h>

// Đối tượng điều khiển động cơ Servo
static Servo doorServo;
static unsigned long doorUnlockStartTime = 0;
static bool doorIsUnlocked = false;

void servo_init() {
    // Phân bổ các bộ định thời (Hardware Timers) chuẩn cho ESP32 PWM
    ESP32PWM::allocateTimer(0);
    ESP32PWM::allocateTimer(1);
    ESP32PWM::allocateTimer(2);
    ESP32PWM::allocateTimer(3);

    // Cài đặt tần số tiêu chuẩn cho Servo (50Hz)
    doorServo.setPeriodHertz(50);

    // Gắn chân PWM từ config.h (GPIO13) với độ rộng xung chuẩn (500us - 2400us)
    doorServo.attach(SERVO_PIN, 500, 2400);

    // Mặc định ban đầu đưa servo về góc khóa (0 độ)
    doorServo.write(SERVO_LOCK_ANGLE);
    delay(500);
    doorServo.detach(); // Nhả servo khi ở trạng thái nghỉ để triệt tiêu dòng tĩnh và chống nhiễu nguồn 5V
}

void unlock_door(String user_name) {
    // 1. Kích hoạt servo và quay tới góc mở cửa (90 độ) ngay lập tức
    doorServo.attach(SERVO_PIN, 500, 2400);
    doorServo.write(SERVO_UNLOCK_ANGLE);

    // 2. Ghi nhận mốc thời gian và đặt cờ mở cửa (Non-blocking)
    doorUnlockStartTime = millis();
    doorIsUnlocked = true;
    Serial.printf("[Servo] Da mo chot cua (90 do) cho: %s\n", user_name.c_str());
}

void servo_update() {
    // Kiểm tra nếu đã đủ thời gian mở cửa (3 giây) -> tự động đóng chốt và nhả servo
    if (doorIsUnlocked && (millis() - doorUnlockStartTime >= DOOR_UNLOCK_TIME_MS)) {
        doorServo.write(SERVO_LOCK_ANGLE);
        delay(250); // Cho động cơ 250ms để kéo chốt về 0 độ
        doorServo.detach(); // Nhả servo để chống rung và giảm tiêu thụ dòng
        doorIsUnlocked = false;
        Serial.println("[Servo] Da dong chot cua va nha nguon servo.");
    }
}

bool is_door_open() {
    return doorIsUnlocked;
}
