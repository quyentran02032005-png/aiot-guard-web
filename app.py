import os
import sys
import io
import base64
import zipfile
import cv2
import numpy as np
import time
import requests
import threading
import uuid
from collections import deque
from datetime import datetime
from functools import wraps
from flask import Flask, Response, request, jsonify, render_template, send_from_directory, send_file, make_response, session, redirect, url_for
from flask_socketio import SocketIO

from db_handler import DatabaseHandler
from face_id_system.recognize import FaceIDRecognizer

# Hỗ trợ chạy cả từ source lẫn file .exe đóng gói (PyInstaller)
if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
    RESOURCE_DIR = sys._MEIPASS
    RUNTIME_DIR = os.path.dirname(sys.executable)
else:
    RESOURCE_DIR = os.path.dirname(os.path.abspath(__file__))
    RUNTIME_DIR = RESOURCE_DIR

# Khởi tạo Flask App và SocketIO với CORS
app = Flask(
    __name__,
    template_folder=os.path.join(RESOURCE_DIR, "templates"),
    static_folder=os.path.join(RESOURCE_DIR, "static")
)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'smart_apartment_secret_key')
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

# Cấu hình tài khoản đăng nhập Chủ trọ / Quản trị viên
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")
DEVICE_SECRET = os.getenv("DEVICE_SECRET", "guard_secret_2026")

def admin_required(f):
    """Decorator bảo vệ các route chỉ dành riêng cho Chủ trọ."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('is_admin'):
            if request.path.startswith('/api/'):
                return jsonify({"status": "error", "message": "Yêu cầu đăng nhập tài khoản chủ trọ!"}), 401
            return redirect(url_for('login', next=request.path))
        return f(*args, **kwargs)
    return decorated_function

def device_or_admin_required(f):
    """Decorator bảo vệ các API endpoint: Chỉ ESP32 có token hợp lệ hoặc Chủ trọ mới được truy cập."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        token = request.headers.get("X-Device-Token") or request.args.get("token")
        if token == DEVICE_SECRET or session.get("is_admin"):
            return f(*args, **kwargs)
        return jsonify({"status": "error", "message": "Xác thực thiết bị không hợp lệ (Unauthorized device)!"}), 401
    return decorated_function

@app.context_processor
def inject_admin_status():
    """Tự động truyền biến is_admin vào tất cả file template Jinja2."""
    return dict(is_admin=session.get('is_admin', False))

# Cấu hình đường dẫn và tham số hệ thống (hỗ trợ DATA_DIR cho Cloud/Docker Persistent Disk)
DATA_DIR = os.getenv("DATA_DIR", RUNTIME_DIR)
os.makedirs(DATA_DIR, exist_ok=True)

ESP32_IP = os.getenv("ESP32_IP", "192.168.137.212")
# ESP32_MODE: "auto" (thử phần cứng thật, tự chuyển sang chế độ ảo nếu ở trên Cloud/không có mạch),
#             "hardware" (chỉ phần cứng thật), "virtual" (mô phỏng hoàn toàn trên Web)
ESP32_MODE = os.getenv("ESP32_MODE", "auto").lower()
RTSP_URL = os.getenv("RTSP_URL", "")  # Để trống hoặc "0" nếu dùng webcam
PROOF_DIR = os.path.join(DATA_DIR, "captured_proofs")
DIST_DIR = os.path.join(RUNTIME_DIR, "dist")
os.makedirs(PROOF_DIR, exist_ok=True)

# Khởi tạo Cơ sở dữ liệu SQLite
db = DatabaseHandler(os.path.join(DATA_DIR, "attendance.db"))

# Hàng đợi lệnh cho ESP32 kết nối chiều ra (Outbound Cloud Polling)
esp32_command_queue = deque(maxlen=50)
esp32_queue_lock = threading.Lock()
esp32_last_poll_info = {"last_seen": 0.0, "rssi": -60, "ip": ""}


def is_esp32_cloud_polling_active() -> bool:
    return (time.time() - esp32_last_poll_info["last_seen"]) < 12.0


def send_esp32_command(endpoint: str, params: dict = None, timeout: float = 2.5) -> tuple[bool, str]:
    """
    Gửi lệnh điều khiển tới ESP32 qua 3 lớp:
    1. Outbound Cloud Polling (nếu ESP32 thật đang poll server qua Internet)
    2. HTTP LAN trực tiếp tới ESP32_IP (nếu chạy mạng nội bộ)
    3. Virtual Hardware Mode (nếu ESP32_MODE là auto/virtual và không thấy phần cứng)
    Trả về (ok, mode) với mode in ("cloud_esp32", "lan_esp32", "virtual", "offline")
    """
    params = dict(params or {})

    if ESP32_MODE == "virtual":
        return True, "virtual"

    # Lớp 1: ESP32 thật kết nối outbound từ Internet
    if is_esp32_cloud_polling_active():
        with esp32_queue_lock:
            esp32_command_queue.append({"endpoint": endpoint, "params": params, "ts": time.time()})
        return True, "cloud_esp32"

    # Lớp 2: Gọi HTTP LAN trực tiếp tới ESP32_IP (bỏ qua nhanh nếu trên Cloud / IP rỗng)
    if ESP32_IP and ESP32_IP.lower() not in ("none", "disabled", "virtual"):
        req_params = dict(params)
        req_params["token"] = DEVICE_SECRET
        try:
            r = requests.get(f"http://{ESP32_IP}/{endpoint.lstrip('/')}", params=req_params, timeout=timeout)
            if r.status_code == 200:
                return True, "lan_esp32"
        except requests.exceptions.RequestException as e:
            print(f"[Bridge] ESP32 LAN ({ESP32_IP}/{endpoint}) không phản hồi: {e}")

    # Lớp 3: Tự động kích hoạt Chế độ Mô phỏng trên Web (Cloud Demo) nếu ESP32_MODE == "auto"
    if ESP32_MODE == "auto":
        return True, "virtual"

    return False, "offline"

# Quản lý phiên xác thực ra vào 2 lớp đang chờ quét vân tay
pending_auth = None
pending_auth_lock = threading.Lock()

# Quản lý các phiên đăng ký Face ID cư dân mới từ Web
pending_enrollments = {}
enrollment_lock = threading.Lock()

