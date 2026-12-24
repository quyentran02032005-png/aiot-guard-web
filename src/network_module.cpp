#include "network_module.h"
#include "config.h"
#include "lcd_module.h"
#include "servo_module.h"
#include "fingerprint_module.h"

#include <WiFi.h>
#include <WebServer.h>
#include <HTTPClient.h>

bool g_request_fingerprint = false;
String g_expected_user_name = "";
int g_expected_finger_id = -1;
int g_request_enroll_id = 0;

static WebServer server(80);

// Kiểm tra token xác thực 2 chiều giữa ESP32 và Flask Backend (Lỗi 3)
static bool is_token_valid() {
    return (server.hasArg("token") && server.arg("token") == DEVICE_SECRET_TOKEN);
}

void network_init() {
    LCDModule::printMessage("Connecting WiFi", WIFI_SSID);
    WiFi.mode(WIFI_STA);
    // Giảm công suất phát RF để triệt tiêu các gai nhọn sụt áp gây nhiễu I2C
    WiFi.setTxPower(WIFI_POWER_11dBm);
    WiFi.begin(WIFI_SSID, WIFI_PASS);

    unsigned long startAttemptTime = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - startAttemptTime < WIFI_TIMEOUT_MS) {
        delay(500);
    }

    if (WiFi.status() == WL_CONNECTED) {
        String ipStr = WiFi.localIP().toString();
        LCDModule::printMessage("WiFi Connected!", ipStr);
        delay(1500);
    } else {
        LCDModule::printMessage("WiFi Failed!", "Check AP/Router");
        delay(1500);
    }

    // Route: Khi AI trên máy tính nhận diện được mặt -> gọi lệnh này sang ESP32
    // GET /prompt_fingerprint?name=Tran The Long&id=1&token=...
    server.on("/prompt_fingerprint", HTTP_GET, []() {
        if (!is_token_valid()) {
            server.send(401, "application/json", "{\"error\":\"Unauthorized: Invalid device token\"}");
            return;
        }

        if (server.hasArg("name")) {
            g_expected_user_name = server.arg("name");
        } else {
            g_expected_user_name = "User";
        }

        if (server.hasArg("id")) {
            g_expected_finger_id = server.arg("id").toInt();
        } else {
            g_expected_finger_id = 1;
        }

        g_request_fingerprint = true;

        String res = "{\"status\":\"ok\",\"message\":\"Ready for fingerprint\",\"expected_user\":\"" + g_expected_user_name + "\"}";
        server.send(200, "application/json", res);
    });

    // Route: Hủy trạng thái chờ quét vân tay nếu phía server yêu cầu hủy
    server.on("/cancel_fingerprint", HTTP_GET, []() {
        if (!is_token_valid()) {
            server.send(401, "application/json", "{\"error\":\"Unauthorized\"}");
            return;
        }
        g_request_fingerprint = false;
        g_expected_user_name = "";
        g_expected_finger_id = -1;
        server.send(200, "application/json", "{\"status\":\"cancelled\"}");
    });

    // Route phụ trợ: Mở cửa trực tiếp khẩn cấp (Remote Unlock)
    auto handle_unlock = []() {
        if (!is_token_valid()) {
            server.send(401, "application/json", "{\"error\":\"Unauthorized\"}");
            return;
        }
        String name = server.hasArg("name") ? server.arg("name") : "Admin";
        server.send(200, "application/json", "{\"status\":\"success\",\"message\":\"Door unlocked\"}");
        unlock_door(name);
    };
    server.on("/open_door", HTTP_GET, handle_unlock);
    server.on("/unlock", HTTP_GET, handle_unlock);

    // Route: Xóa mẫu vân tay trong chip nhớ AS608 khi xóa cư dân trên Web
    // GET /delete_fingerprint?id=1&token=...
    server.on("/delete_fingerprint", HTTP_GET, []() {
        if (!is_token_valid()) {
            server.send(401, "application/json", "{\"error\":\"Unauthorized\"}");
            return;
        }
        int id = server.hasArg("id") ? server.arg("id").toInt() : -1;
        if (id > 0) {
            bool ok = delete_fingerprint(id);
            server.send(200, "application/json", "{\"status\":\"" + String(ok ? "success" : "failed") + "\",\"id\":" + String(id) + "}");
        } else {
            server.send(400, "application/json", "{\"status\":\"error\",\"message\":\"Missing id parameter\"}");
        }
    });

    // Route: Ping kiểm tra tình trạng kết nối phần cứng (Telemetry / Heartbeat)
    server.on("/ping", HTTP_GET, []() {
        int rssi = WiFi.RSSI();
        String payload = "{\"status\":\"online\",\"uptime_ms\":" + String(millis()) + ",\"rssi\":" + String(rssi) + ",\"ip\":\"" + WiFi.localIP().toString() + "\"}";
        server.send(200, "application/json", payload);
    });

    // Route: Gửi thông báo tùy chỉnh hiển thị lên màn hình LCD 1602
    server.on("/display_message", HTTP_GET, []() {
        if (!is_token_valid()) {
            server.send(401, "application/json", "{\"error\":\"Unauthorized\"}");
            return;
        }
        String l1 = server.hasArg("l1") ? server.arg("l1") : "";
        String l2 = server.hasArg("l2") ? server.arg("l2") : "";
        LCDModule::printMessage(l1, l2);
        server.send(200, "application/json", "{\"status\":\"ok\",\"message\":\"Displayed on LCD\"}");
    });

    // Route: Kích hoạt quy trình nạp vân tay mới vào AS608
    server.on("/enroll", HTTP_GET, []() {
        if (!is_token_valid()) {
            server.send(401, "application/json", "{\"error\":\"Unauthorized\"}");
            return;
        }
        int id = server.hasArg("id") ? server.arg("id").toInt() : 1;
        g_request_enroll_id = id;
        String res = "{\"status\":\"started\",\"message\":\"Dat ngon tay len cam bien AS608 de dang ky\",\"id\":" + String(id) + "}";
        server.send(200, "application/json", res);
    });

    // Route phụ: Khởi tạo lại màn hình LCD nếu bị nhiễu / loạn ký tự
    server.on("/reset_lcd", HTTP_GET, []() {
        LCDModule::reinit();
        LCDModule::printMessage("FACE RECOGNITION", "DANG QUET MAT...");
        server.send(200, "application/json", "{\"status\":\"ok\",\"message\":\"LCD reinitialized successfully\"}");
    });

    server.begin();
}

