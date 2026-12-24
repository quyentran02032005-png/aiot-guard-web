import os
import sys
import json
import numpy as np
from datetime import datetime

# Đảm bảo in tiếng Việt không lỗi encoding trên Windows
if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

class DatabaseManager:
    """
    Quản lý cơ sở dữ liệu Vector cục bộ:
    - users.json: Lưu thông tin định danh (user_id, name, ngày tạo, số mẫu).
    - embeddings.npz: Lưu trữ ma trận vector Centroid (M x 512) & các vector góc tư thế (N x 512).
    - Hỗ trợ so khớp nhanh O(1) qua phép nhân ma trận Dot Product (Cosine Similarity).
    """
    def __init__(self, storage_dir: str = config.STORAGE_DIR):
        self.storage_dir = storage_dir
        self.users_file = os.path.join(storage_dir, "users.json")
        self.embeddings_file = os.path.join(storage_dir, "embeddings.npz")

        os.makedirs(self.storage_dir, exist_ok=True)

        self.users = {}               # {user_id: {"name": str, "created_at": str, ...}}
        self.user_ids = []           # Danh sách user_id tương ứng với các hàng của ma trận
        self.centroids = None         # np.ndarray shape (M, 512)
        self.pose_embeddings = {}    # {user_id: np.ndarray shape (K, 512)}

        self.load()

    def load(self):
        """Nạp dữ liệu từ ổ cứng vào RAM."""
        # 1. Đọc metadata người dùng
        if os.path.exists(self.users_file):
            try:
                with open(self.users_file, "r", encoding="utf-8") as f:
                    self.users = json.load(f)
            except Exception as e:
                print(f"[DB Manager] Cảnh báo khi đọc {self.users_file}: {e}")
                self.users = {}
        else:
            self.users = {}

        # 2. Đọc ma trận vector đặc trưng
        if os.path.exists(self.embeddings_file):
            try:
                data = np.load(self.embeddings_file, allow_pickle=True)
                self.user_ids = list(data.get("user_ids", []))
                self.centroids = data.get("centroids", None)
                if "pose_data" in data:
                    self.pose_embeddings = data["pose_data"].item()
                else:
                    self.pose_embeddings = {}
                
                print(f"[DB Manager] Đã nạp {len(self.user_ids)} người dùng vào Vector Database.")
            except Exception as e:
                print(f"[DB Manager] Lỗi khi nạp {self.embeddings_file}: {e}")
                self.user_ids = []
                self.centroids = None
                self.pose_embeddings = {}
        else:
            self.user_ids = []
            self.centroids = None
            self.pose_embeddings = {}

    def save(self):
        """Lưu toàn bộ dữ liệu RAM xuống ổ cứng."""
        # 1. Lưu metadata
        with open(self.users_file, "w", encoding="utf-8") as f:
            json.dump(self.users, f, ensure_ascii=False, indent=2)

        # 2. Lưu vector embeddings
        if self.centroids is not None and len(self.user_ids) > 0:
            np.savez_compressed(
                self.embeddings_file,
                user_ids=np.array(self.user_ids),
                centroids=self.centroids,
                pose_data=self.pose_embeddings
            )
        elif os.path.exists(self.embeddings_file):
            os.remove(self.embeddings_file)

    def add_user(self, user_id: str, name: str, sample_embeddings: list[np.ndarray], pose_dict: dict = None) -> bool:
        """
        Thêm người dùng mới với danh sách vector đặc trưng:
        1. Tính toán Centroid Vector = Trung bình cộng các vector mẫu rồi chuẩn hóa L2.
        2. Lưu ma trận các vector góc nghiêng (Pose Embeddings).
        """
        if not sample_embeddings:
            return False

        user_id = str(user_id).strip()
        name = str(name).strip()

        # Tính centroid (vector đại diện trung tâm)
        samples_matrix = np.array(sample_embeddings, dtype=np.float32)
        mean_vec = np.mean(samples_matrix, axis=0)
        norm = np.linalg.norm(mean_vec)
        centroid = (mean_vec / norm).astype(np.float32) if norm > 1e-6 else mean_vec

        # Lưu metadata
        self.users[user_id] = {
            "name": name,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "num_samples": len(sample_embeddings)
        }

        # Lưu pose embeddings
        self.pose_embeddings[user_id] = samples_matrix

        # Cập nhật danh sách và ma trận centroids
        if user_id in self.user_ids:
            idx = self.user_ids.index(user_id)
            self.centroids[idx] = centroid
        else:
            self.user_ids.append(user_id)
            if self.centroids is None or len(self.centroids) == 0:
                self.centroids = centroid.reshape(1, -1)
            else:
                self.centroids = np.vstack([self.centroids, centroid.reshape(1, -1)])

        self.save()
        print(f"[DB Manager] Đăng ký thành công người dùng: {name} (ID: {user_id}, {len(sample_embeddings)} mẫu vector).")
        return True

    def delete_user(self, user_id: str) -> bool:
        """Xóa người dùng khỏi cơ sở dữ liệu."""
        user_id = str(user_id).strip()
        if user_id not in self.users:
            return False

        del self.users[user_id]
        if user_id in self.pose_embeddings:
            del self.pose_embeddings[user_id]

        if user_id in self.user_ids:
            idx = self.user_ids.index(user_id)
            self.user_ids.pop(idx)
            self.centroids = np.delete(self.centroids, idx, axis=0)
            if len(self.user_ids) == 0:
                self.centroids = None

        self.save()
        print(f"[DB Manager] Đã xóa người dùng ID: {user_id}")
        return True

    def update_user_name(self, user_id: str, new_name: str) -> bool:
        """Cập nhật tên người dùng trong Vector DB để đồng bộ với SQLite."""
        user_id = str(user_id).strip()
        if user_id in self.users:
            self.users[user_id]["name"] = str(new_name).strip()
            self.save()
            return True
        return False

    def match(self, live_embedding: np.ndarray, threshold: float = config.RECOG_THRESHOLD) -> tuple[str, float, str]:
        """
        So khớp vector trực tiếp với toàn bộ cơ sở dữ liệu bằng Cosine Similarity:
        :param live_embedding: Vector 512-D L2-normalized của khuôn mặt đang nhận diện.
        :param threshold: Ngưỡng tối thiểu (mặc định 0.48).
        :return: (user_name, similarity_score, user_id)
        """
        if self.centroids is None or len(self.user_ids) == 0 or live_embedding is None:
            return "Unknown", 0.0, None

        # 1. So khớp nhanh với toàn bộ Centroid bằng Dot Product: Shape (M,)
        sims = np.dot(self.centroids, live_embedding)
        best_idx = int(np.argmax(sims))
        best_sim = float(sims[best_idx])
        best_uid = self.user_ids[best_idx]

        # 2. Đối chiếu bổ sung với các góc quay (Pose Embeddings) của ứng viên sáng giá nhất
        if best_uid in self.pose_embeddings:
            pose_sims = np.dot(self.pose_embeddings[best_uid], live_embedding)
            max_pose_sim = float(np.max(pose_sims))
            # Lấy điểm số cao nhất giữa centroid và các góc nghiêng
            best_sim = max(best_sim, max_pose_sim)

        # 3. Quyết định định danh
        if best_sim >= threshold:
            user_name = self.users.get(best_uid, {}).get("name", best_uid)
            return user_name, best_sim, best_uid

        return "Unknown", best_sim, None

