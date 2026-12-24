#include <Arduino.h>
#include "config.h"
#include "lcd_module.h"
#include "servo_module.h"
#include "fingerprint_module.h"
#include "network_module.h"

// Các trạng thái của máy trạng thái
enum SystemState {
    STATE_IDLE_FACE,          // 2FA Online: Chờ quét khuôn mặt trên Camera
    STATE_WAIT_FINGERPRINT,   // 2FA Online: Đã có khuôn mặt -> chờ quét vân tay
    STATE_DOOR_OPEN,          // Cửa đang mở (chờ servo đếm đủ 3s tự đóng lại)
    STATE_OFFLINE_STANDALONE  // Fail-Safe Offline (ykien1): Mất kết nối -> Chạm vân tay mở cửa luôn
};

static SystemState currentState = STATE_IDLE_FACE;
static unsigned long waitFingerprintStartTime = 0;
static bool isOfflineFallbackActive = false;

// Khởi tạo lại LCD trước khi in để đảm bảo màn hình không bị lệch 4-bit / loạn ký tự
static void showSafe(const String& l1, const String& l2 = "") {
    LCDModule::reinit();
    LCDModule::printMessage(l1, l2);
}

// Rút gọn tên hiển thị vừa vặn 16 ký tự trên màn hình LCD 1602
static String formatLcdName(const String& name) {
    String clean = name;
    int paren = clean.indexOf('(');
    if (paren > 0) {
        clean = clean.substring(0, paren);
        clean.trim();
    }
    if (clean.length() > 16) {
        clean = clean.substring(0, 16);
    }
    return clean;
}

void setLcdIdleFace() {
    showSafe("FACE RECOGNITION", "DANG QUET MAT...");
}

void setup() {
    // 0. Giảm xung nhịp CPU từ 240MHz xuống 80MHz để giảm dòng đỉnh và nhiệt độ
    setCpuFrequencyMhz(80);

    Serial.begin(115200);

    // 1. Khởi tạo LCD đầu tiên để hiển thị trạng thái
    LCDModule::init();
    LCDModule::printMessage("System Booting", "Please wait...");
    delay(1000);

    // 2. Khởi tạo Servo đưa về góc khóa an toàn (0 độ)
    servo_init();

    // 3. Khởi tạo cảm biến vân tay AS608
    init_fingerprint();

    // 4. Kết nối mạng WiFi và cấu hình WebServer
    network_init();

    // 5. Luôn hiển thị "FACE RECOGNITION" khi hệ thống ở trạng thái chờ bình thường
    currentState = STATE_IDLE_FACE;
    setLcdIdleFace();
}