def face_detected_callback(user_id, name: str, score: float, original_frame):
    """
    BƯỚC 1: AI Vision nhận diện khuôn mặt cư dân
    - CHỈ xử lý khi đang ở chế độ Quét Mở Cửa 2FA (Khách thuê tại Kiosk hoặc camera cổng)
    - Nếu Chủ trọ đang ngồi quản trị trên Dashboard -> Không quét, chỉ hiển thị CCTV
    """
    global pending_auth

    # Bảo vệ: Nếu không bật chế độ mở cửa (Chỉ Giám Sát CCTV) -> Bỏ qua, không gọi ESP32
    if not getattr(ai_vision, 'enable_door_trigger', False):
        return

    timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    file_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    # 1. Lưu ảnh bằng chứng lượt ra vào
    clean_name = "".join(c for c in name if c.isalnum() or c in (' ', '_', '-')).strip()
    filename = f"{clean_name}_{file_timestamp}.jpg"
    filepath = os.path.join(PROOF_DIR, filename)
    cv2.imwrite(filepath, original_frame)
    image_url = f"/proofs/{filename}"

    def reset_flow(msg=None, log_method=None):
        if log_method:
            db.log_access(name=name, room_number="Chưa rõ", method=log_method, 
                          image_path=filepath, log_time=timestamp_str, status="FAILED",
                          similarity_score=round(float(score), 3))
        if msg:
            socketio.emit("auth_step", {"step": "FAILED", "name": name, "message": msg})
            time.sleep(2.5)
        ai_vision.resume()
        socketio.emit("auth_step", {"step": "SCANNING_FACE"})

    # 2. Tra cứu cư dân theo user_id trước để tránh lệch tên khi đổi tên trên Web (Lỗi 2)
    resident = db.get_resident_by_user_id(str(user_id)) if user_id else None
    if not resident:
        resident = db.get_resident_by_name(name)

    # 3. Kiểm tra Tạm khóa (Lỗi 1)
    if resident and resident.get("is_active") == 0:
        print(f"[FaceID] Cư dân {name} đã bị tạm khóa quyền ra vào!")
        return reset_flow(f"Cư dân {name} đã bị tạm khóa quyền ra vào!", "Bị từ chối (Tạm khóa)")

    # 4. Kiểm tra quyền ra vào và mã vân tay (Lỗi 2)
    if not resident or not resident.get("finger_id"):
        print(f"[FaceID] Từ chối: Cư dân {name} chưa được cấu hình vân tay trong hệ thống!")
        return reset_flow(f"Cư dân {name} chưa được cấu hình vân tay!", "Bị từ chối (Chưa có vân tay)")

    room_number = resident.get("room_number", "Chưa rõ")
    expected_finger_id = resident.get("finger_id")

    with pending_auth_lock:
        pending_auth = {
            "user_id": str(user_id) if user_id else str(resident.get("user_id")),
            "name": name,
            "room_number": room_number,
            "expected_id": expected_finger_id,
            "image_path": filepath,
            "image_url": image_url,
            "similarity_score": round(float(score), 3),
            "time": timestamp_str
        }

    # 5. Gửi lệnh tới ESP32 (hỗ trợ LAN, Cloud Polling, hoặc Chế độ Mô phỏng Web)
    esp32_ok, hw_mode = send_esp32_command(
        "prompt_fingerprint",
        params={"name": name, "id": expected_finger_id},
        timeout=2.0
    )

    if not esp32_ok:
        with pending_auth_lock:
            pending_auth = None
        return reset_flow("Không thể kết nối với phần cứng ESP32!", "Lỗi kết nối ESP32")

    is_virtual = (hw_mode == "virtual")
    if is_virtual:
        print(f"[Bridge] Chế độ Demo/Cloud (ESP32 Ảo): Đang chờ xác nhận vân tay trên Web cho '{name}' (ID #{expected_finger_id}).")
    else:
        print(f"[Bridge] Đã gửi lệnh quét vân tay ({hw_mode}) cho '{name}' ({room_number}, ID: {expected_finger_id}).")

    # Watchdog 25s: Tự giải phóng camera nếu ESP32 bị treo hoặc ngắt kết nối (Lỗi 4)
    def watchdog_check(check_time):
        time.sleep(25)
        global pending_auth
        with pending_auth_lock:
            if pending_auth and pending_auth.get("time") == check_time:
                print("[Watchdog] Quá 25s không có phản hồi từ ESP32, tự động hủy phiên và mở lại camera.")
                pending_auth = None
                ai_vision.resume()
                socketio.emit("auth_step", {"step": "TIMEOUT", "message": "Hết thời gian chờ phần cứng. Đã đặt lại camera."})
                socketio.emit("auth_step", {"step": "SCANNING_FACE"})

    threading.Thread(target=watchdog_check, args=(timestamp_str,), daemon=True).start()

    # 6. Phát sự kiện lên Dashboard chuyển trạng thái kèm điểm số thật (Lỗi 5 & 6)
    socketio.emit("auth_step", {
        "step": "WAITING_FINGERPRINT",
        "name": name,
        "room_number": room_number,
        "image_url": image_url,
        "expected_id": expected_finger_id,
        "finger_id": expected_finger_id,
        "virtual_hardware": is_virtual,
        "similarity_score": round(float(score) * 100, 1),
        "time": timestamp_str
    })

# Khởi tạo module Face ID Realtime Recognizer
ai_vision = FaceIDRecognizer(
    camera_src=RTSP_URL if RTSP_URL else 0,
    on_face_detected=face_detected_callback
)
ai_vision.start()

class MjpegBroadcaster:
    """Bộ đệm phát video MJPEG Single-Producer Multi-Consumer (Nén 1 lần, phát cho nhiều client)."""
    def __init__(self, vision_source, fps=30, quality=80):
        self.vision = vision_source
        self.interval = 1.0 / fps
        self.encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), quality]
        self._lock = threading.Lock()
        self._condition = threading.Condition(self._lock)
        self._latest_jpeg = None
        self._frame_seq = 0
        self._running = False
        self._active_clients = 0

    def start(self):
        self._running = True
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self):
        while self._running:
            if self._active_clients <= 0:
                time.sleep(0.2)
                continue

            start_t = time.time()
            frame = self.vision.get_annotated_frame()
            if frame is not None:
                ret, buf = cv2.imencode('.jpg', frame, self.encode_params)
                if ret:
                    jpeg_bytes = buf.tobytes()
                    with self._condition:
                        self._latest_jpeg = jpeg_bytes
                        self._frame_seq += 1
                        self._condition.notify_all()

            elapsed = time.time() - start_t
            time.sleep(max(0.005, self.interval - elapsed))

    def generate(self):
        with self._lock:
            self._active_clients += 1
        last_seq = -1
        try:
            while True:
                with self._condition:
                    while self._frame_seq == last_seq:
                        if not self._condition.wait(timeout=0.2):
                            break
                    frame_bytes = self._latest_jpeg
                    last_seq = self._frame_seq

                if frame_bytes:
                    header = (
                        b'--frame\r\n'
                        b'Content-Type: image/jpeg\r\n'
                        + f'Content-Length: {len(frame_bytes)}\r\n\r\n'.encode('ascii')
                    )
                    yield header + frame_bytes + b'\r\n'
                else:
                    time.sleep(0.03)
        finally:
            with self._lock:
                self._active_clients = max(0, self._active_clients - 1)

    def get_single_jpeg(self) -> bytes:
        """Trả về 1 khung hình JPEG mới nhất cho trình duyệt di động (fallback khi MJPEG bị chặn)."""
        with self._condition:
            if self._latest_jpeg is not None:
                return self._latest_jpeg
        frame = self.vision.get_annotated_frame()
        if frame is None:
            return b''
        ret, buf = cv2.imencode('.jpg', frame, self.encode_params)
        if not ret:
            return b''
        jpeg_bytes = buf.tobytes()
        with self._condition:
            self._latest_jpeg = jpeg_bytes
        return jpeg_bytes

mjpeg_broadcaster = MjpegBroadcaster(ai_vision)
mjpeg_broadcaster.start()

# =============================================================================
# CÁC ROUTE TRANG GIAO DIỆN (VIEWS) & ĐĂNG NHẬP CHỦ TRỌ
# =============================================================================

