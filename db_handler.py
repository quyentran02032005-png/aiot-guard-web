import sqlite3
import os
import io
import csv
from datetime import datetime

class DatabaseHandler:
    def __init__(self, db_path="attendance.db"):
        """
        Khởi tạo DatabaseHandler quản lý cơ sở dữ liệu SQLite cho khu nhà trọ thông minh.
        """
        self.db_path = db_path
        self.init_db()

    def _get_connection(self):
        """Tạo kết nối mới đến SQLite hỗ trợ đa luồng."""
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def init_db(self):
        """
        Khởi tạo và tự động di chuyển cấu trúc bảng (Schema Migration):
        1. residents: Danh sách cư dân (bổ sung avatar_path, cccd, is_active).
        2. access_logs: Nhật ký ra vào (bổ sung status, similarity_score).
        3. rooms: Bảng quản lý sơ đồ phòng trọ (Room Matrix).
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # 1. Bảng quản lý cư dân phòng trọ
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS residents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    birth_year TEXT,
                    room_number TEXT NOT NULL,
                    finger_id INTEGER,
                    phone TEXT,
                    avatar_path TEXT,
                    cccd TEXT,
                    is_active INTEGER DEFAULT 1,
                    created_at TEXT NOT NULL
                )
            """)

            # Tự động nâng cấp cột nếu cơ sở dữ liệu cũ chưa có
            for col_sql in [
                "ALTER TABLE residents ADD COLUMN avatar_path TEXT",
                "ALTER TABLE residents ADD COLUMN cccd TEXT",
                "ALTER TABLE residents ADD COLUMN is_active INTEGER DEFAULT 1"
            ]:
                try:
                    cursor.execute(col_sql)
                except sqlite3.OperationalError:
                    pass

            # 2. Bảng nhật ký ra vào
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS access_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    room_number TEXT,
                    method TEXT NOT NULL,
                    time TEXT NOT NULL,
                    image_path TEXT,
                    status TEXT DEFAULT 'SUCCESS',
                    similarity_score REAL DEFAULT 1.0
                )
            """)

            for col_sql in [
                "ALTER TABLE access_logs ADD COLUMN status TEXT DEFAULT 'SUCCESS'",
                "ALTER TABLE access_logs ADD COLUMN similarity_score REAL",
                "ALTER TABLE access_logs ADD COLUMN user_id TEXT"
            ]:
                try:
                    cursor.execute(col_sql)
                except sqlite3.OperationalError:
                    pass

            # Chỉ mục tối ưu tốc độ truy vấn theo thời gian & user_id
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_access_logs_time ON access_logs(time)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_access_logs_user_id ON access_logs(user_id)")

            # 3. Bảng phòng trọ (Room Matrix)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS rooms (
                    room_number TEXT PRIMARY KEY,
                    floor INTEGER DEFAULT 1,
                    max_capacity INTEGER DEFAULT 2,
                    price REAL DEFAULT 0,
                    notes TEXT
                )
            """)

            # Khởi tạo sẵn một số phòng mẫu nếu bảng phòng trống
            cursor.execute("SELECT COUNT(*) as count FROM rooms")
            if cursor.fetchone()['count'] == 0:
                default_rooms = [
                    ("Phòng 101", 1, 2, 2500000, "Tầng 1 - Cửa sổ thoáng"),
                    ("Phòng 102", 1, 2, 2500000, "Tầng 1 - Gần lối đi"),
                    ("Phòng 103", 1, 3, 3200000, "Tầng 1 - Phòng lớn có gác"),
                    ("Phòng 201", 2, 2, 2700000, "Tầng 2 - Ban công riêng"),
                    ("Phòng 202", 2, 2, 2600000, "Tầng 2 - Phòng tiêu chuẩn"),
                    ("Phòng 203", 2, 3, 3300000, "Tầng 2 - Phòng gia đình"),
                    ("Phòng 301", 3, 2, 2800000, "Tầng 3 - Sân thượng"),
                    ("Phòng 302", 3, 2, 2700000, "Tầng 3 - View đẹp")
                ]
                cursor.executemany("INSERT INTO rooms (room_number, floor, max_capacity, price, notes) VALUES (?, ?, ?, ?, ?)", default_rooms)

            conn.commit()

    # =========================================================================
    # QUẢN LÝ CƯ DÂN (RESIDENTS MANAGEMENT)
    # =========================================================================

    def add_resident(self, user_id: str, name: str, birth_year: str, room_number: str, finger_id: int = None, phone: str = None, avatar_path: str = None, cccd: str = None) -> int:
        """Thêm hoặc cập nhật thông tin cư dân nhà trọ."""
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO residents (user_id, name, birth_year, room_number, finger_id, phone, avatar_path, cccd, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    name=excluded.name,
                    birth_year=excluded.birth_year,
                    room_number=excluded.room_number,
                    finger_id=excluded.finger_id,
                    phone=excluded.phone,
                    avatar_path=COALESCE(excluded.avatar_path, residents.avatar_path),
                    cccd=excluded.cccd
            """, (user_id, name, birth_year, room_number, finger_id, phone, avatar_path, cccd, created_at))
            conn.commit()
            return cursor.lastrowid

    def update_resident(self, user_id: str, name: str, birth_year: str, room_number: str, phone: str, cccd: str = None) -> bool:
        """Cập nhật hồ sơ cư dân mà không làm mất mẫu vân tay và khuôn mặt đã lưu."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE residents
                SET name = ?, birth_year = ?, room_number = ?, phone = ?, cccd = ?
                WHERE user_id = ?
            """, (name, birth_year, room_number, phone, cccd, user_id))
            conn.commit()
            return cursor.rowcount > 0

    def toggle_resident_lock(self, user_id: str) -> bool:
        """Khóa hoặc Mở khóa quyền ra vào của cư dân (ví dụ: khi nợ tiền phòng)."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE residents
                SET is_active = CASE WHEN is_active = 1 THEN 0 ELSE 1 END
                WHERE user_id = ?
            """, (user_id,))
            conn.commit()
            return cursor.rowcount > 0

    def get_all_residents(self) -> list:
        """Lấy danh sách toàn bộ cư dân trong khu nhà trọ."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, user_id, name, birth_year, room_number, finger_id, phone, avatar_path, cccd, is_active, created_at
                FROM residents
                ORDER BY room_number ASC, name ASC
            """)
            return [dict(row) for row in cursor.fetchall()]

    def get_resident_by_name(self, name: str) -> dict:
        """Tìm cư dân theo tên."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM residents WHERE name = ? LIMIT 1", (name,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_resident_by_user_id(self, user_id: str) -> dict:
        """Tìm cư dân theo user_id."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM residents WHERE user_id = ? LIMIT 1", (user_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_resident_by_finger_id(self, finger_id: int) -> dict:
        """Tìm cư dân theo ID vân tay trên chip AS608."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM residents WHERE finger_id = ? LIMIT 1", (finger_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def delete_resident(self, user_id: str) -> bool:
        """Xóa cư dân theo user_id."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM residents WHERE user_id = ?", (user_id,))
            conn.commit()
            return cursor.rowcount > 0

    def get_next_available_finger_id(self) -> int:
        """Tìm ID vân tay tiếp theo chưa được sử dụng."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT finger_id FROM residents WHERE finger_id IS NOT NULL ORDER BY finger_id ASC")
            used_ids = set(row['finger_id'] for row in cursor.fetchall())
            for i in range(1, 128):
                if i not in used_ids:
                    return i
            return 1

    # =========================================================================
    # SƠ ĐỒ PHÒNG TRỌ (ROOM MATRIX)
    # =========================================================================

    def get_rooms_matrix(self) -> list:
        """Lấy danh sách phòng kèm danh sách cư dân đang ở trong từng phòng."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM rooms ORDER BY floor ASC, room_number ASC")
            rooms = [dict(r) for r in cursor.fetchall()]

            cursor.execute("SELECT * FROM residents")
            residents = [dict(r) for r in cursor.fetchall()]

            # Chuẩn hóa gom nhóm cư dân vào từng phòng theo số phòng
            room_residents_map = {}
            for r in residents:
                rm = str(r.get('room_number', '')).strip()
                matched_room = None
                num_only_rm = ''.join(c for c in rm if c.isdigit())

                for room in rooms:
                    r_num = room['room_number'] # vd: 'Phòng 101'
                    num_only_r = ''.join(c for c in r_num if c.isdigit())
                    if rm.lower() == r_num.lower() or (num_only_rm and num_only_rm == num_only_r):
                        matched_room = r_num
                        break

                target_key = matched_room if matched_room else (rm if rm else 'Chưa phân phòng')
                if target_key not in room_residents_map:
                    room_residents_map[target_key] = []
                room_residents_map[target_key].append(r)

            for room in rooms:
                rm_num = room['room_number']
                members = room_residents_map.get(rm_num, [])
                room['occupants'] = members
                room['occupant_count'] = len(members)
                max_cap = room.get('max_capacity', 2)
                if len(members) == 0:
                    room['status'] = 'EMPTY'       # Phòng trống
                elif len(members) >= max_cap:
                    room['status'] = 'FULL'        # Đầy phòng
                else:
                    room['status'] = 'AVAILABLE'   # Còn chỗ

            # Đảm bảo hiển thị cả các cư dân có tên phòng tùy biến hoặc chưa gán phòng
            standard_room_keys = set(room['room_number'] for room in rooms)
            for extra_key, extra_members in room_residents_map.items():
                if extra_key not in standard_room_keys and len(extra_members) > 0:
                    rooms.append({
                        'room_number': extra_key,
                        'floor': 1,
                        'max_capacity': max(2, len(extra_members)),
                        'price': 0,
                        'description': 'Phòng chưa phân loại',
                        'occupants': extra_members,
                        'occupant_count': len(extra_members),
                        'status': 'AVAILABLE'
                    })

            return rooms

    # =========================================================================
    # NHẬT KÝ RA VÀO (ACCESS LOGS)
    # =========================================================================

    def log_access(self, name: str, room_number: str = None, method: str = "Khuôn mặt + Vân tay", 
                   image_path: str = None, log_time: str = None, status: str = "SUCCESS", 
                   similarity_score: float = None, user_id: str = None) -> int:
        """Ghi nhận lượt ra vào mới của cư dân nhà trọ (kể cả FAILED / TIMEOUT / REMOTE_UNLOCK)."""
        if not log_time:
            log_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # Nếu chưa truyền số phòng hoặc user_id, tự động tra cứu từ danh sách cư dân
        if not room_number or not user_id:
            res = self.get_resident_by_user_id(user_id) if user_id else self.get_resident_by_name(name)
            if res:
                if not room_number:
                    room_number = res.get("room_number", "Không xác định")
                if not user_id:
                    user_id = str(res.get("user_id"))

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO access_logs (name, room_number, method, time, image_path, status, similarity_score, user_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (name, room_number or "Không xác định", method, log_time, image_path, status, similarity_score, user_id))

            conn.commit()
            return cursor.lastrowid

    def get_recent_access_logs(self, limit: int = 20) -> list:
        """Lấy danh sách các lượt ra vào mới nhất kèm ảnh đại diện nếu có."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT l.id, l.name, l.room_number, l.method, l.time, l.image_path, l.status, l.similarity_score,
                       r.avatar_path, COALESCE(l.user_id, r.user_id) AS user_id, r.is_active
                FROM access_logs l
                LEFT JOIN residents r ON (l.user_id IS NOT NULL AND l.user_id = r.user_id) 
                                      OR (l.user_id IS NULL AND l.name = r.name)
                ORDER BY l.id DESC
                LIMIT ?
            """, (limit,))
            return [dict(row) for row in cursor.fetchall()]

    def filter_access_logs(self, start_date: str = None, end_date: str = None, room_number: str = None, 
                           status: str = None, search: str = None, limit: int = 150) -> list:
        """Bộ lọc đa tiêu chí cho trang Nhật ký & Bằng chứng."""
        query = """
            SELECT l.id, l.name, l.room_number, l.method, l.time, l.image_path, l.status, l.similarity_score,
                   r.avatar_path, COALESCE(l.user_id, r.user_id) AS user_id
            FROM access_logs l
            LEFT JOIN residents r ON (l.user_id IS NOT NULL AND l.user_id = r.user_id) 
                                  OR (l.user_id IS NULL AND l.name = r.name)
            WHERE 1=1
        """
        params = []

        if start_date:
            query += " AND l.time >= ?"
            params.append(f"{start_date} 00:00:00")
        if end_date:
            query += " AND l.time <= ?"
            params.append(f"{end_date} 23:59:59")
        if room_number and room_number != "ALL":
            query += " AND l.room_number = ?"
            params.append(room_number)
        if status and status != "ALL":
            query += " AND l.status = ?"
            params.append(status)
        if search:
            query += " AND (l.name LIKE ? OR l.room_number LIKE ?)"
            params.extend([f"%{search}%", f"%{search}%"])

        query += " ORDER BY l.id DESC LIMIT ?"
        params.append(limit)

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_all_access_logs(self) -> list:
        """Lấy toàn bộ nhật ký ra vào để xuất báo cáo."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT l.id, l.name, l.room_number, l.method, l.time, l.image_path, l.status, l.similarity_score,
                       r.avatar_path
                FROM access_logs l
                LEFT JOIN residents r ON (l.user_id IS NOT NULL AND l.user_id = r.user_id) 
                                      OR (l.user_id IS NULL AND l.name = r.name)
                ORDER BY l.id DESC
            """)
            return [dict(row) for row in cursor.fetchall()]

    def get_rooms_dropdown(self) -> list:
        """Lấy danh sách phòng ngắn gọn phục vụ bộ lọc tìm kiếm (O(1) nhẹ không lặp cư dân)."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT room_number, floor FROM rooms ORDER BY floor ASC, room_number ASC")
            return [dict(r) for r in cursor.fetchall()]

    # =========================================================================
    # THỐNG KÊ & BÁO CÁO (ANALYTICS)
    # =========================================================================

    def get_analytics_summary(self) -> dict:
        """Thống kê chuyên sâu cho biểu đồ Chart.js và KPI Cards."""
        today_str = datetime.now().strftime("%Y-%m-%d")

        with self._get_connection() as conn:
            cursor = conn.cursor()

            # 1. Tổng cư dân & phòng
            cursor.execute("SELECT COUNT(*) as count FROM residents")
            total_residents = cursor.fetchone()['count']

            cursor.execute("SELECT COUNT(*) as total_rooms FROM rooms")
            total_rooms = cursor.fetchone()['total_rooms'] or 1

            cursor.execute("SELECT COUNT(DISTINCT room_number) as occupied_rooms FROM residents WHERE room_number IS NOT NULL AND room_number != ''")
            occupied_rooms = cursor.fetchone()['occupied_rooms']

            # 2. Số lượt ra vào hôm nay
            cursor.execute("SELECT COUNT(*) as today_count FROM access_logs WHERE time >= ? AND (status = 'SUCCESS' OR status IS NULL)", (f"{today_str} 00:00:00",))
            today_access = cursor.fetchone()['today_count']

            # 3. Cảnh báo an ninh trong 24h qua (FAILED hoặc TIMEOUT)
            cursor.execute("SELECT COUNT(*) as alert_count FROM access_logs WHERE time >= ? AND status IN ('FAILED', 'TIMEOUT')", (f"{today_str} 00:00:00",))
            security_alerts = cursor.fetchone()['alert_count']

            # 4. Phân bố lưu lượng theo 24 khung giờ trong ngày hôm nay (SQL GROUP BY O(1))
            hourly_counts = [0] * 24
            cursor.execute("""
                SELECT CAST(SUBSTR(time, 12, 2) AS INTEGER) AS hr, COUNT(*) AS cnt
                FROM access_logs
                WHERE time >= ?
                GROUP BY hr
            """, (f"{today_str} 00:00:00",))
            for row in cursor.fetchall():
                hr = row['hr']
                if hr is not None and 0 <= hr < 24:
                    hourly_counts[hr] = row['cnt']

            # 5. Lượt ra vào muộn sau giờ giới nghiêm (sau 23:00 hoặc trước 05:00)
            cursor.execute("""
                SELECT COUNT(*) as curfew_count 
                FROM access_logs 
                WHERE time >= ? AND (
                    SUBSTR(time, 12, 2) >= '23' OR SUBSTR(time, 12, 2) < '05'
                )
            """, (f"{today_str} 00:00:00",))
            curfew_count = cursor.fetchone()['curfew_count']

            return {
                "total_residents": total_residents,
                "total_rooms": total_rooms,
                "occupied_rooms": occupied_rooms,
                "occupancy_rate": round((occupied_rooms / total_rooms) * 100, 1) if total_rooms > 0 else 0,
                "today_access": today_access,
                "security_alerts": security_alerts,
                "curfew_count": curfew_count,
                "hourly_traffic": hourly_counts
            }

    # =========================================================================
    # XUẤT DỮ LIỆU SANG GOOGLE SHEETS / EXCEL (CSV UTF-8-BOM)
    # =========================================================================

    def export_logs_to_csv_string(self) -> str:
        """
        Xuất toàn bộ nhật ký ra vào thành chuỗi CSV định dạng UTF-8 có BOM.
        Tương thích tuyệt đối khi mở bằng Google Sheets hoặc Microsoft Excel.
        """
        logs = self.get_all_access_logs()
        output = io.StringIO()
        # Thêm ký tự BOM để Google Sheets / Excel nhận diện chuẩn tiếng Việt UTF-8
        output.write('\ufeff')

        writer = csv.writer(output, delimiter=',', quoting=csv.QUOTE_MINIMAL)
        # Tiêu đề bảng biểu
        writer.writerow([
            "Mã Lượt (ID)",
            "Thời Gian Ra Vào",
            "Họ Và Tên Cư Dân",
            "Phòng Số",
            "Hình Thức Xác Thực",
            "Tên File Ảnh Bằng Chứng"
        ])

        for log in logs:
            img_file = os.path.basename(log.get("image_path") or "") if log.get("image_path") else "Không có ảnh"
            writer.writerow([
                log["id"],
                log["time"],
                log["name"],
                log.get("room_number") or "Chưa rõ",
                log["method"],
                img_file
            ])

        return output.getvalue()
