#include "fingerprint_module.h"
#include "config.h"
#include "lcd_module.h"
#include "network_module.h"
#include <Adafruit_Fingerprint.h>

// Sử dụng cổng HardwareSerial 2 của ESP32 để giao tiếp với AS608
static HardwareSerial fpSerial(2);
static Adafruit_Fingerprint finger(&fpSerial);

bool init_fingerprint() {
    // Cấu hình chân cảm ứng TCH làm ngõ vào
    pinMode(AS608_TCH_PIN, INPUT);

    // Khởi động HardwareSerial(2) với Baudrate và chân RX, TX từ config.h
    fpSerial.begin(AS608_BAUD_RATE, SERIAL_8N1, AS608_RX_PIN, AS608_TX_PIN);

    // Kiểm tra kết nối với cảm biến vân tay
    if (finger.verifyPassword()) {
        return true;
    } else {
        // Cảm biến không phản hồi hoặc sai kết nối
        LCDModule::printMessage("AS608 Error!", "Check Sensor");
        return false;
    }
}

int scan_fingerprint_id() {
    // 1. Chụp ảnh ngón tay từ cảm biến quang học
    uint8_t p = finger.getImage();
    if (p == FINGERPRINT_NOFINGER) {
        return -1; // Chưa có ngón tay đặt lên bề mặt kính
    }
    if (p != FINGERPRINT_OK) {
        return -3; // Lỗi truyền nhận hoặc ảnh bị mờ
    }

    // 2. Chuyển đổi sang file đặc trưng (Template)
    p = finger.image2Tz();
    if (p != FINGERPRINT_OK) {
        return -3;
    }

    // 3. Tìm kiếm trong bộ nhớ vân tay AS608
    p = finger.fingerSearch();
    if (p == FINGERPRINT_OK) {
        return finger.fingerID; // Tìm thấy ID khớp
    } else if (p == FINGERPRINT_NOTFOUND) {
        return -2; // Vân tay lạ không có trong bộ nhớ
    } else {
        return -3; // Lỗi đọc dữ liệu
    }
}

static bool capture_finger_slot(int id, int slot, const String& headerStr, int stepNum, int percent, const char* lcdMsg, const char* webMsg) {
    LCDModule::printMessage(headerStr, lcdMsg);
    Serial.printf("[AS608 Enroll] %s\n", webMsg);
    send_enroll_progress(id, stepNum, percent, webMsg);

    unsigned long startTimeout = millis();
    int p = -1;
    while (p != FINGERPRINT_OK) {
        network_handle();
        if (millis() - startTimeout > 15000) {
            Serial.printf("[AS608 Enroll] Het thoi gian cho lan %d!\n", slot);
            LCDModule::printMessage("HET THOI GIAN!", "DANG KY THAT BAI");
            send_enroll_progress(id, -1, 0, "Qua thoi gian cho lan " + String(slot) + "! Vui long thu lai.");
            delay(2000);
            return false;
        }
        p = finger.getImage();
        delay(200);
    }

    p = finger.image2Tz(slot);
    if (p != FINGERPRINT_OK) {
        Serial.printf("[AS608 Enroll] Loi chuyen doi dac trung lan %d (Ma loi: %d)\n", slot, p);
        LCDModule::printMessage("LOI ANH LAN " + String(slot), "VUI LONG THU LAI");
        send_enroll_progress(id, -1, 0, "Loi chup anh lan " + String(slot) + "! Vui long thu lai.");
        delay(2000);
        return false;
    }
    Serial.printf("[AS608 Enroll] Da chup anh lan %d thanh cong!\n", slot);
    return true;
}

