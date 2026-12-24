import cv2
import numpy as np

class HUDRenderer:
    """
    Module vẽ giao diện đồ họa trực quan (HUD) trên OpenCV:
    - Bo góc góc cạnh công nghệ (Corner-style Bounding Boxes).
    - Vòng tròn định vị và chỉ dẫn quay đầu kiểu Face ID (Auto-guided Enrollment).
    - Thanh đo FPS, tiến trình và nhãn nhận diện.
    """

    # Bảng màu chuẩn hiện đại (BGR)
    COLOR_GREEN = (80, 220, 100)     # Người quen đã nhận diện
    COLOR_RED = (60, 60, 240)        # Người lạ (Unknown)
    COLOR_BLUE = (255, 180, 0)       # Đang theo dõi / Phân tích
    COLOR_YELLOW = (0, 220, 255)     # Cảnh báo / Chỉ dẫn tư thế
    COLOR_DARK = (20, 25, 35)        # Nền tối mờ
    COLOR_WHITE = (245, 245, 245)

    @staticmethod
    def draw_corner_box(img: np.ndarray, bbox: list, color: tuple, label: str = "", score: float = 0.0, line_len: int = 20, thickness: int = 2):
        """Vẽ khung viền 4 góc kiểu công nghệ cao (Sleek Corner Box)."""
        x1, y1, x2, y2 = map(int, bbox[:4])
        w = x2 - x1
        h = y2 - y1
        line_len = min(line_len, w // 4, h // 4)

        # Khung viền mờ toàn phần
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 1)

        # 4 góc dày nổi bật
        t = thickness
        # Góc trên - trái
        cv2.line(img, (x1, y1), (x1 + line_len, y1), color, t)
        cv2.line(img, (x1, y1), (x1, y1 + line_len), color, t)
        # Góc trên - phải
        cv2.line(img, (x2, y1), (x2 - line_len, y1), color, t)
        cv2.line(img, (x2, y1), (x2, y1 + line_len), color, t)
        # Góc dưới - trái
        cv2.line(img, (x1, y2), (x1 + line_len, y2), color, t)
        cv2.line(img, (x1, y2), (x1, y2 - line_len), color, t)
        # Góc dưới - phải
        cv2.line(img, (x2, y2), (x2 - line_len, y2), color, t)
        cv2.line(img, (x2, y2), (x2, y2 - line_len), color, t)

        # Nhãn tên và độ tương đồng
        if label:
            score_text = f" {int(score * 100)}%" if score > 0 else ""
            display_text = f"{label}{score_text}"

            (text_w, text_h), baseline = cv2.getTextSize(display_text, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
            y_tag = max(text_h + 10, y1)

            # Nền chữ
            cv2.rectangle(img, (x1, y_tag - text_h - 8), (x1 + text_w + 12, y_tag + 2), color, -1)
            cv2.putText(img, display_text, (x1 + 6, y_tag - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (10, 15, 20), 1, cv2.LINE_AA)

    @staticmethod
    def draw_fps(img: np.ndarray, fps: float):
        """Vẽ đồng hồ đo FPS ở góc trên cùng bên trái."""
        text = f"FPS: {fps:.1f}"
        cv2.rectangle(img, (15, 15), (120, 48), (20, 20, 20), -1)
        cv2.rectangle(img, (15, 15), (120, 48), (70, 70, 70), 1)
        cv2.putText(img, text, (24, 38), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 240, 255), 2, cv2.LINE_AA)

    @staticmethod
    def draw_enrollment_hud(img: np.ndarray, target_pose: str, current_pose: str, samples_captured: int, total_samples: int, instruction: str, warning_msg: str = ""):
        """
        Vẽ giao diện đăng ký khuôn mặt xoay đầu 5 hướng (Face ID Auto-Enrollment HUD).
        """
        h, w = img.shape[:2]
        center_x, center_y = w // 2, h // 2
        radius = int(min(w, h) * 0.32)

        # 1. Vẽ vòng tròn định vị trung tâm Face ID
        circle_color = HUDRenderer.COLOR_GREEN if (current_pose == target_pose and not warning_msg) else (180, 180, 180)
        cv2.circle(img, (center_x, center_y), radius, (40, 40, 40), 6, cv2.LINE_AA)
        cv2.circle(img, (center_x, center_y), radius, circle_color, 2, cv2.LINE_AA)

        # 2. Bảng thông tin tiến trình ở trên đỉnh
        cv2.rectangle(img, (center_x - 220, 15), (center_x + 220, 65), (15, 20, 30), -1)
        cv2.rectangle(img, (center_x - 220, 15), (center_x + 220, 65), (80, 80, 80), 1)

        pct = int((samples_captured / max(1, total_samples)) * 100)
        header_text = f"FACE ID ENROLLMENT: {samples_captured}/{total_samples} ({pct}%)"
        cv2.putText(img, header_text, (center_x - 195, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 230, 255), 2, cv2.LINE_AA)

        # Thanh tiến trình ngang mượt
        bar_w = 400
        bar_fill = int((bar_w * samples_captured) / max(1, total_samples))
        cv2.rectangle(img, (center_x - 200, 72), (center_x + 200, 78), (50, 50, 50), -1)
        if bar_fill > 0:
            cv2.rectangle(img, (center_x - 200, 72), (center_x - 200 + bar_fill, 78), HUDRenderer.COLOR_GREEN, -1)

        # 3. Chỉ dẫn hướng quay đầu phía dưới
        cv2.rectangle(img, (center_x - 280, h - 85), (center_x + 280, h - 25), (15, 20, 30), -1)
        
        status_color = HUDRenderer.COLOR_GREEN if (current_pose == target_pose) else HUDRenderer.COLOR_YELLOW
        cv2.rectangle(img, (center_x - 280, h - 85), (center_x + 280, h - 25), status_color, 1)

        cv2.putText(img, instruction, (center_x - 260, h - 55), cv2.FONT_HERSHEY_SIMPLEX, 0.65, status_color, 2, cv2.LINE_AA)
        curr_text = f"Tu the hien tai: {current_pose}"
        cv2.putText(img, curr_text, (center_x - 260, h - 35), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (180, 180, 180), 1, cv2.LINE_AA)

        # 4. Hiển thị cảnh báo nếu bị mờ hoặc không hợp lệ
        if warning_msg:
            cv2.rectangle(img, (center_x - 180, center_y + radius + 15), (center_x + 180, center_y + radius + 45), (0, 0, 180), -1)
            cv2.putText(img, warning_msg, (center_x - 165, center_y + radius + 36), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)