@app.route('/login', methods=['GET', 'POST'])
def login():
    """Trang đăng nhập dành riêng cho Chủ trọ / Quản trị viên."""
    if session.get('is_admin'):
        return redirect(url_for('index'))
    error = None
    next_url = request.args.get('next', url_for('index'))
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session['is_admin'] = True
            print(f"[Auth] Chủ trọ ({username}) đăng nhập thành công!")
            return redirect(next_url)
        else:
            error = "Tên đăng nhập hoặc mật khẩu không chính xác!"
    return render_template('login.html', error=error, next=next_url)

@app.route('/logout')
def logout():
    """Đăng xuất tài khoản chủ trọ, quay về màn hình người thuê."""
    session.pop('is_admin', None)
    print("[Auth] Đã đăng xuất về chế độ người thuê.")
    return redirect(url_for('index'))

@app.route('/')
@admin_required
def index():
    """Trang chủ: Bảng điều khiển trung tâm (Yêu cầu đăng nhập Chủ trọ)."""
    logs = db.get_recent_access_logs(limit=25)
    analytics = db.get_analytics_summary()
    residents_count = analytics["total_residents"]
    rooms = db.get_rooms_matrix()
    return render_template('index.html', logs=logs, residents_count=residents_count, 
                           analytics=analytics, rooms=rooms, active_page='home')

@app.route('/kiosk')
def kiosk_page():
    """Màn hình Kiosk chuyên biệt toàn màn hình đặt tại cửa ra vào trọ dành riêng cho người thuê."""
    return render_template('kiosk.html')

@app.route('/residents')
@admin_required
def residents_page():
    """Trang quản lý danh sách cư dân các phòng trọ (Chỉ Chủ trọ)."""
    residents = db.get_all_residents()
    rooms = db.get_rooms_matrix()
    return render_template('residents.html', residents=residents, rooms=rooms, active_page='residents')

@app.route('/logs')
@admin_required
def logs_page():
    """Trang xem toàn bộ nhật ký lịch sử ra vào (Chỉ Chủ trọ)."""
    logs = db.get_recent_access_logs(limit=100)
    rooms = db.get_rooms_dropdown()
    return render_template('logs.html', logs=logs, rooms=rooms, active_page='logs')

@app.route('/video_feed')
def video_feed():
    """Luồng video trực tiếp từ camera (Single-Producer Multi-Consumer)."""
    resp = Response(
        mjpeg_broadcaster.generate(),
        mimetype='multipart/x-mixed-replace; boundary=frame'
    )
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    resp.headers['Pragma'] = 'no-cache'
    resp.headers['X-Accel-Buffering'] = 'no'
    return resp


@app.route('/api/video_frame.jpg')
def video_frame_jpeg():
    """Ảnh JPEG đơn cho điện thoại / trình duyệt không hỗ trợ MJPEG stream."""
    jpeg_bytes = mjpeg_broadcaster.get_single_jpeg()
    if not jpeg_bytes:
        return Response(status=204)
    resp = make_response(jpeg_bytes)
    resp.headers['Content-Type'] = 'image/jpeg'
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    resp.headers['Pragma'] = 'no-cache'
    return resp

@app.route('/proofs/<path:filename>')
@admin_required
def serve_proof(filename):
    """Phục vụ ảnh chụp bằng chứng cho frontend (Chỉ Chủ trọ mới có quyền xem)."""
    return send_from_directory(PROOF_DIR, filename)

# =============================================================================
# API ĐĂNG KÝ DANH TÍNH CƯ DÂN MỚI (FACE ID WEB ENROLLMENT - CHỈ CHỦ TRỌ)
# =============================================================================