bool enroll_fingerprint(int id) {
    if (id < 1 || id > 127) {
        Serial.printf("[AS608 Enroll] ID %d khong hop le (1 - 127)\n", id);
        LCDModule::printMessage("ID KHONG HOP LE", "Chon tu 1 den 127");
        delay(2000);
        return false;
    }

    // Khởi tạo lại xung LCD trước khi bắt đầu để chống lệch 4-bit/loạn ký tự
    LCDModule::reinit();

    String headerStr = "ENROLL ID: #" + String(id);
    Serial.printf("\n========================================\n");
    Serial.printf("[AS608 Enroll] Bat dau dang ky van tay ID: %d\n", id);
    Serial.printf("========================================\n");

    // -------------------------------------------------------------
    // BƯỚC 1: ĐẶT NGÓN TAY LẦN 1
    // -------------------------------------------------------------
    if (!capture_finger_slot(id, 1, headerStr, 1, 20, "DAT TAY LAN 1...", "Vui long dat ngon tay len cam bien (Lan 1)...")) {
        return false;
    }

    // -------------------------------------------------------------
    // BƯỚC 2: NHẤC NGÓN TAY RA KHỎI KÍNH
    // -------------------------------------------------------------
    LCDModule::printMessage(headerStr, "NHAC TAY RA...");
    Serial.println("[AS608 Enroll] Vui long nhac ngon tay ra...");
    send_enroll_progress(id, 2, 50, "Da nhan lan 1! Vui long nhac ngon tay ra...");
    delay(1000);

    unsigned long startTimeout = millis();
    while (finger.getImage() != FINGERPRINT_NOFINGER) {
        if (millis() - startTimeout > 10000) break;
        delay(100);
    }

    // -------------------------------------------------------------
    // BƯỚC 3: ĐẶT LẠI CÙNG NGÓN TAY ĐÓ (LẦN 2)
    // -------------------------------------------------------------
    if (!capture_finger_slot(id, 2, headerStr, 3, 75, "DAT LAI LAN 2...", "Dat lai cung ngon tay do (Lan 2)...")) {
        return false;
    }

    // -------------------------------------------------------------
    // BƯỚC 4: TẠO KHUÔN MẪU ĐỐI CHIẾU (MODEL)
    // -------------------------------------------------------------
    int p = finger.createModel();
    if (p == FINGERPRINT_OK) {
        Serial.println("[AS608 Enroll] 2 lan quet khop nhau! Dang luu vao flash...");
    } else if (p == FINGERPRINT_ENROLLMISMATCH) {
        Serial.println("[AS608 Enroll] Loi: 2 lan quet khong phai la 1 ngon tay!");
        LCDModule::printMessage("KHONG TRUNG KHOP", "PHAI CUNG 1 NGON");
        send_enroll_progress(id, -1, 0, "Hai lan quet khong khop! Phai dung cung 1 ngon tay.");
        delay(2500);
        return false;
    } else {
        Serial.printf("[AS608 Enroll] Loi tao Model (Ma: %d)\n", p);
        LCDModule::printMessage("LOI TAO MAU!", "VUI LONG THU LAI");
        send_enroll_progress(id, -1, 0, "Loi tao mau van tay! Vui long thu lai.");
        delay(2000);
        return false;
    }

    // -------------------------------------------------------------
    // BƯỚC 5: LƯU VÀO BỘ NHỚ FLASH TẠI VỊ TRÍ ID
    // -------------------------------------------------------------
    p = finger.storeModel(id);
    if (p == FINGERPRINT_OK) {
        Serial.printf("[AS608 Enroll] >>> THANH CONG! Van tay da luu vao ID: %d <<<\n\n", id);
        LCDModule::printMessage("LUU THANH CONG!", "ID VAN TAY: " + String(id));
        send_enroll_progress(id, 4, 100, "Dang ky thanh cong! Mau van tay da duoc luu.");
        delay(2500);
        return true;
    } else {
        Serial.printf("[AS608 Enroll] Loi luu vao Flash (Ma: %d)\n", p);
        LCDModule::printMessage("LOI GHI FLASH", "VUI LONG THU LAI");
        send_enroll_progress(id, -1, 0, "Loi ghi flash cam bien! Vui long thu lai.");
        delay(2500);
        return false;
    }
}

bool delete_fingerprint(int id) {
    uint8_t p = finger.deleteModel(id);
    if (p == FINGERPRINT_OK) {
        Serial.printf("[AS608] Da xoa thanh cong van tay ID: %d\n", id);
        return true;
    } else {
        Serial.printf("[AS608] Loi xoa van tay ID: %d (Ma: %d)\n", id, p);
        return false;
    }
}