void loop() {
    // Luôn xử lý các kết nối HTTP đến từ AI/Server
    network_handle();

    // Tự động kiểm tra và đóng chốt servo sau 3 giây (Non-blocking)
    servo_update();

    // =========================================================================
    // 1. THEO DÕI SỨC KHỎE KẾT NỐI (FAIL-SAFE OFFLINE DETECTION - YKIEN1)
    // =========================================================================
    static unsigned long lastNetworkCheckMs = 0;
    static unsigned long disconnectedStartMs = 0;

    if (millis() - lastNetworkCheckMs >= NETWORK_CHECK_INTERVAL_MS) {
        lastNetworkCheckMs = millis();

        bool wifiOk = is_wifi_connected();
        bool serverOk = false;

        if (wifiOk) {
            serverOk = is_server_online();
        } else {
            // Thử kết nối lại Wi-Fi ngầm (non-blocking)
            reconnect_wifi_nonblocking();
        }

        if (!wifiOk || !serverOk) {
            // Mất mạng hoặc Server không phản hồi
            if (disconnectedStartMs == 0) {
                disconnectedStartMs = millis();
                Serial.println("[Fail-Safe ykien1] Canh bao: Mat ket noi voi WiFi hoac Server!");
            } else if (millis() - disconnectedStartMs >= OFFLINE_FALLBACK_TIMEOUT_MS) {
                // ĐÃ MẤT KẾT NỐI LIÊN TỤC TRÊN 45 GIÂY -> TỰ ĐỘNG CHUYỂN SANG VÂN TAY ĐỘC LẬP
                if (currentState != STATE_OFFLINE_STANDALONE && currentState != STATE_DOOR_OPEN) {
                    currentState = STATE_OFFLINE_STANDALONE;
                    isOfflineFallbackActive = true;
                    showSafe("  OFFLINE MODE  ", "CHAM VAN TAY...");
                    Serial.println("[Fail-Safe ykien1] Mat ket noi qua 45s. Chuyen sang CHE DO VAN TAY DOC LAP!");
                }
            }
        } else {
            // Mạng và Server đều hoạt động bình thường
            disconnectedStartMs = 0;
            if (isOfflineFallbackActive || currentState == STATE_OFFLINE_STANDALONE) {
                // TỰ ĐỘNG KHÔI PHỤC (AUTO-RECOVERY) VỀ CHẾ ĐỘ 2FA FACE ID
                isOfflineFallbackActive = false;
                if (currentState != STATE_DOOR_OPEN) {
                    currentState = STATE_IDLE_FACE;
                    setLcdIdleFace();
                }
                Serial.println("[Auto-Recovery] Da ket noi lai WiFi & Server! Tro ve che do 2FA Face ID.");
                // Đồng bộ các lượt mở cửa ngoại tuyến lên server
                flush_offline_opens_to_server();
            }
        }
    }

    // =========================================================================
    // 2. YÊU CẦU NẠP VÂN TAY (TỪ WEB HOẶC SERIAL)
    // =========================================================================
    if (g_request_enroll_id > 0) {
        int enrollId = g_request_enroll_id;
        g_request_enroll_id = 0;
        enroll_fingerprint(enrollId);
        currentState = STATE_IDLE_FACE;
        setLcdIdleFace();
    }

    if (Serial.available()) {
        String cmd = Serial.readStringUntil('\n');
        cmd.trim();
        int enrollId = 0;
        if (cmd.startsWith("enroll ") || cmd.startsWith("ENROLL ")) {
            enrollId = cmd.substring(7).toInt();
        } else if (cmd.toInt() > 0) {
            enrollId = cmd.toInt();
        }

        if (enrollId > 0 && enrollId <= 127) {
            enroll_fingerprint(enrollId);
            currentState = STATE_IDLE_FACE;
            setLcdIdleFace();
        }
    }

    // =========================================================================
    // 3. XỬ LÝ THEO TỪNG TRẠNG THÁI MÁY TRẠNG THÁI
    // =========================================================================

    // TRƯỜNG HỢP A: CỬA ĐANG MỞ (NON-BLOCKING - CHỜ HẾT 3S SERVO ĐÓNG LẠI)
    if (currentState == STATE_DOOR_OPEN) {
        if (!is_door_open()) {
            // Servo đã đóng chốt về 0 độ và nhả dòng an toàn
            if (isOfflineFallbackActive) {
                currentState = STATE_OFFLINE_STANDALONE;
                showSafe("  OFFLINE MODE  ", "CHAM VAN TAY...");
            } else {
                currentState = STATE_IDLE_FACE;
                setLcdIdleFace();
            }
        }
        return;
    }

    // TRƯỜNG HỢP B: CHẾ ĐỘ NGOẠI TUYẾN DỰ PHÒNG (YKIEN1: OFFLINE STANDALONE)
    if (currentState == STATE_OFFLINE_STANDALONE) {
        static unsigned long lastOfflineScanMs = 0;
        int scanned_id = -1;

        // Nếu chạm cảm biến hoặc định kỳ 250ms quét 1 lần
        if (digitalRead(AS608_TCH_PIN) == HIGH || (millis() - lastOfflineScanMs >= 250)) {
            lastOfflineScanMs = millis();
            scanned_id = scan_fingerprint_id();
        }

        if (scanned_id > 0) {
            // Vân tay hợp lệ có trong bộ nhớ chip AS608 -> MỞ CỬA NGAY
            Serial.printf("[Offline ykien1] Xac thuc thanh cong! Van tay ID #%d hop le -> Mo chot cua.\n", scanned_id);
            showSafe("  XIN CHAO!     ", "ID #" + String(scanned_id) + " - MO CUA");
            record_offline_open(scanned_id);
            unlock_door("Cu Dan ID#" + String(scanned_id));
            currentState = STATE_DOOR_OPEN;
        } else if (scanned_id == -2) {
            showSafe("  SAI VAN TAY!  ", "KHONG TIM THAY");
            LCDModule::blinkBacklight(2);
            delay(1500);
            showSafe("  OFFLINE MODE  ", "CHAM VAN TAY...");
        }
    }
    // TRƯỜNG HỢP C: CHẾ ĐỘ 2FA ONLINE - BƯỚC 2: CHỜ VÂN TAY SAU KHI QUÉT MẶT
    else if (currentState == STATE_WAIT_FINGERPRINT) {
        static unsigned long lastScanMs = 0;
        static int lastDisplayedSec = -1;
        int scanned_id = -1;

        // Cập nhật đếm ngược thời gian chờ vân tay (từ 20s xuống 1s)
        int remainingSec = (FINGERPRINT_WAIT_TIMEOUT_MS - (millis() - waitFingerprintStartTime)) / 1000;
        if (remainingSec < 0) remainingSec = 0;
        if (remainingSec != lastDisplayedSec) {
            lastDisplayedSec = remainingSec;
            showSafe("QUET TAY (" + String(remainingSec) + "s)", formatLcdName(g_expected_user_name));
        }

        // Giới hạn chu kỳ quét tối đa 4 lần/giây hoặc khi có tín hiệu chạm
        if (digitalRead(AS608_TCH_PIN) == HIGH || (millis() - lastScanMs >= 250)) {
            lastScanMs = millis();
            scanned_id = scan_fingerprint_id();
        }

        if (scanned_id > 0) {
            // Có vân tay hợp lệ -> đối chiếu với ID của người quét mặt
            if (scanned_id == g_expected_finger_id) {
                // XÁC THỰC THÀNH CÔNG 2 LỚP: MỞ CỬA TỨC THÌ (LỖI 5)
                Serial.printf("[2FA] Xac thuc thanh cong! Van tay ID %d khop voi %s\n", 
                              scanned_id, g_expected_user_name.c_str());

                // 1. Mở chốt cửa ngay lập tức để người dùng không phải đứng đợi HTTP
                unlock_door(g_expected_user_name);
                showSafe("  XAC THUC DUNG ", "CUA DANG MO (3s)");
                lastDisplayedSec = -1;
                currentState = STATE_DOOR_OPEN;

                // 2. Gửi log điểm danh lên Server
                send_verified_attendance(g_expected_user_name, scanned_id);
            } else {
                // XÁC THỰC THẤT BẠI (Vân tay quét không khớp khuôn mặt)
                Serial.printf("[2FA] Sai van tay! Quet duoc ID %d nhung can ID %d (%s)\n", 
                              scanned_id, g_expected_finger_id, g_expected_user_name.c_str());

                send_verification_failed(g_expected_user_name, scanned_id);
                showSafe("  SAI VAN TAY!  ", "KHONG KHOP MAT");
                LCDModule::blinkBacklight(2);

                delay(1500);
                lastDisplayedSec = -1;
                currentState = STATE_IDLE_FACE;
                setLcdIdleFace();
            }
        } else if (scanned_id == -2) {
            showSafe("  SAI VAN TAY!  ", "VAN TAY KHONG RO");
            LCDModule::blinkBacklight(2);
            delay(1500);
            lastDisplayedSec = -1;
        }

        // Kiểm tra thời gian chờ (Timeout 20 giây)
        if (millis() - waitFingerprintStartTime > FINGERPRINT_WAIT_TIMEOUT_MS) {
            Serial.println("[2FA] Het thoi gian cho van tay! Quay lai quet mat.");
            send_verification_timeout(g_expected_user_name);
            showSafe(" HET THOI GIAN! ", "VUI LONG QUET LAI");

            delay(1500);
            lastDisplayedSec = -1;
            currentState = STATE_IDLE_FACE;
            setLcdIdleFace();
        }
    }
    // TRƯỜNG HỢP D: CHẾ ĐỘ 2FA ONLINE - BƯỚC 1: CHỜ QUÉT MẶT
    else {
        // Kiểm tra xem Server AI có gửi lệnh yêu cầu quét vân tay không
        if (g_request_fingerprint) {
            g_request_fingerprint = false;
            currentState = STATE_WAIT_FINGERPRINT;
            waitFingerprintStartTime = millis();

            showSafe("QUET TAY (20s)", formatLcdName(g_expected_user_name));
            Serial.printf("[2FA] Chuyen sang cho van tay cho: %s (ID mong doi: %d)\n", 
                          g_expected_user_name.c_str(), g_expected_finger_id);
        }

        // Nếu ai đó chạm ngón tay trước khi quét mặt ở chế độ bình thường
        if (digitalRead(AS608_TCH_PIN) == HIGH) {
            showSafe(" QUET MAT TRUOC ", "FACE RECOGNITION");
            delay(1200);
            setLcdIdleFace();
        }
    }
}
