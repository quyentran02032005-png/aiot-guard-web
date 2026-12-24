import numpy as np
from collections import deque, Counter
import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

def calculate_iou(boxA, boxB) -> float:
    """Tính Intersection over Union (IoU) giữa 2 bounding box [x1, y1, x2, y2]."""
    xA = max(boxA[0], boxB[0])
    yA = max(boxA[1], boxB[1])
    xB = min(boxA[2], boxB[2])
    yB = min(boxA[3], boxB[3])

    interWidth = max(0, xB - xA)
    interHeight = max(0, yB - yA)
    interArea = interWidth * interHeight

    boxAArea = (boxA[2] - boxA[0]) * (boxA[3] - boxA[1])
    boxBArea = (boxB[2] - boxB[0]) * (boxB[3] - boxB[1])

    denom = float(boxAArea + boxBArea - interArea)
    if denom <= 0:
        return 0.0
    return interArea / denom

class TrackedFace:
    """Đại diện cho một khuôn mặt đang được theo dõi qua các frame."""
    def __init__(self, track_id: int, bbox: list, label: str, score: float):
        self.track_id = track_id
        self.bbox = np.array(bbox, dtype=float)
        self.age = 0
        self.time_since_update = 0

        # Bộ đệm lịch sử nhận diện để làm mượt nhãn (tránh nhấp nháy)
        self.history = deque(maxlen=config.SMOOTHING_BUFFER_SIZE)
        self.score_history = deque(maxlen=config.SMOOTHING_BUFFER_SIZE)

        self.history.append(label)
        self.score_history.append(score)

    def update(self, bbox: list, label: str, score: float):
        # Làm mượt tọa độ bounding box (Exponential Moving Average 70/30)
        self.bbox = 0.7 * np.array(bbox, dtype=float) + 0.3 * self.bbox
        self.time_since_update = 0
        self.age += 1

        self.history.append(label)
        self.score_history.append(score)

    def get_smoothed_label(self) -> tuple[str, float]:
        """
        Lấy nhãn nhận diện ổn định nhất bằng biểu quyết đa số (Majority Vote).
        """
        if not self.history:
            return "Unknown", 0.0

        # Đếm số lần xuất hiện của từng nhãn
        counter = Counter(self.history)
        most_common_label, count = counter.most_common(1)[0]

        # Tính điểm tin cậy trung bình của nhãn đó
        matching_scores = [s for l, s in zip(self.history, self.score_history) if l == most_common_label]
        avg_score = float(np.mean(matching_scores)) if matching_scores else 0.0

        return most_common_label, avg_score

class FaceTracker:
    """
    Module theo dõi khuôn mặt bằng IoU và làm mượt nhận diện qua thời gian.
    """
    def __init__(self, max_age: int = config.TRACKER_MAX_AGE, iou_thresh: float = config.TRACKER_IOU_THRESH):
        self.max_age = max_age
        self.iou_thresh = iou_thresh
        self.tracks: list[TrackedFace] = []
        self.next_id = 1

    def update(self, detected_faces: list[dict]) -> list[dict]:
        """
        Cập nhật trạng thái tracker với danh sách các khuôn mặt vừa phát hiện:
        :param detected_faces: List các dict {'bbox': [x1, y1, x2, y2], 'label': str, 'score': float, ...}
        :return: Danh sách khuôn mặt đã được gán track_id và nhãn smoothed
        """
        # Tăng thời gian chờ của các track hiện có
        for tr in self.tracks:
            tr.time_since_update += 1

        matched_tracks = set()
        matched_detections = set()

        # Ma trận ghép cặp bằng IoU
        if len(self.tracks) > 0 and len(detected_faces) > 0:
            iou_matrix = np.zeros((len(self.tracks), len(detected_faces)), dtype=float)
            for t_idx, tr in enumerate(self.tracks):
                for d_idx, det in enumerate(detected_faces):
                    iou_matrix[t_idx, d_idx] = calculate_iou(tr.bbox, det['bbox'])

            # Ghép cặp tham lam (Greedy matching) theo IoU cao nhất
            while True:
                max_iou = np.max(iou_matrix)
                if max_iou < self.iou_thresh:
                    break

                t_idx, d_idx = np.unravel_index(np.argmax(iou_matrix), iou_matrix.shape)
                tr = self.tracks[t_idx]
                det = detected_faces[d_idx]

                tr.update(det['bbox'], det['label'], det['score'])
                matched_tracks.add(t_idx)
                matched_detections.add(d_idx)

                # Vô hiệu hóa hàng và cột đã ghép
                iou_matrix[t_idx, :] = -1
                iou_matrix[:, d_idx] = -1

        # Tạo track mới cho các detection chưa được ghép
        for d_idx, det in enumerate(detected_faces):
            if d_idx not in matched_detections:
                new_track = TrackedFace(
                    track_id=self.next_id,
                    bbox=det['bbox'],
                    label=det['label'],
                    score=det['score']
                )
                self.next_id += 1
                self.tracks.append(new_track)

        # Xóa các track quá cũ không còn xuất hiện
        self.tracks = [tr for tr in self.tracks if tr.time_since_update <= self.max_age]

        # Trả về kết quả hiển thị đã được làm mượt
        output = []
        for tr in self.tracks:
            if tr.time_since_update == 0:  # Chỉ trả về các track có xuất hiện ở frame hiện tại
                smooth_label, smooth_score = tr.get_smoothed_label()
                output.append({
                    "track_id": tr.track_id,
                    "bbox": tr.bbox.astype(int).tolist(),
                    "label": smooth_label,
                    "score": smooth_score
                })

        return output

