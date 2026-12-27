import cv2
import time
import sys
import os
import threading
import numpy as np

# Đảm bảo in tiếng Việt trên console Windows
if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import config
from core.engine import FaceIDEngine
from core.pose_quality import evaluate_face_quality, check_blur
from database.db_manager import DatabaseManager
from core.tracker import FaceTracker
from ui.hud_renderer import HUDRenderer

POSE_INSTRUCTIONS = {
    "CENTER": "1/5: Vui long NHIN THANG vao camera",
    "LEFT":   "2/5: Tu tu quay dau sang ben TRAI",
    "RIGHT":  "3/5: Tu tu quay dau sang ben PHAI",
    "UP":     "4/5: Tu tu NGUA MAT LEN tren",
    "DOWN":   "5/5: Tu tu CUI MAT XUONG duoi"
}

class FaceIDRecognizer:
    """
    Module Nhận diện khuôn mặt thời gian thực & Đăng ký sinh trắc học Face ID (Apple Style):
    - KIẾN TRÚC TÁCH BIỆT 2 LUỒNG (Decoupled Architecture):
      + Luồng 1 (Camera Capture): Đọc camera liên tục 30 FPS không bao giờ bị nghẽn.
      + Luồng 2 (AI Inference): Chạy phát hiện & trích xuất vector nền không làm đứng video.
      + Bộ dựng hình (HUD Renderer): Vẽ HUD và khung theo dõi ở 30 FPS mượt mà tuyệt đối.
    - Hỗ trợ 2 chế độ: Nhận diện cư dân (RECOGNITION) & Đăng ký 5 góc mặt (WEB ENROLLMENT).
    """
    def __init__(self, camera_src=config.CAMERA_INDEX, on_face_detected=None, engine=None, db=None):
        self.camera_src = camera_src
        self.on_face_detected = on_face_detected

        self.engine = engine if engine else FaceIDEngine()
        self.db = db if db else DatabaseManager()
        self.tracker = FaceTracker()

        # Quản lý luồng và đồng bộ dữ liệu
        self.is_running = True
        self.is_paused = False
        self.paused_user_name = ""
        self.camera_changed = False
        self.lock = threading.Lock()

        self.raw_frame = None
        self.display_frame = None
        self.fps = 0.0

        # Cơ chế chống spam nhận diện (Cooldown)
        self.cooldown_seconds = 5.0
        self.last_detection_times = {}

        # Chế độ kích hoạt quét mở cửa (False: Chỉ Giám Sát CCTV cho Chủ Trọ; True: Quét Mở Cửa 2FA cho Khách)
        self.enable_door_trigger = False

        # Dữ liệu hiển thị chế độ Nhận diện (Recognition State)
        self.tracked_faces = []

        # Quản lý chế độ Đăng ký Cư dân mới trên Web (Web Enrollment Mode)
        self.is_enrolling = False
        self.enroll_target_poses = config.TARGET_POSES
        self.enroll_pose_idx = 0
        self.enroll_captured = []
        self.enroll_pose_counts = {}
        self.enroll_last_capture_t = 0.0
        self.enroll_progress_callback = None
        self.enroll_complete_callback = None
        self.enroll_best_face_crop = None

        # Trạng thái HUD đăng ký (cập nhật từ luồng AI, render ở luồng hiển thị)
        self.enroll_hud_state = self._make_hud_state("CENTER", "NONE", 0, 15)
        self.enroll_duplicate_warning = ""

        # Hỗ trợ Webcam từ trình duyệt (Browser WebRTC/getUserMedia -> Cloud / Multi-client)
        self.browser_cam_enabled = os.getenv("CAMERA_MODE", "auto").lower() == "browser"
        self.local_camera_available = False
        self.last_external_frame_t = 0.0
        self._ext_fps_count = 0
        self._ext_fps_timer = time.time()

        self.capture_thread = None
        self.inference_thread = None
        # Khởi tạo khung hình chờ ngay lập tức để /video_feed không bao giờ trống khi mới bật server
        self.raw_frame = self._build_standby_frame(
            "AIOT GUARD // CAMERA STANDBY",
            "DANG KHOI TAO LUONG CAMERA...",
            "Neu dung tren Web/Dien thoai, hay bam 'Bat Webcam'"
        )

    @staticmethod
    def _make_hud_state(target_pose="CENTER", current_pose="NONE", samples=0, total=15, instruction=None, warning=""):
        return {
            "target_pose": target_pose,
            "current_pose": current_pose,
            "samples_captured": samples,
            "total_samples": total,
            "instruction": instruction if instruction is not None else POSE_INSTRUCTIONS.get(target_pose, ""),
            "warning_msg": warning
        }

    @property
    def is_network_cam(self) -> bool:
        """Kiểm tra nguồn camera hiện tại có phải là luồng mạng (RTSP / IP Phone) hay không."""
        return isinstance(self.camera_src, str) and (self.camera_src.startswith("rtsp://") or self.camera_src.startswith("http://"))

    def start_web_enrollment(self, on_progress=None, on_complete=None):
        """Kích hoạt chế độ đăng ký Face ID trực tiếp trên Web Dashboard."""
        with self.lock:
            self.is_enrolling = True
            self.enroll_target_poses = config.TARGET_POSES
            self.enroll_pose_idx = 0
            self.enroll_captured = []
            self.enroll_pose_counts = {p: 0 for p in self.enroll_target_poses}
            self.enroll_last_capture_t = 0.0
            self.enroll_progress_callback = on_progress
            self.enroll_complete_callback = on_complete
            self.enroll_best_face_crop = None
            self.enroll_duplicate_warning = ""
            total_needed = len(self.enroll_target_poses) * config.SAMPLES_PER_POSE
            self.enroll_hud_state = self._make_hud_state(self.enroll_target_poses[0], "NONE", 0, total_needed)
        print("[FaceID] Đã kích hoạt chế độ Đăng ký Face ID mượt mà 30 FPS!")

    def cancel_web_enrollment(self):
        """Hủy chế độ đăng ký, quay trở lại nhận diện bình thường."""
        with self.lock:
            self.is_enrolling = False
            self.enroll_captured = []
            self.enroll_progress_callback = None
            self.enroll_complete_callback = None
            self.enroll_best_face_crop = None
        print("[FaceID] Đã hủy chế độ đăng ký Face ID.")

    def pause(self, user_name: str = ""):
        """Tạm dừng nhận diện (khi chờ vân tay trong quy trình 2FA)."""
        self.is_paused = True
        self.paused_user_name = user_name
        print(f"[FaceID] Tạm dừng nhận diện. Đang chờ quét vân tay cho: {user_name}")

    def resume(self):
        """Tiếp tục nhận diện bình thường."""
        self.is_paused = False
        self.paused_user_name = ""
        print("[FaceID] Kích hoạt lại nhận diện khuôn mặt.")

    def set_door_trigger_enabled(self, enabled: bool):
        """
        Bật hoặc tắt chế độ kích hoạt mở cửa 2FA:
        - False: Chế độ Chỉ Giám Sát CCTV (Chủ trọ ngồi quản trị, chỉ xem video, KHÔNG kích hoạt mở cửa)
        - True: Chế độ Quét Mở Cửa 2FA (Khách đứng trước Kiosk hoặc camera ngoài cổng)
        """
        with self.lock:
            self.enable_door_trigger = bool(enabled)
            if not self.enable_door_trigger:
                self.is_paused = False
                self.paused_user_name = ""
        status_str = "BẬT (Khách quét mở cửa 2FA)" if self.enable_door_trigger else "TẮT (Chỉ giám sát CCTV - Chủ trọ)"
        print(f"[FaceID] Chế độ kích hoạt mở cửa: {status_str}")

    def switch_camera_source(self, new_src):
        """
        Chuyển đổi nguồn camera động giữa Webcam cục bộ và RTSP ngoài cổng / điện thoại (ykien2).
        """
        is_rtsp = isinstance(new_src, str) and (new_src.startswith("rtsp://") or new_src.startswith("http://"))
        with self.lock:
            self.browser_cam_enabled = False
            self.camera_src = new_src
            self.camera_changed = True
            # Nếu chuyển sang camera RTSP ngoài cổng thì tự động kích hoạt chế độ mở cửa
            if is_rtsp:
                self.enable_door_trigger = True
        print(f"[FaceID ykien2] Đã chuyển đổi nguồn Camera sang: {new_src}")

    def set_browser_camera_mode(self, enabled: bool):
        """Bật/tắt chế độ nhận khung hình từ Webcam trình duyệt người dùng (chạy trên Cloud)."""
        with self.lock:
            self.browser_cam_enabled = bool(enabled)
            self.camera_changed = True
            if not enabled:
                self.last_external_frame_t = 0.0
        print(f"[FaceID] Chế độ Webcam Trình Duyệt: {'BẬT' if enabled else 'TẮT'}")

    def push_external_frame(self, frame: np.ndarray):
        """Nhận khung hình BGR từ Webcam trình duyệt gửi lên qua Socket.IO/HTTP."""
        if frame is None or frame.size == 0:
            return
        now = time.time()
        with self.lock:
            self.raw_frame = frame
            self.last_external_frame_t = now
            self.browser_cam_enabled = True
            self._ext_fps_count += 1
            if (now - self._ext_fps_timer) >= 1.0:
                self.fps = self._ext_fps_count / (now - self._ext_fps_timer)
                self._ext_fps_count = 0
                self._ext_fps_timer = now

    def is_using_browser_cam(self) -> bool:
        """Kiểm tra đang nhận luồng video từ trình duyệt hay không."""
        with self.lock:
            return self.browser_cam_enabled or (time.time() - self.last_external_frame_t < 3.0)

    def _build_standby_frame(self, title: str, subtitle: str, hint: str) -> np.ndarray:
        standby = np.zeros((config.CAMERA_HEIGHT, config.CAMERA_WIDTH, 3), dtype=np.uint8)
        cv2.rectangle(standby, (20, 20), (config.CAMERA_WIDTH - 20, config.CAMERA_HEIGHT - 20), (50, 40, 25), 2)
        cv2.putText(standby, title, (55, 195), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (255, 255, 255), 2)
        cv2.putText(standby, subtitle, (55, 240), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (56, 189, 248), 1)
        cv2.putText(standby, hint, (55, 280), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (148, 163, 184), 1)
        cv2.putText(standby, f"TIME: {time.strftime('%H:%M:%S')}", (55, 320), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (100, 200, 100), 1)
        return standby

    def start(self):
        """Khởi động luồng đọc camera và luồng AI ngầm độc lập."""
        if not self.capture_thread or not self.capture_thread.is_alive():
            self.is_running = True
            self.capture_thread = threading.Thread(target=self._capture_worker, daemon=True)
            self.capture_thread.start()

            self.inference_thread = threading.Thread(target=self._inference_worker, daemon=True)
            self.inference_thread.start()
            print("[FaceID] Đã kích hoạt luồng camera và suy luận thời gian thực (Decoupled Threads).")

    def stop(self):
        """Dừng toàn bộ hệ thống."""
        self.is_running = False
        if self.capture_thread and self.capture_thread.is_alive():
            self.capture_thread.join(timeout=1.0)
        if self.inference_thread and self.inference_thread.is_alive():
            self.inference_thread.join(timeout=1.0)

    # =========================================================================
    # LUỒNG 1: ĐỌC CAMERA LIÊN TỤC VỚI TỐC ĐỘ CAO (CAPTURE WORKER)
    # =========================================================================
    def _capture_worker(self):
        """Luồng đọc Camera/RTSP tốc độ tối đa (30 FPS), tự động nhường khi dùng Webcam trình duyệt."""
        while self.is_running:
            # Nếu đang nhận frame từ Webcam trình duyệt -> không chiếm camera local
            if self.is_using_browser_cam():
                if (time.time() - self.last_external_frame_t) >= 3.0:
                    standby = self._build_standby_frame(
                        "CLOUD BROWSER CAMERA READY",
                        "CHO PHEP WEBCAM TREN TRINH DUYET DE QUET FACE ID",
                        "Bam nut 'Bat Webcam Trinh Duyet' tren man hinh..."
                    )
                    with self.lock:
                        self.raw_frame = standby
                time.sleep(0.25)
                continue

            with self.lock:
                raw_src = self.camera_src
                self.camera_changed = False

            is_rtsp = isinstance(raw_src, str) and (raw_src.startswith("rtsp://") or raw_src.startswith("http://"))
            src = raw_src if is_rtsp else (0 if (not raw_src or str(raw_src) == "0") else int(raw_src) if str(raw_src).isdigit() else raw_src)

            if is_rtsp:
                # Ép OpenCV dùng giao thức TCP cho RTSP để chống rớt gói tin và vỡ hình
                os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
                print(f"[FaceID ykien2] Đang kết nối luồng RTSP ngoài cổng / điện thoại: {src}")
            else:
                print(f"[FaceID] Đang kết nối Camera nội bộ (Webcam): {src}")

            cap = cv2.VideoCapture(src)

            if not cap.isOpened():
                self.local_camera_available = False
                # Nếu chưa có frame trình duyệt, tạo khung hình Standby hướng dẫn dùng Webcam trình duyệt
                if (time.time() - self.last_external_frame_t) >= 3.0:
                    title = "CAMERA NGOAI CONG // RTSP STANDBY" if is_rtsp else "CLOUD MODE // CHO WEBCAM TRINH DUYET"
                    sub = f"NGUON: {src}" if is_rtsp else "MAY CHU KHONG CO WEBCAM VAT LY"
                    hint = "DANG CHO TIN HIEU VIDEO..." if is_rtsp else "BAM 'BAT WEBCAM TRINH DUYET' DE SU DUNG FACE ID!"
                    standby = self._build_standby_frame(title, sub, hint)
                    with self.lock:
                        self.raw_frame = standby

                time.sleep(2.0)
                continue

            self.local_camera_available = True

            if not is_rtsp:
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.CAMERA_WIDTH)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.CAMERA_HEIGHT)
                cap.set(cv2.CAP_PROP_FPS, 30)
            else:
                # Đối với RTSP: Giảm kích thước bộ đệm xuống 1 để không bị trễ hình (Zero Latency)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

            fps_count = 0
            fps_timer = time.time()

            while self.is_running:
                # Kiểm tra nếu người dùng vừa đổi nguồn camera hoặc chuyển sang webcam trình duyệt
                if self.camera_changed or self.is_using_browser_cam():
                    with self.lock:
                        self.camera_changed = False
                    print("[FaceID] Chuyển đổi nguồn Camera. Đang giải phóng thiết bị cũ...")
                    break

                ret, frame = cap.read()
                if not ret or frame is None:
                    # Nếu mất frame RTSP tạm thời, ngủ ngắn rồi thử lại hoặc reconnect
                    time.sleep(0.02)
                    break

                with self.lock:
                    self.raw_frame = frame

                fps_count += 1
                now = time.time()
                if (now - fps_timer) >= 1.0:
                    self.fps = fps_count / (now - fps_timer)
                    fps_count = 0
                    fps_timer = now

                # Giữ nhịp ~30 FPS
                time.sleep(0.005)

            cap.release()

    # =========================================================================
    # LUỒNG 2: XỬ LÝ AI NHẬN DIỆN & ĐĂNG KÝ NGẦM (INFERENCE WORKER)
    # =========================================================================
    def _inference_worker(self):
        """Luồng xử lý mô hình AI ngầm, không ảnh hưởng đến độ mượt của video stream."""
        while self.is_running:
            frame = None
            with self.lock:
                if self.raw_frame is not None:
                    frame = self.raw_frame.copy()

            if frame is None:
                time.sleep(0.02)
                continue

            # -----------------------------------------------------------------
            # CHẾ ĐỘ 1: ĐANG THỰC HIỆN ĐĂNG KÝ FACE ID (WEB ENROLLMENT)
            # -----------------------------------------------------------------
            if self.is_enrolling:
                # Xử lý trích xuất vector trên KHUNG HÌNH GỐC để khớp hoàn toàn với nhận diện (Lỗi 1)
                faces = self.engine.process_frame(frame)

                warning_msg = ""
                current_detected_pose = "NONE"

                target_poses = self.enroll_target_poses
                cur_idx = self.enroll_pose_idx
                total_needed = len(target_poses) * config.SAMPLES_PER_POSE
                current_target_pose = target_poses[cur_idx] if cur_idx < len(target_poses) else "COMPLETE"
                instruction = POSE_INSTRUCTIONS.get(current_target_pose, "HOÀN TẤT ĐĂNG KÝ!")

                if len(faces) == 0:
                    warning_msg = "Khong tim thay khuon mat!"
                elif len(faces) > 1:
                    warning_msg = "Chi 1 nguoi dung truoc camera!"
                else:
                    face = faces[0]
                    eval_res = evaluate_face_quality(frame, face)

                    if not eval_res["valid"]:
                        warning_msg = eval_res["reason"]
                    else:
                        current_detected_pose = eval_res["pose"]

                        # Lưu lại ảnh khuôn mặt nhìn thẳng rõ nhất làm ảnh đại diện
                        if current_target_pose == "CENTER" and self.enroll_best_face_crop is None:
                            bx1, by1, bx2, by2 = eval_res["bbox"]
                            pad = 25
                            h_f, w_f = frame.shape[:2]
                            cy1, cy2 = max(0, by1 - pad), min(h_f, by2 + pad)
                            cx1, cx2 = max(0, bx1 - pad), min(w_f, bx2 + pad)
                            if cy2 > cy1 and cx2 > cx1:
                                self.enroll_best_face_crop = frame[cy1:cy2, cx1:cx2].copy()

                        # Nếu tư thế khuôn mặt khớp với góc mục tiêu
                        if current_detected_pose == current_target_pose:
                            now_c = time.time()
                            if (now_c - self.enroll_last_capture_t) >= config.CAPTURE_COOLDOWN_SEC:
                                new_emb = face.normed_embedding

                                # Kiểm tra trùng người tại góc CENTER đầu tiên (Lỗi 3)
                                if current_target_pose == "CENTER" and len(self.enroll_captured) == 0:
                                    m_name, m_score, m_uid = self.db.match(new_emb, threshold=0.52)
                                    if m_name != "Unknown":
                                        self.enroll_duplicate_warning = f"Khuôn mặt có nét tương đồng với '{m_name}' (ID #{m_uid}, độ khớp {int(m_score*100)}%)"

                                # Kiểm tra tính đa dạng mẫu: loại bỏ mẫu trùng khít với mẫu trước (Lỗi 2)
                                is_diverse = True
                                if self.enroll_captured:
                                    last_emb = self.enroll_captured[-1]
                                    sim_with_last = float(np.dot(new_emb, last_emb))
                                    if sim_with_last > 0.985:
                                        is_diverse = False

                                if is_diverse or (now_c - self.enroll_last_capture_t) >= 1.2:
                                    self.enroll_captured.append(new_emb)
                                    self.enroll_pose_counts[current_target_pose] += 1
                                    self.enroll_last_capture_t = now_c

                                    captured_len = len(self.enroll_captured)
                                    pct = int((captured_len / total_needed) * 100)

                                    if self.enroll_progress_callback:
                                        self.enroll_progress_callback({
                                            "pose": current_target_pose,
                                            "samples": captured_len,
                                            "total_needed": total_needed,
                                            "captured": captured_len,
                                            "total": total_needed,
                                            "percent": pct,
                                            "instruction": instruction
                                        })

                                    # Chuyển góc tiếp theo nếu đã đủ số mẫu
                                    if self.enroll_pose_counts[current_target_pose] >= config.SAMPLES_PER_POSE:
                                        self.enroll_pose_idx += 1
                                        if self.enroll_pose_idx >= len(target_poses):
                                            # ĐÃ HOÀN THÀNH TOÀN BỘ 5 GÓC!
                                            self.is_enrolling = False
                                            completed_embeds = list(self.enroll_captured)
                                            avatar = self.enroll_best_face_crop
                                            cb = self.enroll_complete_callback
                                            dup_warn = getattr(self, 'enroll_duplicate_warning', "")
                                            if cb:
                                                threading.Thread(target=cb, args=(completed_embeds, avatar, dup_warn), daemon=True).start()

                # Cập nhật trạng thái hiển thị HUD
                with self.lock:
                    self.enroll_hud_state = self._make_hud_state(
                        current_target_pose, current_detected_pose,
                        len(self.enroll_captured), total_needed, instruction, warning_msg
                    )

                # Nghỉ ngắn giữa các lần phân tích
                time.sleep(0.02)

            # -----------------------------------------------------------------
            # CHẾ ĐỘ 2: ĐANG CHỜ QUÉT VÂN TAY (2FA PAUSED)
            # -----------------------------------------------------------------
            elif self.is_paused:
                time.sleep(0.08)

            # -----------------------------------------------------------------
            # CHẾ ĐỘ 3: NHẬN DIỆN BÌNH THƯỜNG (RECOGNITION MODE)
            # -----------------------------------------------------------------
            else:
                faces = self.engine.process_frame(frame)
                detected_faces = []

                for face in faces:
                    conf = float(face.det_score)
                    # 1. Lọc độ tin cậy phát hiện (Lỗi 4)
                    if conf < config.CONF_THRESHOLD:
                        continue

                    bbox = face.bbox.astype(int).tolist()
                    x1, y1, x2, y2 = bbox[:4]
                    w = max(0, x2 - x1)
                    h = max(0, y2 - y1)
                    # 2. Bỏ qua khuôn mặt quá nhỏ ở xa (Lỗi 4)
                    if w < config.MIN_FACE_SIZE or h < config.MIN_FACE_SIZE:
                        continue

                    # 3. Lọc rung nhòe mờ khi chuyển động (Lỗi 4)
                    h_img, w_img = frame.shape[:2]
                    cy1, cy2 = max(0, y1), min(h_img, y2)
                    cx1, cx2 = max(0, x1), min(w_img, x2)
                    if cy2 > cy1 and cx2 > cx1:
                        face_crop = frame[cy1:cy2, cx1:cx2]
                        is_sharp, _ = check_blur(face_crop, threshold=config.MIN_BLUR_VAR * 0.8)
                        if not is_sharp:
                            continue

                    emb = face.normed_embedding

                    # Đối chiếu vector với Vector DB O(1)
                    matched_name, sim_score, matched_id = self.db.match(emb, threshold=config.RECOG_THRESHOLD)

                    detected_faces.append({
                        "bbox": bbox,
                        "label": matched_name,
                        "score": sim_score,
                        "user_id": matched_id
                    })

                # Cập nhật Tracker để làm mượt nhãn qua các frame
                tracked_results = self.tracker.update(detected_faces)

                with self.lock:
                    self.tracked_faces = tracked_results

                # Kích hoạt callback nếu nhận diện được cư dân hợp lệ VÀ ĐANG BẬT CHẾ ĐỘ QUÉT MỞ CỬA
                for res in tracked_results:
                    name = res['label']
                    score = res['score']

                    # CHỈ kích hoạt mở cửa 2FA khi enable_door_trigger == True (Kiosk hoặc Quét Mở Cửa)
                    # Nếu ở Chế độ Giám Sát CCTV (Chủ trọ) -> Không làm phiền, không kích hoạt mở cửa
                    if self.enable_door_trigger and name != "Unknown" and not self.is_paused and not self.is_enrolling:
                        now = time.time()
                        last_t = self.last_detection_times.get(name, 0.0)
                        if (now - last_t) >= self.cooldown_seconds:
                            self.last_detection_times[name] = now
                            print(f"[FaceID] Nhận diện cư dân: {name} (Độ tương đồng: {score:.2f})")
                            self.pause(name)

                            if self.on_face_detected:
                                threading.Thread(
                                    target=self.on_face_detected,
                                    args=(res.get('user_id'), name, score, frame.copy()),
                                    daemon=True
                                ).start()
                            break

                # Giãn nhịp suy luận khi ở chế độ CCTV (Chủ trọ chỉ xem giám sát) để tiết kiệm CPU
                time.sleep(0.08 if not self.enable_door_trigger else 0.03)

    # =========================================================================
    # BỘ XUẤT FRAME PHÁT TRỰC TIẾP CHO MJPEG STREAM (30+ FPS MƯỢT MÀ)
    # =========================================================================
    def get_latest_frame(self) -> np.ndarray:
        """
        Dựng giao diện HUD và bounding box trực tiếp trên khung hình camera mới nhất.
        Hàm này chạy tức thì (< 1ms), đảm bảo luồng video gửi lên web luôn đạt 30 FPS!
        """
        with self.lock:
            if self.raw_frame is None:
                return None
            frame = self.raw_frame.copy()
            is_enroll = self.is_enrolling
            is_paused = self.is_paused
            paused_name = self.paused_user_name
            enroll_hud = dict(self.enroll_hud_state)
            tracked = list(self.tracked_faces)
            fps_val = self.fps

        if is_enroll:
            # Gương lật và vẽ vòng tròn Face ID HUD
            display_frame = cv2.flip(frame, 1)
            HUDRenderer.draw_enrollment_hud(
                img=display_frame,
                target_pose=enroll_hud["target_pose"],
                current_pose=enroll_hud["current_pose"],
                samples_captured=enroll_hud["samples_captured"],
                total_samples=enroll_hud["total_samples"],
                instruction=enroll_hud["instruction"],
                warning_msg=enroll_hud["warning_msg"]
            )
        elif is_paused:
            display_frame = frame
            h, w = display_frame.shape[:2]
            cv2.rectangle(display_frame, (0, 0), (w, 65), (20, 20, 20), -1)
            cv2.putText(display_frame, f"DA NHAN DIEN: {paused_name}", (15, 26),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 230, 255), 2)
            cv2.putText(display_frame, "VUI LONG QUET VAN TAY TREN THIET BI DE MO CUA...", (15, 52),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)
        else:
            display_frame = frame
            # Vẽ các khung bounding box công nghệ
            for res in tracked:
                bbox = res['bbox']
                name = res['label']
                score = res['score']
                color = HUDRenderer.COLOR_GREEN if name != "Unknown" else HUDRenderer.COLOR_RED
                HUDRenderer.draw_corner_box(
                    img=display_frame,
                    bbox=bbox,
                    color=color,
                    label=name,
                    score=score
                )

        # Vẽ đồng hồ đo FPS mượt mà
        HUDRenderer.draw_fps(display_frame, fps_val)
        return display_frame

    def get_annotated_frame(self) -> np.ndarray:
        """Alias tương thích với app.py."""
        return self.get_latest_frame()

    def get_overlay_state(self) -> dict:
        """Trả về trạng thái bounding box / enrollment HUD để trình duyệt điện thoại tự vẽ ở 30 FPS."""
        with self.lock:
            w = int(self.raw_frame.shape[1]) if self.raw_frame is not None else config.CAMERA_WIDTH
            h = int(self.raw_frame.shape[0]) if self.raw_frame is not None else config.CAMERA_HEIGHT
            return {
                "width": w,
                "height": h,
                "fps": round(self.fps, 1),
                "is_enrolling": self.is_enrolling,
                "is_paused": self.is_paused,
                "paused_name": self.paused_user_name,
                "enroll_hud": dict(self.enroll_hud_state) if self.is_enrolling else None,
                "faces": [
                    {
                        "bbox": r["bbox"],
                        "label": r["label"],
                        "score": round(float(r["score"]), 3)
                    }
                    for r in self.tracked_faces
                ]
            }
