import os
import sys

# Đảm bảo in tiếng Việt trên console Windows không bị UnicodeEncodeError
if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

import numpy as np
from insightface.app import FaceAnalysis

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

class FaceIDEngine:
    """
    Lớp đóng gói 2-Stage Pipeline (Detection + Alignment + ArcFace 512-D Embedding)
    sử dụng gói mô hình InsightFace chuẩn công nghiệp.
    """
    def __init__(self, model_name: str = config.MODEL_NAME, det_size: tuple = config.DET_SIZE):
        self.model_name = model_name
        self.det_size = det_size

        print(f"[FaceID Engine] Đang khởi tạo mô hình '{self.model_name}'...")
        # Lựa chọn provider: Ưu tiên CUDA nếu có GPU, ngược lại dùng CPU (an toàn trên Cloud/Linux không GPU)
        try:
            import onnxruntime as ort
            avail = ort.get_available_providers()
        except Exception:
            avail = ['CPUExecutionProvider']

        providers = [p for p in ['CUDAExecutionProvider', 'CPUExecutionProvider'] if p in avail] or ['CPUExecutionProvider']
        ctx_id = 0 if 'CUDAExecutionProvider' in providers else -1

        self.app = FaceAnalysis(
            name=self.model_name,
            root=config.MODELS_DIR,
            allowed_modules=['detection', 'recognition'],
            providers=providers
        )
        self.app.prepare(ctx_id=ctx_id, det_size=self.det_size)
        print(f"[FaceID Engine] Khởi tạo thành công ({providers[0]})! Kích thước dò tìm: {self.det_size}")

    def process_frame(self, frame: np.ndarray) -> list:
        """
        Thực hiện toàn bộ pipeline trên một khung hình BGR:
        1. Phát hiện khuôn mặt (SCRFD) -> Bounding Box + 5 điểm mốc Landmark
        2. Căn chỉnh affine warp về chuẩn 112x112
        3. Trích xuất đặc trưng ArcFace và chuẩn hóa L2 Normalization về độ dài 1

        :param frame: Khung hình BGR từ OpenCV
        :return: Danh sách các đối tượng Face đã có normed_embedding (512-D)
        """
        if frame is None or frame.size == 0:
            return []

        # InsightFace tự động phát hiện, căn chỉnh 5 điểm mốc và trích xuất embedding
        return self.app.get(frame)