void network_handle() {
    server.handleClient();
}

static bool post_json(const String& path, const String& jsonPayload) {
    if (WiFi.status() != WL_CONNECTED) return false;
    HTTPClient http;
    http.begin(String(SERVER_URL) + path);
    http.addHeader("Content-Type", "application/json");
    http.addHeader("X-Device-Token", DEVICE_SECRET_TOKEN);
    http.setConnectTimeout(800);
    http.setTimeout(1500);
    int code = http.POST(jsonPayload);
    http.end();
    return (code == HTTP_CODE_OK || code == HTTP_CODE_CREATED);
}

bool send_verified_attendance(const String& name, int finger_id) {
    return post_json("/api/attendance", "{\"name\":\"" + name + "\",\"finger_id\":" + String(finger_id) + ",\"verified\":true}");
}

bool send_verification_failed(const String& expected_name, int scanned_id) {
    return post_json("/api/verification_failed", "{\"expected_name\":\"" + expected_name + "\",\"scanned_id\":" + String(scanned_id) + "}");
}

bool send_verification_timeout(const String& expected_name) {
    return post_json("/api/verification_timeout", "{\"expected_name\":\"" + expected_name + "\"}");
}

bool send_enroll_progress(int id, int step, int percent, const String& msg) {
    return post_json("/api/enroll_progress", "{\"id\":" + String(id) + ",\"step\":" + String(step) + ",\"percent\":" + String(percent) + ",\"message\":\"" + msg + "\"}");
}

// =============================================================================
// TRIỂN KHAI CHẾ ĐỘ NGOẠI TUYẾN DỰ PHÒNG (FAIL-SAFE OFFLINE - YKIEN1)
// =============================================================================

struct OfflineLogEntry {
    int finger_id;
    unsigned long timestamp_ms;
};

static OfflineLogEntry g_offline_buffer[OFFLINE_BUFFER_MAX];
static int g_offline_buffer_count = 0;

bool is_wifi_connected() {
    return (WiFi.status() == WL_CONNECTED);
}

void reconnect_wifi_nonblocking() {
    static unsigned long lastReconnectAttempt = 0;
    if (WiFi.status() != WL_CONNECTED && millis() - lastReconnectAttempt > 8000) {
        lastReconnectAttempt = millis();
        Serial.println("[Network] Dang thu ket noi lai WiFi ngam...");
        WiFi.disconnect();
        WiFi.begin(WIFI_SSID, WIFI_PASS);
    }
}

bool is_server_online() {
    if (WiFi.status() != WL_CONNECTED) return false;

    HTTPClient http;
    String endpoint = String(SERVER_URL) + "/api/ping";
    http.begin(endpoint);
    http.setConnectTimeout(800); // 800ms connect timeout nhanh tránh lag loop (Lỗi 5)
    http.setTimeout(1200);       // 1.2s socket timeout
    int httpCode = http.GET();
    http.end();
    return (httpCode == 200);
}

void record_offline_open(int finger_id) {
    if (g_offline_buffer_count < OFFLINE_BUFFER_MAX) {
        g_offline_buffer[g_offline_buffer_count].finger_id = finger_id;
        g_offline_buffer[g_offline_buffer_count].timestamp_ms = millis();
        g_offline_buffer_count++;
        Serial.printf("[Offline ykien1] Da ghi nhan luot mo cua ID #%d vao bo nho dem (Tong: %d)\n", 
                      finger_id, g_offline_buffer_count);
    }
}

void flush_offline_opens_to_server() {
    if (g_offline_buffer_count == 0 || WiFi.status() != WL_CONNECTED) return;

    Serial.printf("[Offline Sync] Bat dau dong bo %d luot mo cua ngoai tuyen len Server...\n", g_offline_buffer_count);
    for (int i = 0; i < g_offline_buffer_count; i++) {
        String payload = "{\"finger_id\":" + String(g_offline_buffer[i].finger_id) + ",\"uptime_ms\":" + String(g_offline_buffer[i].timestamp_ms) + "}";
        post_json("/api/offline_sync", payload);
        delay(100);
    }

    g_offline_buffer_count = 0;
    Serial.println("[Offline Sync] Dong bo hoan tat!");
}