@app.route('/api/start_enrollment', methods=['POST'])
@admin_required
def api_start_enrollment():
    """Kích hoạt phiên quét Face ID 5 hướng trực tiếp trên camera."""
    print("[Enroll] Nhận yêu cầu bắt đầu đăng ký Face ID từ Web...")

    def on_progress(data):
        socketio.emit("enrollment_progress", data)

    def on_complete(captured_embeddings, avatar_frame, duplicate_warning=""):
        token = uuid.uuid4().hex[:8]
        avatar_filename = f"avatar_{token}.jpg"
        avatar_path = os.path.join(PROOF_DIR, avatar_filename)
        avatar_url = f"/proofs/{avatar_filename}"

        if avatar_frame is not None:
            cv2.imwrite(avatar_path, avatar_frame)
        else:
            # Ảnh giả lập nếu không cắt được
            dummy = np.zeros((150, 150, 3), dtype=np.uint8)
            cv2.putText(dummy, "FACE ID", (25, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)
            cv2.imwrite(avatar_path, dummy)

        with enrollment_lock:
            pending_enrollments[token] = {
                "embeddings": captured_embeddings,
                "avatar_path": avatar_path,
                "avatar_url": avatar_url,
                "created_at": time.time()
            }

        next_finger_id = db.get_next_available_finger_id()

        # Bắn sự kiện hoàn thành quét mặt lên Web để hiện Popup điền thông tin cư dân
        socketio.emit("enrollment_face_done", {
            "token": token,
            "avatar_url": avatar_url,
            "suggested_finger_id": next_finger_id,
            "total_samples": len(captured_embeddings),
            "duplicate_warning": duplicate_warning
        })
        if duplicate_warning:
            print(f"[Enroll] Cảnh báo trùng: {duplicate_warning}")
        print(f"[Enroll] Quét mặt thành công ({len(captured_embeddings)} mẫu). Đang chờ người dùng điền form (Token: {token})")

    ai_vision.start_web_enrollment(on_progress=on_progress, on_complete=on_complete)
    socketio.emit("enrollment_started", {"message": "Bắt đầu quét khuôn mặt Face ID. Vui lòng nhìn vào camera..."})
    return jsonify({"status": "started", "message": "Face ID enrollment activated"}), 200

@app.route('/api/start_fingerprint_enroll', methods=['POST'])
@admin_required
def api_start_fingerprint_enroll():
    """Kích hoạt quá trình lấy mẫu vân tay trên cảm biến AS608 (hoặc mô phỏng trên Web nếu không có mạch)."""
    data = request.get_json(silent=True) or {}
    finger_id = int(data.get("id", 1))
    force_virtual = bool(data.get("virtual", False))

    if force_virtual:
        _run_virtual_fp_enroll(finger_id)
        return jsonify({"status": "started", "id": finger_id, "mode": "virtual"}), 200

    def trigger_esp32():
        ok, mode = send_esp32_command("enroll", params={"id": finger_id}, timeout=2.5)
        if not ok or mode == "virtual":
            print(f"[Fingerprint Enroll] Không thấy ESP32 thật -> Kích hoạt mô phỏng vân tay AS608 cho ID #{finger_id}")
            _run_virtual_fp_enroll(finger_id)

    threading.Thread(target=trigger_esp32, daemon=True).start()
    return jsonify({"status": "started", "id": finger_id}), 200


def _run_virtual_fp_enroll(finger_id: int):
    """Mô phỏng quy trình chạm tay 2 lần trên cảm biến AS608 khi chạy Web Cloud/Demo."""
    def worker():
        steps = [
            (1, 30, f"Mô phỏng chạm ngón tay lần 1 cho ID #{finger_id}...", 0.9),
            (2, 60, "Đã thu mẫu lần 1. Mô phỏng nhấc ngón tay...", 0.8),
            (3, 80, "Mô phỏng chạm lại lần 2 để đối chiếu...", 0.9),
            (4, 100, f"Đã lưu vân tay mô phỏng ID #{finger_id} thành công!", 0.0),
        ]
        for step_num, pct, msg, delay in steps:
            socketio.emit("fingerprint_enroll_step", {
                "id": finger_id,
                "step": step_num,
                "percent": pct,
                "message": msg,
                "virtual": True
            })
            if delay > 0:
                time.sleep(delay)

    threading.Thread(target=worker, daemon=True).start()

@app.route('/api/enroll_progress', methods=['POST'])
@device_or_admin_required
def api_enroll_progress():
    """ESP32 gọi API này để cập nhật tiến trình lấy mẫu vân tay thời gian thực lên Dashboard."""
    data = request.get_json(silent=True) or {}
    print(f"[Fingerprint Enroll Progress] ID: {data.get('id')}, Step: {data.get('step')} ({data.get('percent')}%) - {data.get('message')}")
    socketio.emit("fingerprint_enroll_step", data)
    return jsonify({"status": "ok"}), 200

@app.route('/api/cancel_enrollment', methods=['POST'])
@admin_required
def api_cancel_enrollment():
    """Hủy phiên đăng ký Face ID đang diễn ra."""
    ai_vision.cancel_web_enrollment()
    socketio.emit("enrollment_cancelled")
    return jsonify({"status": "cancelled"}), 200

@app.route('/api/complete_enrollment', methods=['POST'])
@admin_required
def api_complete_enrollment():
    """
    Sau khi quét mặt thành công, người dùng điền form và bấm Hoàn tất:
    Payload JSON: {token, name, birth_year, room_number, finger_id, phone, cccd}
    """
    data = request.get_json(silent=True) or {}
    token = data.get("token")
    name = data.get("name", "").strip()
    birth_year = data.get("birth_year", "").strip()
    room_number = data.get("room_number", "").strip()
    phone = data.get("phone", "").strip()
    finger_id_str = data.get("finger_id")

    if not name or not room_number:
        return jsonify({"status": "error", "message": "Vui lòng nhập đầy đủ Họ tên và Số phòng!"}), 400

    with enrollment_lock:
        if token not in pending_enrollments:
            return jsonify({"status": "error", "message": "Phiên đăng ký không hợp lệ hoặc đã hết hạn!"}), 400
        enroll_data = pending_enrollments.pop(token)

    try:
        finger_id = int(finger_id_str) if finger_id_str else db.get_next_available_finger_id()
    except ValueError:
        finger_id = db.get_next_available_finger_id()

    # 1. Kiểm tra dải giá trị cảm biến quang học AS608 (1 - 127) (Lỗi 6)
    if finger_id < 1 or finger_id > 127:
        return jsonify({"status": "error", "message": "ID vân tay phải nằm trong khoảng 1 đến 127!"}), 400

    # 2. Kiểm tra trùng finger_id trong hệ thống (Lỗi 6)
    user_id = str(finger_id)
    existing_resident = db.get_resident_by_finger_id(finger_id)
    if existing_resident:
        return jsonify({
            "status": "error",
            "message": f"Mã vân tay ID #{finger_id} đã được cấp cho cư dân '{existing_resident.get('name')}' ({existing_resident.get('room_number')})! Vui lòng chọn ID khác."
        }), 409

    # 3. Lưu thông tin cư dân vào SQLite trước
    avatar_path = enroll_data.get("avatar_path")
    cccd = data.get("cccd", "").strip()
    db.add_resident(
        user_id=user_id,
        name=name,
        birth_year=birth_year,
        room_number=room_number,
        finger_id=finger_id,
        phone=phone,
        avatar_path=avatar_path,
        cccd=cccd
    )

    # 4. Lưu vector đặc trưng vào Database Face ID
    embeddings = enroll_data["embeddings"]
    ai_vision.db.add_user(user_id=user_id, name=name, sample_embeddings=embeddings)

    # 5. Chuyển camera về chế độ nhận diện bình thường
    ai_vision.resume()
    socketio.emit("auth_step", {"step": "SCANNING_FACE"})

    print(f"[Enroll] Đăng ký thành công cư dân mới: {name} ({room_number}, Vân tay ID: {finger_id})")

    return jsonify({
        "status": "success",
        "message": f"Đăng ký thành công cư dân {name} ({room_number})!",
        "resident": {
            "name": name,
            "room_number": room_number,
            "finger_id": finger_id,
            "birth_year": birth_year
        }
    }), 200

# =============================================================================
# HELPER GHI NHẬN SỰ KIỆN VÀ PHÁT WEBSOCKET TẬP TRUNG
# =============================================================================

def record_event(name: str, room_number: str = "Chưa rõ", method: str = "Khuôn mặt + Vân tay",
                 image_path: str = None, image_url: str = None, log_time: str = None,
                 status: str = "SUCCESS", similarity_score: float = None,
                 auth_step: dict = None, resume_delay: float = None, user_id: str = None) -> int:
    """Ghi log vào SQLite, phát sự kiện real-time lên Socket.IO và tự động mở lại camera."""
    if not log_time:
        log_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    log_id = db.log_access(name=name, room_number=room_number, method=method,
                           image_path=image_path, log_time=log_time, status=status,
                           similarity_score=similarity_score, user_id=user_id)

    socketio.emit("new_access_log", {
        "id": log_id,
        "name": name,
        "room_number": room_number,
        "method": method,
        "time": log_time,
        "image_url": image_url,
        "status": status,
        "similarity_score": round(similarity_score * 100, 1) if similarity_score is not None else None
    })

    if auth_step:
        socketio.emit("auth_step", auth_step)

    if resume_delay is not None:
        def _resume():
            time.sleep(resume_delay)
            ai_vision.resume()
            socketio.emit("auth_step", {"step": "SCANNING_FACE"})
        threading.Thread(target=_resume, daemon=True).start()

    return log_id

# =============================================================================
# API XÁC THỰC RA VÀO (2FA FLOW)
# =============================================================================

@app.route('/api/attendance', methods=['POST'])
@device_or_admin_required
def api_attendance_verified():
    """BƯỚC 2: ESP32 gửi POST xác nhận vân tay ĐÃ KHỚP với khuôn mặt."""
    global pending_auth
    data = request.get_json(silent=True) or {}
    name = data.get("name")

    with pending_auth_lock:
        room_number = "Chưa rõ"
        image_path, image_url, sim_score, cur_uid = None, None, None, None
        log_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if pending_auth and pending_auth.get("name") == name:
            room_number = pending_auth.get("room_number", "Chưa rõ")
            image_path = pending_auth.get("image_path")
            image_url = pending_auth.get("image_url")
            log_time = pending_auth.get("time", log_time)
            sim_score = pending_auth.get("similarity_score")
            cur_uid = pending_auth.get("user_id")

        res = db.get_resident_by_user_id(cur_uid) if cur_uid else db.get_resident_by_name(name)
        if res:
            room_number = res.get("room_number", "Chưa rõ")
            cur_uid = str(res.get("user_id"))
            if res.get("is_active") == 0:
                pending_auth = None
                log_id = record_event(
                    name=name, room_number=room_number, method="Bị từ chối (Tạm khóa)",
                    status="FAILED", user_id=cur_uid,
                    auth_step={"step": "FAILED", "name": name, "message": f"Cư dân {name} đã bị tạm khóa quyền ra vào!"},
                    resume_delay=2.5
                )
                return jsonify({"status": "locked", "message": "Resident is locked", "id": log_id}), 403
        pending_auth = None

    auth_step_data = {
        "step": "SUCCESS", "name": name, "room_number": room_number,
        "message": f"Xác thực thành công! Cửa đang mở cho {name} ({room_number})"
    }
    if sim_score is not None:
        auth_step_data["similarity_score"] = round(sim_score * 100, 1)

    log_id = record_event(
        name=name, room_number=room_number, method="Khuôn mặt + Vân tay",
        image_path=image_path, image_url=image_url, log_time=log_time,
        status="SUCCESS", similarity_score=sim_score, user_id=cur_uid,
        auth_step=auth_step_data,
        resume_delay=3.5
    )
    print(f"[Bridge] Cư dân vào nhà: {name} - {room_number} (Log ID: {log_id})")
    return jsonify({"status": "success", "message": "Access logged", "id": log_id}), 200

@app.route('/api/verification_failed', methods=['POST'])
@device_or_admin_required
def api_verification_failed():
    """ESP32 báo vân tay quét KHÔNG KHỚP với khuôn mặt."""
    global pending_auth
    data = request.get_json(silent=True) or {}
    expected_name = data.get("expected_name", "Không xác định")

    with pending_auth_lock:
        room_number = "Chưa rõ"
        image_path, image_url = None, None
        if pending_auth:
            room_number = pending_auth.get("room_number", "Chưa rõ")
            image_path = pending_auth.get("image_path")
            image_url = pending_auth.get("image_url")
        pending_auth = None

    log_id = record_event(
        name=expected_name, room_number=room_number, method="Sai vân tay",
        image_path=image_path, image_url=image_url, status="FAILED",
        auth_step={
            "step": "FAILED", "name": expected_name,
            "message": f"Vân tay quét không khớp với khuôn mặt ({expected_name})! Cửa không mở."
        },
        resume_delay=2.5
    )
    print(f"[Bridge] Cảnh báo: Sai vân tay đối chiếu cho {expected_name}!")
    return jsonify({"status": "failed_recorded", "id": log_id}), 200

@app.route('/api/verification_timeout', methods=['POST'])
@device_or_admin_required
def api_verification_timeout():
    """ESP32 báo hết thời gian chờ quét vân tay."""
    global pending_auth
    with pending_auth_lock:
        expected_name = pending_auth.get("name", "Quá giờ") if pending_auth else "Quá giờ"
        room_number = pending_auth.get("room_number", "Chưa rõ") if pending_auth else "Chưa rõ"
        image_path = pending_auth.get("image_path") if pending_auth else None
        image_url = pending_auth.get("image_url") if pending_auth else None
        pending_auth = None

    log_id = record_event(
        name=expected_name, room_number=room_number, method="Quá giờ quét",
        image_path=image_path, image_url=image_url, status="TIMEOUT",
        auth_step={
            "step": "TIMEOUT",
            "message": "Hết thời gian chờ quét vân tay. Vui lòng quét lại khuôn mặt."
        }
    )
    ai_vision.resume()
    socketio.emit("auth_step", {"step": "SCANNING_FACE"})
    return jsonify({"status": "timeout_reset", "id": log_id}), 200

@app.route('/api/cancel', methods=['POST'])
def api_cancel_verification():
    """Người dùng bấm nút Hủy trên giao diện web hoặc Kiosk."""
    global pending_auth
    with pending_auth_lock:
        pending_auth = None

    send_esp32_command("cancel_fingerprint", timeout=1.5)

    ai_vision.resume()
    socketio.emit("auth_step", {"step": "SCANNING_FACE"})
    return jsonify({"status": "cancelled"}), 200


@app.route('/api/virtual_fingerprint', methods=['POST'])
def api_virtual_fingerprint():
    """Xác thực vân tay mô phỏng trực tiếp trên Web Kiosk khi chạy Cloud/Demo không có ESP32."""
    global pending_auth
    data = request.get_json(silent=True) or {}
    action = data.get("action", "match")

    with pending_auth_lock:
        if not pending_auth:
            return jsonify({"status": "error", "message": "Không có phiên chờ vân tay nào đang hoạt động!"}), 400
        auth_info = dict(pending_auth)
        pending_auth = None

    name = auth_info.get("name", "Cư dân")
    room_number = auth_info.get("room_number", "Chưa rõ")
    image_path = auth_info.get("image_path")
    image_url = auth_info.get("image_url")
    log_time = auth_info.get("time")
    sim_score = auth_info.get("similarity_score")
    cur_uid = auth_info.get("user_id")

    if action == "mismatch":
        log_id = record_event(
            name=name, room_number=room_number, method="Sai vân tay (Mô phỏng Web)",
            image_path=image_path, image_url=image_url, status="FAILED", user_id=cur_uid,
            auth_step={
                "step": "FAILED", "name": name,
                "message": f"Vân tay mô phỏng không khớp với khuôn mặt ({name})! Cửa giữ khóa."
            },
            resume_delay=2.5
        )
        return jsonify({"status": "failed_recorded", "id": log_id}), 200

    auth_step_data = {
        "step": "SUCCESS", "name": name, "room_number": room_number,
        "image_url": image_url,
        "message": f"Xác thực thành công (Mô phỏng Web)! Cửa mở cho {name} ({room_number})"
    }
    if sim_score is not None:
        auth_step_data["similarity_score"] = round(sim_score * 100, 1)

    log_id = record_event(
        name=name, room_number=room_number, method="Khuôn mặt + Vân tay (Web Demo)",
        image_path=image_path, image_url=image_url, log_time=log_time,
        status="SUCCESS", similarity_score=sim_score, user_id=cur_uid,
        auth_step=auth_step_data,
        resume_delay=3.5
    )
    return jsonify({"status": "success", "message": "Virtual fingerprint verified", "id": log_id}), 200

# =============================================================================
# API ĐIỀU KHIỂN IOT & PHẢN ỨNG KHẨN CẤP (CHỦ TRỌ)
# =============================================================================

@app.route('/api/remote_unlock', methods=['POST'])
@admin_required
def api_remote_unlock():
    """Chủ trọ mở cửa từ xa qua Web."""
    name = "Chủ trọ (Từ xa)"
    esp_ok, hw_mode = send_esp32_command("unlock", params={"name": "Admin"}, timeout=2.5)
    esp_connected = esp_ok and hw_mode in ("lan_esp32", "cloud_esp32")

    log_id = record_event(
        name=name, room_number="Bảng điều khiển",
        method="Mở từ xa (Web)" if esp_connected else "Mở từ xa (Mô phỏng Web)",
        status="REMOTE_UNLOCK",
        auth_step={
            "step": "SUCCESS", "name": name, "room_number": "Bảng điều khiển",
            "message": "Cửa đã được mở từ xa bởi Chủ trọ!"
        }
    )
    return jsonify({
        "status": "success",
        "message": "Đã gửi lệnh mở cửa từ xa!" if esp_connected else "Đã mở cửa ở chế độ Mô phỏng Web (Chưa nối ESP32).",
        "esp32_connected": esp_connected,
        "hw_mode": hw_mode
    }), 200

@app.route('/api/system_health')
@admin_required
def api_system_health():
    """Kiểm tra tình trạng phần cứng ESP32, Camera và thống kê hệ thống."""
    esp_online = False
    ping_ms = 0
    rssi = 0
    hw_mode = "virtual"

    if is_esp32_cloud_polling_active():
        esp_online = True
        hw_mode = "cloud_esp32"
        rssi = esp32_last_poll_info.get("rssi", -60)
    elif ESP32_MODE != "virtual" and ESP32_IP and ESP32_IP.lower() not in ("none", "disabled", "virtual"):
        start_t = time.time()
        try:
            r = requests.get(f"http://{ESP32_IP}/ping", timeout=1.2)
            if r.status_code == 200:
                esp_online = True
                hw_mode = "lan_esp32"
                ping_ms = round((time.time() - start_t) * 1000, 1)
                data = r.json()
                rssi = data.get("rssi", -60)
        except Exception:
            esp_online = False

    analytics = db.get_analytics_summary()
    return jsonify({
        "esp32": {
            "online": esp_online,
            "mode": hw_mode,
            "ip": esp32_last_poll_info.get("ip") if hw_mode == "cloud_esp32" else ESP32_IP,
            "ping_ms": ping_ms,
            "rssi": rssi
        },
        "camera": {
            "online": ai_vision.local_camera_available or ai_vision.is_using_browser_cam(),
            "local_available": ai_vision.local_camera_available,
            "browser_cam": ai_vision.is_using_browser_cam(),
            "fps": round(ai_vision.fps, 1),
            "source": "browser_webcam" if ai_vision.is_using_browser_cam() else str(ai_vision.camera_src)
        },
        "analytics": analytics
    }), 200


@app.route('/api/esp32/poll', methods=['GET'])
@device_or_admin_required
def api_esp32_poll():
    """ESP32 ngoài Internet chủ động gọi endpoint này để nhận lệnh từ Cloud Server (không cần mở port)."""
    esp32_last_poll_info["last_seen"] = time.time()
    if request.args.get("rssi"):
        try:
            esp32_last_poll_info["rssi"] = int(request.args.get("rssi"))
        except ValueError:
            pass
    esp32_last_poll_info["ip"] = request.args.get("ip") or request.remote_addr or ""

    commands = []
    with esp32_queue_lock:
        while esp32_command_queue:
            commands.append(esp32_command_queue.popleft())
    return jsonify({"status": "ok", "commands": commands}), 200

@app.route('/api/ping', methods=['GET'])
def api_ping():
    """Heartbeat nhẹ kiểm tra máy chủ cho ESP32 và Frontend."""
    return jsonify({"status": "ok", "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}), 200

@app.route('/api/offline_sync', methods=['POST'])
@device_or_admin_required
def api_offline_sync():
    """ESP32 đồng bộ các lượt mở cửa ngoại tuyến sau khi mạng Wi-Fi phục hồi (ykien1)."""
    data = request.get_json(silent=True) or {}
    finger_id = data.get("finger_id")
    if not finger_id:
        return jsonify({"status": "error", "message": "Thiếu finger_id"}), 400

    resident = db.get_resident_by_finger_id(int(finger_id))
    name = resident.get("name") if resident else f"Cư dân ID #{finger_id}"
    room = resident.get("room_number") if resident else "Chưa rõ"

    log_id = record_event(
        name=name, room_number=room, method="Vân tay ngoại tuyến (Fail-Safe)",
        status="SUCCESS"
    )
    print(f"[Offline Sync ykien1] Đã ghi nhận lượt mở cửa ngoại tuyến: {name} (ID #{finger_id}, Log #{log_id})")
    return jsonify({"status": "success", "message": f"Đã đồng bộ lượt ra vào cho {name}", "log_id": log_id}), 200

@app.route('/api/camera/source', methods=['GET', 'POST'])
@admin_required
def api_camera_source():
    """
    Xem và thay đổi nguồn camera động giữa Webcam và RTSP ngoài cổng / điện thoại (ykien2).
    """
    if request.method == 'GET':
        return jsonify({
            "camera_src": str(ai_vision.camera_src),
            "is_rtsp": ai_vision.is_network_cam
        }), 200

    data = request.get_json(silent=True) or {}
    new_src = str(data.get("camera_src", "")).strip()

    if not new_src or new_src == "0":
        new_src = 0
    elif new_src.isdigit():
        new_src = int(new_src)

    ai_vision.switch_camera_source(new_src)
    return jsonify({
        "status": "success",
        "message": f"Đã chuyển đổi nguồn camera sang: {new_src}",
        "camera_src": str(new_src)
    }), 200

# Quản lý phiên Kiosk cửa
kiosk_sessions = set()
kiosk_lock = threading.Lock()

@app.route('/api/camera/mode', methods=['GET', 'POST'])
def api_camera_mode():
    """
    Xem hoặc chuyển đổi chế độ nhận diện camera:
    - CCTV_ONLY: Chỉ giám sát (Chủ trọ ngồi quản trị, xem video, KHÔNG kích hoạt mở cửa)
    - GATE_SCAN: Quét mở cửa 2FA (Khách thuê quét mặt + vân tay)
    """
    if request.method == 'GET':
        return jsonify({
            "door_trigger_enabled": ai_vision.enable_door_trigger,
            "mode": "GATE_SCAN" if ai_vision.enable_door_trigger else "CCTV_ONLY",
            "camera_src": str(ai_vision.camera_src)
        }), 200

    # POST yêu cầu đăng nhập tài khoản Chủ trọ (Lỗi 10)
    if not session.get('is_admin'):
        return jsonify({"status": "error", "message": "Yêu cầu đăng nhập tài khoản chủ trọ!"}), 401

    data = request.get_json(silent=True) or {}
    enabled = data.get("enabled")
    if enabled is None:
        enabled = not ai_vision.enable_door_trigger
    else:
        enabled = bool(enabled)

    ai_vision.set_door_trigger_enabled(enabled)
    mode_str = "Quét Mở Cửa 2FA (Khách)" if enabled else "Chỉ Giám Sát CCTV (Chủ trọ)"

    socketio.emit("camera_mode_changed", {
        "door_trigger_enabled": enabled,
        "mode": "GATE_SCAN" if enabled else "CCTV_ONLY",
        "message": f"Chế độ camera: {mode_str}"
    })
    return jsonify({
        "status": "success",
        "door_trigger_enabled": enabled,
        "mode": "GATE_SCAN" if enabled else "CCTV_ONLY",
        "message": f"Đã chuyển sang: {mode_str}"
    }), 200

@socketio.on('kiosk_online')
def handle_kiosk_online():
    """Khi có màn hình Kiosk cửa kết nối -> Tự động bật chế độ quét mở cửa 2FA cho khách."""
    with kiosk_lock:
        kiosk_sessions.add(request.sid)
        ai_vision.set_door_trigger_enabled(True)
    print(f"[Kiosk] Màn hình Kiosk cửa đã mở ({len(kiosk_sessions)} phiên). TỰ ĐỘNG BẬT chế độ Quét Mở Cửa 2FA!")
    socketio.emit("camera_mode_changed", {
        "door_trigger_enabled": True,
        "mode": "GATE_SCAN",
        "message": "Kiosk cửa hoạt động: Đã bật quét mở cửa"
    })

@socketio.on('disconnect')
def handle_socket_disconnect():
    """Khi Kiosk ngắt kết nối -> Nếu không còn kiosk nào thì tự động đưa về chế độ Giám Sát CCTV (Chủ trọ)."""
    with kiosk_lock:
        if request.sid in kiosk_sessions:
            kiosk_sessions.remove(request.sid)
            if len(kiosk_sessions) == 0 and not ai_vision.is_network_cam:
                ai_vision.set_door_trigger_enabled(False)
                print("[Kiosk] Kiosk cửa đã đóng. Tự động chuyển về chế độ Giám Sát CCTV (Chủ trọ).")
                socketio.emit("camera_mode_changed", {
                    "door_trigger_enabled": False,
                    "mode": "CCTV_ONLY",
                    "message": "Chỉ Giám Sát CCTV (Chủ trọ)"
                })

@socketio.on('browser_camera_state')
def handle_browser_camera_state(data):
    """Bật/tắt chế độ nhận video từ Webcam trình duyệt người dùng."""
    enabled = bool((data or {}).get('enabled', True))
    ai_vision.set_browser_camera_mode(enabled)


@socketio.on('browser_frame')
def handle_browser_frame(data):
    """Nhận khung hình JPEG base64 từ Webcam trình duyệt để chạy Face ID trên Cloud."""
    img_data = (data or {}).get('image')
    if not img_data or not isinstance(img_data, str):
        return
    try:
        if ',' in img_data:
            img_data = img_data.split(',', 1)[1]
        raw_bytes = base64.b64decode(img_data)
        np_arr = np.frombuffer(raw_bytes, dtype=np.uint8)
        frame = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
        if frame is not None:
            ai_vision.push_external_frame(frame)
    except Exception:
        pass


@app.route('/api/browser_frame', methods=['POST'])
def api_browser_frame():
    """Nhận khung hình từ Webcam điện thoại/trình duyệt qua HTTP POST (ổn định hơn WebSocket qua mạng 4G/Cloud)."""
    raw_bytes = None
    if request.content_type and 'image/jpeg' in request.content_type:
        raw_bytes = request.get_data()
    else:
        data = request.get_json(silent=True) or {}
        img_data = data.get('image')
        if img_data and isinstance(img_data, str):
            if ',' in img_data:
                img_data = img_data.split(',', 1)[1]
            try:
                raw_bytes = base64.b64decode(img_data)
            except Exception:
                raw_bytes = None

    if raw_bytes:
        try:
            np_arr = np.frombuffer(raw_bytes, dtype=np.uint8)
            frame = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
            if frame is not None:
                ai_vision.push_external_frame(frame)
        except Exception:
            pass

    return jsonify({"status": "ok", "overlay": ai_vision.get_overlay_state()}), 200


@app.route('/api/camera/status')
def api_camera_status():
    """Trả về trạng thái camera cục bộ và webcam trình duyệt (dùng cho Kiosk & Dashboard)."""
    return jsonify({
        "local_camera_available": ai_vision.local_camera_available,
        "browser_cam_active": ai_vision.is_using_browser_cam(),
        "is_rtsp": ai_vision.is_network_cam,
        "esp32_mode": ESP32_MODE
    }), 200


@app.route('/api/send_lcd_message', methods=['POST'])
@admin_required
def api_send_lcd_message():
    """Gửi thông báo tùy chỉnh từ Chủ trọ ra màn hình LCD 1602 ở cửa."""
    data = request.get_json(silent=True) or {}
    l1 = data.get("line1", "")[:16]
    l2 = data.get("line2", "")[:16]
    ok, hw_mode = send_esp32_command("display_message", params={"l1": l1, "l2": l2}, timeout=2.0)
    if ok and hw_mode != "virtual":
        return jsonify({"status": "success", "message": "Đã gửi thông báo ra màn hình LCD"}), 200
    if hw_mode == "virtual":
        return jsonify({"status": "success", "message": f"Đã cập nhật LCD (Chế độ mô phỏng Web): {l1} / {l2}"}), 200
    return jsonify({"status": "error", "message": "Không thể kết nối tới ESP32"}), 500

# =============================================================================
# API QUẢN LÝ CƯ DÂN & XÓA (CHỈ CHỦ TRỌ)
# =============================================================================

@app.route('/api/residents/update', methods=['POST'])
@admin_required
def api_update_resident():
    """Chỉnh sửa hồ sơ cư dân (đổi phòng, số điện thoại, CCCD)."""
    data = request.get_json(silent=True) or {}
    user_id = str(data.get("user_id", "")).strip()
    name = data.get("name", "").strip()
    room_number = data.get("room_number", "").strip()
    birth_year = data.get("birth_year", "").strip()
    phone = data.get("phone", "").strip()
    cccd = data.get("cccd", "").strip()

    if not user_id or not name or not room_number:
        return jsonify({"status": "error", "message": "Vui lòng nhập đầy đủ thông tin bắt buộc!"}), 400

    ok = db.update_resident(user_id=user_id, name=name, birth_year=birth_year, 
                            room_number=room_number, phone=phone, cccd=cccd)
    if ok:
        ai_vision.db.update_user_name(user_id, name)
        return jsonify({"status": "success", "message": f"Đã cập nhật thông tin cư dân {name}"}), 200
    return jsonify({"status": "error", "message": "Không tìm thấy cư dân để cập nhật"}), 404

@app.route('/api/residents/toggle_lock', methods=['POST'])
@admin_required
def api_toggle_lock():
    """Khóa hoặc mở khóa tạm thời quyền ra vào của cư dân."""
    data = request.get_json(silent=True) or {}
    user_id = str(data.get("user_id", "")).strip()
    if not user_id:
        return jsonify({"status": "error", "message": "Thiếu user_id"}), 400

    db.toggle_resident_lock(user_id)
    res = db.get_resident_by_user_id(user_id)
    status_str = "Đang hoạt động" if res.get("is_active") == 1 else "Đã tạm khóa"
    return jsonify({"status": "success", "is_active": res.get("is_active"), "message": f"Đã đổi trạng thái sang: {status_str}"}), 200

@app.route('/api/residents/delete', methods=['POST'])
@admin_required
def api_delete_resident():
    """Xóa cư dân khỏi hệ thống, Vector DB và đồng bộ xóa vân tay trên ESP32 (Lỗi 7)."""
    data = request.get_json(silent=True) or {}
    user_id = str(data.get("user_id", "")).strip()

    if not user_id:
        return jsonify({"status": "error", "message": "Thiếu user_id"}), 400

    res = db.get_resident_by_user_id(user_id)
    esp32_deleted = False
    if res and res.get("finger_id"):
        finger_id = res['finger_id']
        ok, hw_mode = send_esp32_command("delete_fingerprint", params={"id": finger_id}, timeout=1.5)
        if ok and hw_mode != "virtual":
            esp32_deleted = True
            print(f"[Hardware Sync] Đã xóa thành công mẫu vân tay ID #{finger_id} trên cảm biến AS608")

    # 1. Xóa trong SQLite
    db.delete_resident(user_id)
    # 2. Xóa trong Vector DB
    ai_vision.db.delete_user(user_id)

    msg = f"Đã xóa cư dân #{user_id} khỏi hệ thống."
    if res and res.get("finger_id") and not esp32_deleted:
        msg += f" (Cảnh báo: ESP32 offline, chưa xóa được mẫu vân tay #{res.get('finger_id')} trên cảm biến AS608)."

    return jsonify({"status": "success", "message": msg, "esp32_deleted": esp32_deleted}), 200

# =============================================================================
# XUẤT BẢNG BIỂU & ĐỒNG BỘ GOOGLE SHEETS (CHỈ CHỦ TRỌ)
# =============================================================================

@app.route('/api/logs/filter')
@admin_required
def api_filter_logs():
    """Bộ lọc nhật ký nhiều tiêu chí."""
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    room = request.args.get('room')
    status = request.args.get('status')
    search = request.args.get('search')
    filtered = db.filter_access_logs(start_date, end_date, room, status, search)
    return jsonify(filtered), 200

@app.route('/api/export_csv')
@admin_required
def api_export_csv():
    """
    Xuất toàn bộ nhật ký ra vào thành file CSV UTF-8 có BOM.
    Mở trực tiếp bằng Google Sheets hoặc Excel hiển thị tiếng Việt chuẩn 100%.
    """
    csv_data = db.export_logs_to_csv_string()
    filename = f"nhat_ky_ra_vao_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"

    response = make_response(csv_data)
    response.headers["Content-Disposition"] = f"attachment; filename={filename}"
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    return response

@app.route('/api/sync_google_sheets', methods=['POST'])
@admin_required
def api_sync_google_sheets():
    """
    Đồng bộ dữ liệu ra vào lên Google Sheets qua Webhook URL (Google Apps Script).
    """
    data = request.get_json(silent=True) or {}
    webhook_url = data.get("webhook_url", "").strip()

    if not webhook_url:
        return jsonify({"status": "error", "message": "Vui lòng nhập Webhook URL của Google Sheets!"}), 400

    logs = db.get_all_access_logs()

    # Chuẩn bị dữ liệu dạng bảng biểu
    sheets_payload = {
        "sync_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_rows": len(logs),
        "data": [
            {
                "id": log["id"],
                "time": log["time"],
                "name": log["name"],
                "room_number": log.get("room_number") or "Chưa rõ",
                "method": log["method"],
                "status": log.get("status") or "SUCCESS",
                "image": os.path.basename(log.get("image_path") or "")
            }
            for log in logs
        ]
    }

    try:
        res = requests.post(webhook_url, json=sheets_payload, timeout=10)
        return jsonify({
            "status": "success",
            "message": f"Đã đồng bộ thành công {len(logs)} bản ghi lên Google Sheets!",
            "response": res.text[:200]
        }), 200
    except Exception as e:
        return jsonify({"status": "error", "message": f"Không thể gửi dữ liệu tới Google Sheets: {str(e)}"}), 500

# =============================================================================
# CỔNG TẢI VỀ HỆ THỐNG & HƯỚNG DẪN TRIỂN KHAI (/download - CÔNG KHAI)
# =============================================================================

def _find_prebuilt_dist_file(extensions):
    """Tìm file đóng gói sẵn (.exe hoặc bản Portable .zip) trong thư mục dist/, bỏ qua file firmware."""
    if not os.path.isdir(DIST_DIR):
        return None
    candidates = [
        fname for fname in sorted(os.listdir(DIST_DIR))
        if any(fname.lower().endswith(ext) for ext in extensions)
        and "firmware" not in fname.lower()
    ]
    if not candidates:
        return None
    # Ưu tiên .exe hoặc file chứa 'portable' trước
    candidates.sort(key=lambda n: (0 if n.lower().endswith(".exe") else 1, 0 if "portable" in n.lower() else 1, n))
    return os.path.join(DIST_DIR, candidates[0])


def _build_clean_zip_stream(include_roots=None, exclude_dirs=None, exclude_exts=None):
    """Tạo file ZIP sạch trong RAM để người dùng tải trực tiếp từ Web."""
    exclude_dirs = exclude_dirs or {
        '.git', '.venv', '.pio', '__pycache__', '.vscode', 'dist', 'build', 'captured_proofs'
    }
    exclude_exts = exclude_exts or {'.pyc', '.pyo', '.db', '.log', '.pptx'}
    buf = io.BytesIO()

    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        if include_roots:
            for rel_root in include_roots:
                abs_root = os.path.join(RESOURCE_DIR, rel_root)
                if os.path.isfile(abs_root):
                    zf.write(abs_root, rel_root)
                elif os.path.isdir(abs_root):
                    for cur_root, dirs, files in os.walk(abs_root):
                        dirs[:] = [d for d in dirs if d not in exclude_dirs]
                        for fn in files:
                            if any(fn.lower().endswith(ext) for ext in exclude_exts):
                                continue
                            full_p = os.path.join(cur_root, fn)
                            arc_p = os.path.relpath(full_p, RESOURCE_DIR)
                            zf.write(full_p, arc_p)
        else:
            for cur_root, dirs, files in os.walk(RESOURCE_DIR):
                dirs[:] = [d for d in dirs if d not in exclude_dirs]
                for fn in files:
                    if any(fn.lower().endswith(ext) for ext in exclude_exts):
                        continue
                    full_p = os.path.join(cur_root, fn)
                    arc_p = os.path.relpath(full_p, RESOURCE_DIR)
                    zf.write(full_p, arc_p)

    buf.seek(0)
    return buf


@app.route('/download')
def download_portal():
    """Trang công khai giúp bất kỳ ai mở link Web đều có thể dùng trực tiếp hoặc tải hệ thống về máy."""
    exe_file = _find_prebuilt_dist_file(('.exe',))
    zip_file = _find_prebuilt_dist_file(('.zip',))
    return render_template(
        'download.html',
        has_exe=bool(exe_file),
        exe_name=os.path.basename(exe_file) if exe_file else None,
        exe_size_mb=round(os.path.getsize(exe_file) / (1024 * 1024), 1) if exe_file else None,
        has_portable_zip=bool(zip_file),
        portable_zip_name=os.path.basename(zip_file) if zip_file else None,
        portable_zip_size_mb=round(os.path.getsize(zip_file) / (1024 * 1024), 1) if zip_file else None,
        active_page='download'
    )


@app.route('/download/package/windows')
def download_windows_package():
    """Tải bản đóng gói Windows (.exe hoặc Portable .zip) nếu có sẵn trong dist/, ngược lại tải source bundle."""
    prebuilt = _find_prebuilt_dist_file(('.exe', '.zip'))
    if prebuilt:
        return send_file(prebuilt, as_attachment=True, download_name=os.path.basename(prebuilt))
    return redirect(url_for('download_source_package'))


@app.route('/download/package/source.zip')
def download_source_package():
    """Đóng gói sạch toàn bộ mã nguồn + giao diện + script chạy 1-click thành file ZIP tải về."""
    buf = _build_clean_zip_stream()
    return send_file(
        buf,
        mimetype='application/zip',
        as_attachment=True,
        download_name='AIoT_Guard_System_Package.zip'
    )


@app.route('/download/package/firmware.zip')
def download_firmware_package():
    """Đóng gói riêng mã nguồn firmware ESP32 (PlatformIO) để tải về nạp cho mạch."""
    buf = _build_clean_zip_stream(include_roots=['src', 'include', 'platformio.ini'])
    return send_file(
        buf,
        mimetype='application/zip',
        as_attachment=True,
        download_name='AIoT_Guard_ESP32_Firmware.zip'
    )


if __name__ == '__main__':
    port = int(os.getenv("PORT", 5000))
    print(f"[Server] Khởi động Server Quản lý Nhà Trọ Thông Minh tại cổng {port} (ESP32_MODE={ESP32_MODE})...")
    socketio.run(app, host='0.0.0.0', port=port, debug=False, allow_unsafe_werkzeug=True)
