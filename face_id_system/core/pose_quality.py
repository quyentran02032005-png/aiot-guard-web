import cv2
import numpy as np
import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

def check_blur(face_crop: np.ndarray, threshold: float = config.MIN_BLUR_VAR) -> tuple[bool, float]:
    """
    Kiểm tra độ nhòe chuyển động của khuôn mặt bằng phương sai toán tử Laplacian.
    :param face_crop: Ảnh cắt khuôn mặt (BGR).
    :param threshold: Ngưỡng tối thiểu (mặc định 60.0).
    :return: (is_clear, variance_value)
    """
    if face_crop is None or face_crop.size == 0:
        return False, 0.0

    gray = cv2.cvtColor(face_crop, cv2.COLOR_BGR2GRAY)
    laplacian_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    is_clear = (laplacian_var >= threshold)
    return is_clear, laplacian_var

def check_face_size(bbox: np.ndarray, min_size: int = config.MIN_FACE_SIZE) -> tuple[bool, int, int]:
    """
    Kiểm tra kích thước bounding box của khuôn mặt.
    :param bbox: [x1, y1, x2, y2]
    :return: (is_large_enough, width, height)
    """
    x1, y1, x2, y2 = map(int, bbox[:4])
    w = max(0, x2 - x1)
    h = max(0, y2 - y1)
    is_valid = (w >= min_size and h >= min_size)
    return is_valid, w, h

def estimate_head_pose_5pt(kps: np.ndarray) -> tuple[str, float, float]:
    """
    Ước lượng hướng quay đầu từ 5 điểm mốc đặc trưng (Eyes, Nose, Mouth Corners):
    - kps[0]: Mắt trái (theo góc nhìn ảnh)
    - kps[1]: Mắt phải
    - kps[2]: Đầu mũi
    - kps[3]: Khóe miệng trái
    - kps[4]: Khóe miệng phải

    :return: (pose_name, yaw_ratio, pitch_ratio)
             pose_name thuộc: ['CENTER', 'LEFT', 'RIGHT', 'UP', 'DOWN', 'UNCERTAIN']
    """
    if kps is None or len(kps) < 5:
        return "UNCERTAIN", 0.0, 0.0

    eye_l = kps[0]
    eye_r = kps[1]
    nose = kps[2]
    mouth_l = kps[3]
    mouth_r = kps[4]

    # Tâm giữa 2 mắt & tâm giữa 2 khóe miệng
    eye_mid = (eye_l + eye_r) / 2.0
    mouth_mid = (mouth_l + mouth_r) / 2.0

    # Khoảng cách giữa 2 mắt
    eye_dist = np.linalg.norm(eye_r - eye_l) + 1e-6

    # 1. Tính độ lệch Yaw (Ngang: Trái / Phải)
    # Tỷ lệ khoảng cách ngang của mũi so với trung điểm 2 mắt
    yaw_ratio = float((nose[0] - eye_mid[0]) / eye_dist)

    # 2. Tính độ lệch Pitch (Dọc: Ngửa / Cúi)
    # Khoảng cách dọc từ mắt đến miệng
    vertical_span = float(abs(mouth_mid[1] - eye_mid[1])) + 1e-6
    # Khoảng cách dọc từ mắt đến mũi
    vertical_nose = float(nose[1] - eye_mid[1])
    pitch_ratio = float(vertical_nose / vertical_span)

    # Phân loại góc hướng đầu (5 buckets):
    # Ưu tiên kiểm tra Pitch trước (ngửa lên hoặc cúi xuống)
    if pitch_ratio <= config.PITCH_UP_LIMIT:
        return "UP", yaw_ratio, pitch_ratio
    elif pitch_ratio >= config.PITCH_DOWN_LIMIT:
        return "DOWN", yaw_ratio, pitch_ratio

    # Kiểm tra Yaw (Khi phân tích trên ảnh gốc, hướng lệch mũi được ánh xạ theo góc nhìn màn hình gương)
    if yaw_ratio >= config.YAW_TURN_LIMIT:
        return "LEFT", yaw_ratio, pitch_ratio
    elif yaw_ratio <= -config.YAW_TURN_LIMIT:
        return "RIGHT", yaw_ratio, pitch_ratio

    # Nếu nằm trong vùng trung tâm
    if abs(yaw_ratio) <= config.YAW_CENTER_LIMIT and (0.46 <= pitch_ratio <= 0.68):
        return "CENTER", yaw_ratio, pitch_ratio

    return "UNCERTAIN", yaw_ratio, pitch_ratio

def evaluate_face_quality(frame: np.ndarray, face) -> dict:
    """
    Đánh giá toàn diện chất lượng khuôn mặt (Anti-Garbage Filter) cho quá trình Enrollment & Recognition.
    :param frame: Khung hình gốc (BGR).
    :param face: Đối tượng Face từ InsightFace chứa bbox, kps, det_score.
    :return: dict kết quả kiểm tra chi tiết.
    """
    bbox = face.bbox
    kps = face.kps
    conf = float(face.det_score)

    h_img, w_img = frame.shape[:2]
    x1, y1, x2, y2 = map(int, bbox[:4])
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w_img, x2), min(h_img, y2)

    def _bad(reason, blur_val=0.0):
        return {
            "valid": False,
            "reason": reason,
            "pose": "UNCERTAIN",
            "conf": conf,
            "blur_var": blur_val,
            "bbox": [x1, y1, x2, y2]
        }

    # 1. Kiểm tra kích thước bounding box
    is_size_ok, w, h = check_face_size(np.array([x1, y1, x2, y2]))
    if not is_size_ok:
        return _bad(f"Khuôn mặt quá nhỏ ({w}x{h} < {config.MIN_FACE_SIZE}px)")

    # 2. Kiểm tra độ tin cậy phát hiện
    if conf < config.CONF_THRESHOLD:
        return _bad(f"Độ tin cậy thấp ({conf:.2f} < {config.CONF_THRESHOLD})")

    # 3. Kiểm tra độ sắc nét (chống nhòe chuyển động)
    face_crop = frame[y1:y2, x1:x2]
    is_sharp, blur_var = check_blur(face_crop)
    if not is_sharp:
        return _bad(f"Ảnh bị mờ/nhòe ({blur_var:.1f} < {config.MIN_BLUR_VAR})", blur_var)

    # 4. Ước lượng tư thế đầu (Yaw/Pitch)
    pose, yaw_r, pitch_r = estimate_head_pose_5pt(kps)

    return {
        "valid": True,
        "reason": "OK",
        "pose": pose,
        "conf": conf,
        "blur_var": blur_var,
        "yaw_ratio": yaw_r,
        "pitch_ratio": pitch_r,
        "bbox": [x1, y1, x2, y2],
        "kps": kps
    }

