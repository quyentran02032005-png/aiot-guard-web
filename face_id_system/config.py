import os
import sys

# Đường dẫn thư mục gốc của hệ thống Face ID (hỗ trợ cả PyInstaller frozen exe)
if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
    BASE_DIR = os.path.join(sys._MEIPASS, "face_id_system")
    APP_DATA_ROOT = os.getenv("DATA_DIR", os.path.dirname(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    APP_DATA_ROOT = os.getenv("DATA_DIR", "")

MODELS_DIR = os.getenv("MODELS_DIR", os.path.join(BASE_DIR, "models"))
os.makedirs(MODELS_DIR, exist_ok=True)

# Cấu hình Mô hình InsightFace
# "buffalo_sc": Phiên bản siêu nhẹ, tối ưu cho CPU (SCRFD 500M + MobileFaceNet 512-D)
# "buffalo_l": Phiên bản độ chính xác cao nhất (SCRFD 10G + ArcFace ResNet50 512-D)
MODEL_NAME = os.getenv("FACE_MODEL_NAME", "buffalo_sc")
DET_SIZE = (320, 320)
EMBEDDING_DIM = 512

# Cấu hình Camera - Mặc định 640x480 để đạt 30 FPS mượt mà trên CPU
CAMERA_INDEX = int(os.getenv("CAMERA_INDEX", 0))
CAMERA_WIDTH = int(os.getenv("CAMERA_WIDTH", 640))
CAMERA_HEIGHT = int(os.getenv("CAMERA_HEIGHT", 480))

# Bộ lọc chất lượng khuôn mặt (Stage 1 Quality Filter)
CONF_THRESHOLD = 0.55       # Ngưỡng tin cậy phát hiện khuôn mặt tối thiểu
MIN_FACE_SIZE = 70          # Kích thước khung hình tối thiểu (width, height >= 70px)
MIN_BLUR_VAR = 35.0         # Phương sai Laplacian tối thiểu (chống rung nhòe, phù hợp webcam)

# Ngưỡng nhận diện Cosine Similarity (Stage 3 Identity Resolution)
RECOG_THRESHOLD = 0.48      # Ngưỡng độ tương đồng Cosine để xác nhận danh tính

# Cấu hình theo dõi và làm mượt nhãn (Tracker & Smoothing)
TRACKER_MAX_AGE = 10        # Số frame tối đa giữ track khi mất dấu
TRACKER_IOU_THRESH = 0.35   # Ngưỡng IoU tối thiểu để gán bounding box
SMOOTHING_BUFFER_SIZE = 5   # Số frame lấy biểu quyết nhãn đa số (Majority Vote)

# Cấu hình Đăng ký tự động 5 hướng (Face ID Auto-Enrollment)
TARGET_POSES = ["CENTER", "LEFT", "RIGHT", "UP", "DOWN"]
SAMPLES_PER_POSE = 3        # Số mẫu vector hợp lệ mỗi hướng (Tổng = 15 vector)
CAPTURE_COOLDOWN_SEC = 0.5  # Khoảng cách tối thiểu giữa 2 lần chụp liên tiếp (0.5s để tạo đa dạng góc & biểu cảm)

# Ngưỡng góc đầu ước lượng từ 5 điểm mốc (Yaw / Pitch Estimation)
YAW_CENTER_LIMIT = 0.12     # |Yaw| <= 0.12 là hướng thẳng
YAW_TURN_LIMIT = 0.18       # |Yaw| >= 0.18 là quay hẳn sang trái/phải
PITCH_UP_LIMIT = 0.44       # Tỷ lệ dọc <= 0.44 là ngửa mặt lên (UP)
PITCH_DOWN_LIMIT = 0.72     # Tỷ lệ dọc >= 0.72 là cúi mặt xuống (DOWN)

# Đường dẫn lưu trữ cơ sở dữ liệu vector (hỗ trợ DATA_DIR khi chạy Cloud / Docker)
STORAGE_DIR = os.path.join(APP_DATA_ROOT, "face_storage") if APP_DATA_ROOT else os.path.join(BASE_DIR, "database", "storage")

