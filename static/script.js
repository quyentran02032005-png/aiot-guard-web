// =============================================================================
// AIoT GUARD v2.0 PRO - CLIENT CORE REALTIME SCRIPT
// Biometric 2FA Face ID & AS608 Access Control System
// =============================================================================

// Khởi tạo kết nối Socket.IO
const socket = (typeof io !== 'undefined') ? io() : null;

// Biến lưu trữ phiên đăng ký cư dân Wizard
let g_enroll_token = null;
let g_enroll_face_ready = false;
let g_enroll_fp_ready = false;
let g_kiosk_timer_interval = null;

// =============================================================================
// 1. ÂM THANH THÔNG BÁO BẰNG WEB AUDIO API (KHÔNG CẦN FILE MP3 NGOÀI)
// =============================================================================

function playNotificationChime(type = 'success') {
    try {
        const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
        const now = audioCtx.currentTime;
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();

        if (type === 'success') {
            // Âm sắc hai nốt cao vui vẻ (D5 -> A5)
            osc.type = 'sine';
            osc.frequency.setValueAtTime(587.33, now);
            osc.frequency.setValueAtTime(880.00, now + 0.1);
            gain.gain.setValueAtTime(0.08, now);
            gain.gain.exponentialRampToValueAtTime(0.001, now + 0.35);
            osc.connect(gain);
            gain.connect(audioCtx.destination);
            osc.start();
            osc.stop(now + 0.35);
        } else if (type === 'error') {
            // Âm sắc cảnh báo trầm hai nốt (E4 -> C4)
            osc.type = 'sawtooth';
            osc.frequency.setValueAtTime(329.63, now);
            osc.frequency.setValueAtTime(261.63, now + 0.15);
            gain.gain.setValueAtTime(0.06, now);
            gain.gain.exponentialRampToValueAtTime(0.001, now + 0.4);
            osc.connect(gain);
            gain.connect(audioCtx.destination);
            osc.start();
            osc.stop(now + 0.4);
        }
    } catch (e) {
        // Trình duyệt chặn autoplay khi chưa có tương tác chuột
    }
}

// =============================================================================
// 2. SOCKET.IO: ĐIỀU HƯỚNG QUY TRÌNH 2FA THỜI GIAN THỰC (ADMIN & KIOSK)
// =============================================================================

if (socket) {
    socket.on('auth_step', function(data) {
        console.log('[Socket] auth_step:', data);

        // A. CẬP NHẬT TRÊN TRUNG TÂM CHỈ HUY (INDEX.HTML)
        updateAdminPipeline(data);

        // B. CẬP NHẬT TRÊN MÀN HÌNH KIOSK CỬA (KIOSK.HTML)
        updateKioskTerminal(data);
    });

    socket.on('new_access_log', function(data) {
        console.log('[Socket] new_access_log:', data);
        prependTimelineFeedItem(data);
        incrementTodayStats();
    });

    // Sự kiện thu thập Face ID trong Wizard Modal
    socket.on('enrollment_progress', function(data) {
        updateFaceEnrollmentProgress(data);
    });

    socket.on('enrollment_face_done', function(data) {
        handleFaceEnrollmentComplete(data);
    });

    // Sự kiện tiến trình nạp vân tay AS608
    socket.on('fingerprint_enroll_step', function(data) {
        handleFingerprintEnrollStep(data);
    });

    // Sự kiện chuyển đổi chế độ Camera (CCTV vs Quét mở cửa 2FA)
    socket.on('camera_mode_changed', function(data) {
        updateCameraModeUI(data.door_trigger_enabled);
    });
}

// =============================================================================
// 3. PIPELINE STEPPER TRÊN BẢNG ĐIỀU KHIỂN CHÍNH (INDEX.HTML)
// =============================================================================

function updateAdminPipeline(data) {
    const p1 = document.getElementById('pipe-step-1');
    const p2 = document.getElementById('pipe-step-2');
    const p3 = document.getElementById('pipe-step-3');
    const s1 = document.getElementById('pipe-status-1');
    const s2 = document.getElementById('pipe-status-2');
    const s3 = document.getElementById('pipe-status-3');
    const lockStatus = document.getElementById('kpi-lock-status');
    const hudUserBox = document.getElementById('live-hud-user-box');
    const hudUserText = document.getElementById('live-hud-user-text');

    if (!p1 || !p2 || !p3) return;

    if (data.step === 'SCANNING_FACE') {
        p1.className = 'pipe-step active';
        p2.className = 'pipe-step';
        p3.className = 'pipe-step';
        if (s1) s1.innerText = 'Đang phát hiện...';
        if (s2) s2.innerText = 'Chờ đặt ngón tay';
        if (s3) s3.innerText = 'Khóa an toàn 0°';
        if (lockStatus) {
            lockStatus.className = 'badge-status locked';
            lockStatus.innerHTML = '<i data-lucide="lock"></i> ĐANG KHÓA';
        }
        if (hudUserBox) hudUserBox.style.display = 'none';

    } else if (data.step === 'WAITING_FINGERPRINT') {
        p1.className = 'pipe-step';
        p2.className = 'pipe-step active';
        p3.className = 'pipe-step';
        if (s1) s1.innerText = `Đã nhận diện: ${data.name}`;
        if (s2) s2.innerText = `Cần chạm vân tay (ID #${data.finger_id || '?'})`;
        if (s3) s3.innerText = 'Chờ chốt mở...';
        if (hudUserBox && hudUserText) {
            hudUserText.innerText = `${data.name} (${data.room_number || ''}) - Chờ vân tay`;
            hudUserBox.style.display = 'flex';
        }
        playNotificationChime('success');

    } else if (data.step === 'SUCCESS') {
        p1.className = 'pipe-step';
        p2.className = 'pipe-step';
        p3.className = 'pipe-step active';
        if (s3) s3.innerText = 'ĐÃ MỞ CỬA 90° (3.5s)';
        if (lockStatus) {
            lockStatus.className = 'badge-status unlocked';
            lockStatus.innerHTML = '<i data-lucide="unlock"></i> ĐÃ MỞ KHÓA';
        }
        playNotificationChime('success');

    } else if (data.step === 'FAILED' || data.step === 'TIMEOUT') {
        p2.className = 'pipe-step';
        if (s2) s2.innerText = data.step === 'FAILED' ? 'Sai vân tay!' : 'Hết giờ chờ!';
        playNotificationChime('error');
    }

    if (typeof lucide !== 'undefined') lucide.createIcons();
}

// =============================================================================
// 4. KIOSK TERMINAL STEPPER & POPUP (KIOSK.HTML)
// =============================================================================

function updateKioskTerminal(data) {
    const k1 = document.getElementById('kiosk-step-1');
    const k2 = document.getElementById('kiosk-step-2');
    const k3 = document.getElementById('kiosk-step-3');
    const welcomeOverlay = document.getElementById('kiosk-welcome-overlay');
    const alertOverlay = document.getElementById('kiosk-alert-overlay');
    const timerBar = document.getElementById('kiosk-timer-bar');
    const cancelBtn = document.getElementById('btn-kiosk-cancel');
    const virtualFpBox = document.getElementById('kiosk-virtual-fp-box');

    if (!k1 || !k2 || !k3) return;

    if (data.step === 'SCANNING_FACE') {
        if (welcomeOverlay) welcomeOverlay.style.display = 'none';
        if (alertOverlay) alertOverlay.style.display = 'none';
        if (timerBar) timerBar.style.display = 'none';
        if (cancelBtn) cancelBtn.style.display = 'none';
        if (virtualFpBox) virtualFpBox.style.display = 'none';
        clearInterval(g_kiosk_timer_interval);

        k1.className = 'kiosk-step-card active';
        k2.className = 'kiosk-step-card';
        k3.className = 'kiosk-step-card';

        document.getElementById('step-1-badge').innerText = 'ĐANG QUÉT MẶT';
        document.getElementById('step-1-desc').innerText = 'Vui lòng nhìn thẳng vào camera cửa ra vào.';
        document.getElementById('step-2-badge').innerText = 'CHỜ VÂN TAY';
        document.getElementById('step-2-desc').innerText = 'Chạm ngón tay đã đăng ký lên mặt kính cảm biến quang học.';
        document.getElementById('step-3-badge').innerText = 'CHỐT KHÓA';
        document.getElementById('step-3-desc').innerText = 'Chốt Servo xoay 90° mở cửa đón cư dân và tự động khóa lại.';

    } else if (data.step === 'WAITING_FINGERPRINT') {
        k1.className = 'kiosk-step-card success';
        k2.className = 'kiosk-step-card active';
        k3.className = 'kiosk-step-card';
        if (cancelBtn) cancelBtn.style.display = 'inline-flex';
        if (virtualFpBox) virtualFpBox.style.display = data.virtual_hardware ? 'flex' : 'none';

        document.getElementById('step-1-badge').innerText = 'MẶT HỢP LỆ';
        document.getElementById('step-1-desc').innerText = `Xác nhận cư dân: ${data.name} (${data.room_number || 'Chưa rõ'}).`;
        document.getElementById('step-2-badge').innerText = data.virtual_hardware ? 'DEMO VÂN TAY' : 'CHẠM VÂN TAY';
        document.getElementById('step-2-desc').innerText = data.virtual_hardware
            ? `Chế độ Web Cloud/Demo: Bấm nút bên dưới để mô phỏng quét vân tay ID #${data.finger_id || 1}.`
            : `Đèn đỏ AS608 đang sáng. Hãy chạm ngón tay vào cảm biến...`;

        // Đếm ngược 20 giây trực quan
        startKioskCountdown(20);
        playNotificationChime('success');

    } else if (data.step === 'SUCCESS') {
        k1.className = 'kiosk-step-card success';
        k2.className = 'kiosk-step-card success';
        k3.className = 'kiosk-step-card success';
        clearInterval(g_kiosk_timer_interval);
        if (timerBar) timerBar.style.display = 'none';
        if (cancelBtn) cancelBtn.style.display = 'none';
        if (virtualFpBox) virtualFpBox.style.display = 'none';

        document.getElementById('step-3-badge').innerText = 'ĐÃ MỞ CỬA';
        document.getElementById('step-3-desc').innerText = 'Xác thực 2FA thành công! Chốt cửa đang mở.';

        // Hiện popup chúc mừng cư dân
        if (welcomeOverlay) {
            document.getElementById('kiosk-welcome-name').innerText = data.name || 'Cư Dân';
            document.getElementById('kiosk-welcome-room').innerText = data.room_number ? `Phòng ${data.room_number}` : 'Cư Dân Tòa Nhà';
            const avatarImg = document.getElementById('kiosk-welcome-avatar');
            if (avatarImg && data.image_url) avatarImg.src = data.image_url;

            welcomeOverlay.style.display = 'flex';
            setTimeout(() => {
                welcomeOverlay.style.display = 'none';
            }, 3500);
        }
        playNotificationChime('success');

    } else if (data.step === 'FAILED' || data.step === 'TIMEOUT') {
        k2.className = 'kiosk-step-card error';
        clearInterval(g_kiosk_timer_interval);
        if (timerBar) timerBar.style.display = 'none';
        if (cancelBtn) cancelBtn.style.display = 'none';
        if (virtualFpBox) virtualFpBox.style.display = 'none';

        if (alertOverlay) {
            const titleEl = document.getElementById('kiosk-alert-title');
            const descEl = document.getElementById('kiosk-alert-desc');
            if (data.step === 'FAILED') {
                titleEl.innerText = 'SAI DẤU VÂN TAY!';
                descEl.innerText = data.message || 'Vân tay quét không khớp với khuôn mặt của cư dân này. Cửa giữ khóa an toàn.';
            } else {
                titleEl.innerText = 'HẾT THỜI GIAN QUÉT!';
                descEl.innerText = data.message || 'Đã quá 20 giây chờ vân tay. Vui lòng quét lại từ khuôn mặt.';
            }
            alertOverlay.style.display = 'flex';
            setTimeout(() => {
                alertOverlay.style.display = 'none';
            }, 3000);
        }
        playNotificationChime('error');
    }

    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function startKioskCountdown(seconds) {
    const timerBar = document.getElementById('kiosk-timer-bar');
    const timerFill = document.getElementById('kiosk-timer-fill');
    const timerLabel = document.getElementById('kiosk-timer-label');
    if (!timerBar || !timerFill || !timerLabel) return;

    timerBar.style.display = 'block';
    let timeLeft = seconds;
    timerFill.style.width = '100%';
    timerLabel.innerText = `${timeLeft}s`;

    clearInterval(g_kiosk_timer_interval);
    g_kiosk_timer_interval = setInterval(() => {
        timeLeft--;
        if (timeLeft <= 0) {
            clearInterval(g_kiosk_timer_interval);
            timerBar.style.display = 'none';
        } else {
            const pct = (timeLeft / seconds) * 100;
            timerFill.style.width = `${pct}%`;
            timerLabel.innerText = `${timeLeft}s`;
        }
    }, 1000);
}

function cancelKioskAuth() {
    fetch('/api/cancel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' }
    }).catch(e => console.error('Lỗi hủy xác thực Kiosk:', e));
}

function triggerVirtualFingerprint(action = 'match') {
    fetch('/api/virtual_fingerprint', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action })
    }).catch(e => console.error('Lỗi mô phỏng vân tay:', e));
}

// =============================================================================
// 5. TIMELINE FEED: THÊM DÒNG SỰ KIỆN MỚI TRỰC TIẾP
// =============================================================================

function prependTimelineFeedItem(data) {
    const feed = document.getElementById('timeline-feed');
    if (!feed) return;

    // Xóa placeholder rỗng nếu có
    const empty = feed.querySelector('.timeline-empty');
    if (empty) empty.remove();

    const cleanImg = data.image_url ? data.image_url.split('/').pop() : '';
    let statusClass = 'status-success';
    let iconName = 'check';

    if (data.status === 'FAILED') {
        statusClass = 'status-failed';
        iconName = 'x';
    } else if (data.status === 'REMOTE_UNLOCK') {
        statusClass = 'status-remote';
        iconName = 'key';
    }

    const item = document.createElement('div');
    item.className = `timeline-item ${statusClass}`;
    item.style.animation = 'modalPop 0.3s ease-out';

    const avatarHtml = cleanImg ? 
        `<img src="/proofs/${cleanImg}" alt="${data.name}" onerror="this.src='/static/default_avatar.png'">` :
        `<div class="avatar-placeholder"><i data-lucide="user"></i></div>`;

    const proofBtn = cleanImg ? 
        `<button class="btn-proof-tiny" onclick="openProofModal('/proofs/${cleanImg}', '${data.name}', '${data.time}')" title="Xem ảnh bằng chứng">
            <i data-lucide="image"></i>
         </button>` : '';

    const timeShort = data.time ? data.time.split(' ').pop() : 'Vừa xong';

    item.innerHTML = `
        <div class="timeline-avatar">
            ${avatarHtml}
            <span class="timeline-status-badge">
                <i data-lucide="${iconName}"></i>
            </span>
        </div>
        <div class="timeline-body">
            <div class="timeline-top">
                <strong class="timeline-name">${data.name || 'Không xác định'}</strong>
                <span class="timeline-time">${timeShort}</span>
            </div>
            <div class="timeline-bottom">
                <span class="timeline-room">${data.room_number || 'Chưa rõ'}</span>
                <span class="timeline-method">${data.method || '2FA'}</span>
                ${proofBtn}
            </div>
        </div>
    `;

    feed.prepend(item);

    // Giới hạn hiển thị 15 bản ghi
    if (feed.children.length > 15) {
        feed.removeChild(feed.lastChild);
    }

    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function incrementTodayStats() {
    const el = document.getElementById('kpi-today-access');
    if (el) {
        const cur = parseInt(el.innerText) || 0;
        el.innerText = cur + 1;
    }
}

// =============================================================================
// 6. NÚT MỞ CỬA TỪ XA (REMOTE UNLOCK)
// =============================================================================

function triggerRemoteUnlock() {
    const btn = document.getElementById('btn-remote-unlock');
    if (btn) {
        btn.disabled = true;
        btn.style.opacity = '0.7';
    }

    fetch('/api/remote_unlock', { method: 'POST' })
    .then(r => r.json())
    .then(data => {
        if (data.status === 'success') {
            playNotificationChime('success');
            Swal.fire({
                toast: true,
                position: 'top-end',
                icon: 'success',
                title: 'Đã gửi lệnh mở khóa từ xa!',
                text: 'Chốt Servo trên cửa đang mở trong 3.5 giây',
                showConfirmButton: false,
                timer: 3500,
                background: '#121826',
                color: '#fff',
                iconColor: '#4ade80'
            });
        } else {
            Swal.fire({
                icon: 'error',
                title: 'Không thể mở cửa',
                text: data.message || 'Lỗi kết nối tới ESP32',
                background: '#121826',
                color: '#fff'
            });
        }
    })
    .catch(err => {
        Swal.fire({
            icon: 'error',
            title: 'Lỗi mạng',
            text: err.message,
            background: '#121826',
            color: '#fff'
        });
    })
    .finally(() => {
        setTimeout(() => {
            if (btn) {
                btn.disabled = false;
                btn.style.opacity = '1';
            }
        }, 3500);
    });
}

// =============================================================================
// 7. WIZARD 3 BƯỚC: ĐĂNG KÝ CƯ DÂN KHÉP KÍN (FACE ID + AS608)
// =============================================================================

function openEnrollWizardModal() {
    const modal = document.getElementById('enroll-wizard-modal');
    if (!modal) return;

    // Reset các bước
    goToWizardStep(1);
    g_enroll_token = null;
    g_enroll_face_ready = false;
    g_enroll_fp_ready = false;

    // Tìm ID vân tay gợi ý tiếp theo
    fetch('/api/residents/matrix')
    .then(r => r.json())
    .catch(() => {})
    .finally(() => {
        modal.classList.add('show');
        if (typeof lucide !== 'undefined') lucide.createIcons();
    });
}

function closeEnrollWizardModal() {
    const modal = document.getElementById('enroll-wizard-modal');
    if (modal) modal.classList.remove('show');
    // Hủy phiên Face ID nếu đang chạy dở
    fetch('/api/cancel_enrollment', { method: 'POST' }).catch(() => {});
}

function goToWizardStep(step) {
    for (let i = 1; i <= 3; i++) {
        const node = document.getElementById(`wiz-step-node-${i}`);
        const tab = document.getElementById(`wiz-tab-${i}`);
        if (node) {
            if (i === step) node.classList.add('active');
            else if (i < step) node.classList.add('active');
            else node.classList.remove('active');
        }
        if (tab) {
            if (i === step) tab.classList.add('active');
            else tab.classList.remove('active');
        }
    }
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function goToWizardStep2(event) {
    if (event) event.preventDefault();
    const name = document.getElementById('wiz-name').value.trim();
    const room = document.getElementById('wiz-room').value;

    if (!name || !room) {
        Swal.fire({
            icon: 'warning',
            title: 'Thiếu thông tin',
            text: 'Vui lòng nhập Họ tên và Chọn phòng ở!',
            background: '#121826',
            color: '#fff'
        });
        return;
    }

    goToWizardStep(2);
    // Tự động kích hoạt phiên quét mặt
    startFaceScanSession();
}

function startFaceScanSession() {
    const btn = document.getElementById('btn-activate-face-scan');
    const guidanceTitle = document.getElementById('face-guidance-title');
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span>⏳ Đang quét mặt...</span>';
    }
    if (guidanceTitle) guidanceTitle.innerText = 'Nhìn thẳng vào camera...';

    // Reset progress
    document.getElementById('wiz-face-progress').style.width = '0%';
    document.getElementById('wiz-face-samples').innerText = '0 / 15 mẫu';
    document.getElementById('wiz-face-percent').innerText = '0%';

    ['center', 'left', 'right', 'up', 'down'].forEach(p => {
        const badge = document.getElementById(`badge-pose-${p}`);
        if (badge) badge.classList.remove('captured');
    });

    fetch('/api/start_enrollment', { method: 'POST' })
    .then(r => r.json())
    .catch(err => {
        console.error('Lỗi start_enrollment:', err);
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '<i data-lucide="scan"></i><span>Bắt Đầu Quét Mặt</span>';
            if (typeof lucide !== 'undefined') lucide.createIcons();
        }
    });
}

function updateFaceEnrollmentProgress(data) {
    const progressBar = document.getElementById('wiz-face-progress');
    const samplesEl = document.getElementById('wiz-face-samples');
    const percentEl = document.getElementById('wiz-face-percent');
    const guidanceTitle = document.getElementById('face-guidance-title');

    const samples = data.samples !== undefined ? data.samples : (data.captured || 0);
    const total = data.total_needed || 15;
    const pct = data.percent !== undefined ? data.percent : Math.round((samples / total) * 100);

    if (progressBar) progressBar.style.width = `${pct}%`;
    if (samplesEl) samplesEl.innerText = `${samples} / ${total} mẫu`;
    if (percentEl) percentEl.innerText = `${pct}%`;
    if (guidanceTitle && data.instruction) guidanceTitle.innerText = data.instruction;

    if (data.pose) {
        const poseMap = { 'CENTER': 'center', 'LEFT': 'left', 'RIGHT': 'right', 'UP': 'up', 'DOWN': 'down' };
        const id = poseMap[data.pose];
        const badge = document.getElementById(`badge-pose-${id}`);
        if (badge) badge.classList.add('captured');
    }
}

function handleFaceEnrollmentComplete(data) {
    g_enroll_token = data.token;
    g_enroll_face_ready = true;

    const btnNext = document.getElementById('btn-wiz-to-fp');
    if (btnNext) {
        btnNext.disabled = false;
        btnNext.classList.add('pulse-ready');
    }

    const guidanceTitle = document.getElementById('face-guidance-title');
    if (guidanceTitle) guidanceTitle.innerText = '✅ Quét Face ID thành công!';

    const btnActivate = document.getElementById('btn-activate-face-scan');
    if (btnActivate) {
        btnActivate.disabled = false;
        btnActivate.innerHTML = '<i data-lucide="check"></i><span>Đã Thu Thập Đủ 15 Mẫu</span>';
        btnActivate.style.background = '#059669';
    }

    // Gán gợi ý ID vân tay
    const fpIdInput = document.getElementById('wiz-finger-id');
    const fpIdLabel = document.getElementById('wiz-fp-id-label');
    if (fpIdInput && data.suggested_finger_id) {
        fpIdInput.value = data.suggested_finger_id;
        if (fpIdLabel) fpIdLabel.innerText = data.suggested_finger_id;
    }

    // Tự động chuyển tiếp sau 1.2 giây
    setTimeout(() => {
        goToWizardStep(3);
    }, 1200);
}

function triggerWizardFpScan(forceVirtual = false) {
    const fingerId = document.getElementById('wiz-finger-id').value || 1;
    const btn = document.getElementById('btn-wiz-start-fp');
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = forceVirtual ? '<span>⏳ Đang mô phỏng AS608...</span>' : '<span>⏳ Đang mở cảm biến AS608...</span>';
    }

    document.getElementById('wiz-fp-title').innerText = `👉 Đặt ngón tay lên cảm biến (ID #${fingerId})...`;
    document.getElementById('wiz-fp-desc').innerText = forceVirtual
        ? 'Đang mô phỏng quy trình chạm 2 lần trên Web...'
        : 'Chạm ngón tay chắc chắn vào mặt kính đèn đỏ của AS608...';
    document.getElementById('wiz-fp-progress-bar').style.width = '15%';
    document.getElementById('wiz-fp-percent').innerText = '15%';
    document.getElementById('wiz-fp-badge').innerText = 'Đang đợi tay';

    fetch('/api/start_fingerprint_enroll', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: parseInt(fingerId), virtual: forceVirtual })
    })
    .then(r => r.json())
    .then(data => {
        if (data.status !== 'started') {
            Swal.fire({
                icon: 'error',
                title: 'Lỗi nạp vân tay',
                text: data.message || 'Không thể gửi lệnh tới ESP32',
                background: '#121826',
                color: '#fff'
            });
            if (btn) {
                btn.disabled = false;
                btn.innerHTML = '<span>Thử lại</span>';
            }
        }
    })
    .catch(err => {
        console.error(err);
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '<span>Thử lại</span>';
        }
    });
}

function handleFingerprintEnrollStep(data) {
    const bar = document.getElementById('wiz-fp-progress-bar');
    const pct = document.getElementById('wiz-fp-percent');
    const badge = document.getElementById('wiz-fp-badge');
    const title = document.getElementById('wiz-fp-title');
    const desc = document.getElementById('wiz-fp-desc');
    const checkIcon = document.querySelector('#wiz-fp-graphic .fp-check-icon');
    const btnComplete = document.getElementById('btn-complete-enroll');

    if (!bar) return;

    if (data.step === 1) {
        bar.style.width = '30%';
        if (pct) pct.innerText = '30%';
        if (badge) badge.innerText = 'Chạm lần 1';
        if (title) title.innerText = '👉 Đặt ngón tay lên cảm biến (Lần 1)';
        if (desc) desc.innerText = data.message || 'Cảm biến đang quét...';

    } else if (data.step === 2) {
        bar.style.width = '60%';
        if (pct) pct.innerText = '60%';
        if (badge) badge.innerText = 'Nhấc tay ra';
        if (title) title.innerText = '✋ Nhấc ngón tay ra khỏi cảm biến!';
        if (desc) desc.innerText = data.message || 'Đã chụp mẫu 1. Chuẩn bị đặt lại...';

    } else if (data.step === 3) {
        bar.style.width = '80%';
        if (pct) pct.innerText = '80%';
        if (badge) badge.innerText = 'Chạm lần 2';
        if (title) title.innerText = '👉 Đặt lại CÙNG ngón tay đó (Lần 2)';
        if (desc) desc.innerText = data.message || 'Cảm biến đang đối chiếu 2 lần chạm...';

    } else if (data.step === 4) {
        bar.style.width = '100%';
        if (pct) pct.innerText = '100%';
        if (badge) badge.innerText = 'Thành công ✔';
        if (title) title.innerText = `🎉 Đã lưu vân tay ID #${data.id} thành công!`;
        if (desc) desc.innerText = 'Bộ nhớ chip AS608 đã ghi nhận mẫu vân tay.';
        if (checkIcon) checkIcon.style.display = 'flex';

        g_enroll_fp_ready = true;
        if (btnComplete) {
            btnComplete.disabled = false;
            btnComplete.classList.add('pulse-ready');
        }
        playNotificationChime('success');

    } else if (data.step === -1) {
        bar.style.width = '0%';
        if (pct) pct.innerText = '0%';
        if (badge) badge.innerText = 'Thất bại ✖';
        if (title) title.innerText = '❌ Không thành công';
        if (desc) desc.innerText = data.message || 'Vui lòng bấm Thử lại.';
        const btnStart = document.getElementById('btn-wiz-start-fp');
        if (btnStart) {
            btnStart.disabled = false;
            btnStart.innerHTML = '<span>Thử lại</span>';
        }
        playNotificationChime('error');
    }
}

function submitCompleteEnrollment() {
    if (!g_enroll_token) {
        Swal.fire({
            icon: 'warning',
            title: 'Chưa quét khuôn mặt',
            text: 'Vui lòng hoàn thành bước quét Face ID trước!',
            background: '#121826',
            color: '#fff'
        });
        return;
    }

    const name = document.getElementById('wiz-name').value.trim();
    const roomNumber = document.getElementById('wiz-room').value.trim();
    const birthYear = document.getElementById('wiz-birth').value.trim();
    const phone = document.getElementById('wiz-phone').value.trim();
    const cccd = document.getElementById('wiz-cccd').value.trim();
    const fingerId = document.getElementById('wiz-finger-id').value.trim() || '1';

    const btnSubmit = document.getElementById('btn-complete-enroll');
    if (btnSubmit) {
        btnSubmit.disabled = true;
        btnSubmit.innerHTML = '<span>⏳ Đang ghi nhận vào cơ sở dữ liệu...</span>';
    }

    fetch('/api/complete_enrollment', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            token: g_enroll_token,
            name: name,
            room_number: roomNumber,
            birth_year: birthYear,
            phone: phone,
            cccd: cccd,
            finger_id: fingerId
        })
    })
    .then(r => r.json())
    .then(data => {
        if (data.status === 'success') {
            closeEnrollWizardModal();
            Swal.fire({
                icon: 'success',
                title: 'Đăng Ký Thành Công!',
                html: `<strong>${name}</strong> (${roomNumber}) đã được thêm vào hệ thống.<br>Cư dân có thể xác thực ra vào bằng Face ID & Vân tay ngay bây giờ!`,
                background: '#121826',
                color: '#fff',
                confirmButtonColor: '#10b981'
            }).then(() => {
                window.location.reload();
            });
        } else {
            Swal.fire({
                icon: 'error',
                title: 'Lỗi lưu dữ liệu',
                text: data.message || 'Không thể hoàn tất đăng ký',
                background: '#121826',
                color: '#fff'
            });
        }
    })
    .catch(err => {
        Swal.fire({
            icon: 'error',
            title: 'Lỗi mạng',
            text: err.message,
            background: '#121826',
            color: '#fff'
        });
    })
    .finally(() => {
        if (btnSubmit) {
            btnSubmit.disabled = false;
            btnSubmit.innerHTML = '<i data-lucide="check-circle-2"></i><span>Hoàn Tất & Lưu Cư Dân</span>';
            if (typeof lucide !== 'undefined') lucide.createIcons();
        }
    });
}

// =============================================================================
// 8. CHART.JS: BIỂU ĐỒ MẬT ĐỘ RA VÀO 24 KHUNG GIỜ
// =============================================================================

function initHourlyChart(trafficData) {
    const canvas = document.getElementById('trafficHourlyChart');
    if (!canvas || typeof Chart === 'undefined') return;

    const ctx = canvas.getContext('2d');
    const hours = Array.from({ length: 24 }, (_, i) => `${String(i).padStart(2, '0')}h`);
    const dataValues = trafficData || Array(24).fill(0);

    // Gradient neon cyan sang xanh tím
    const gradient = ctx.createLinearGradient(0, 0, 0, 220);
    gradient.addColorStop(0, 'rgba(56, 189, 248, 0.45)');
    gradient.addColorStop(0.7, 'rgba(99, 102, 241, 0.15)');
    gradient.addColorStop(1, 'rgba(99, 102, 241, 0.0)');

    new Chart(ctx, {
        type: 'line',
        data: {
            labels: hours,
            datasets: [{
                label: 'Lượt Ra Vào',
                data: dataValues,
                borderColor: '#38bdf8',
                borderWidth: 2.5,
                backgroundColor: gradient,
                fill: true,
                tension: 0.35,
                pointBackgroundColor: '#38bdf8',
                pointBorderColor: '#0f172a',
                pointBorderWidth: 2,
                pointRadius: 3.5,
                pointHoverRadius: 6
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
                tooltip: {
                    backgroundColor: 'rgba(15, 23, 42, 0.9)',
                    titleColor: '#fff',
                    bodyColor: '#38bdf8',
                    borderColor: 'rgba(255, 255, 255, 0.1)',
                    borderWidth: 1,
                    padding: 10,
                    displayColors: false,
                    callbacks: {
                        label: function(context) {
                            return `${context.parsed.y} lượt ra vào`;
                        }
                    }
                }
            },
            scales: {
                x: {
                    grid: { color: 'rgba(255, 255, 255, 0.05)' },
                    ticks: { color: '#64748b', font: { family: "'JetBrains Mono', monospace", size: 10.5 } }
                },
                y: {
                    beginAtZero: true,
                    suggestedMax: 6,
                    grid: { color: 'rgba(255, 255, 255, 0.05)' },
                    ticks: { stepSize: 1, color: '#64748b', font: { family: "'JetBrains Mono', monospace", size: 10.5 } }
                }
            }
        }
    });
}

// =============================================================================
// 9. SƠ ĐỒ PHÒNG TRỌ (ROOM MATRIX POPUP)
// =============================================================================

function showRoomMembers(roomNumber, occupants) {
    if (!occupants || occupants.length === 0) {
        Swal.fire({
            title: `Phòng ${roomNumber}`,
            text: 'Hiện tại phòng này đang trống, chưa có cư dân nào đăng ký thuê.',
            icon: 'info',
            background: '#121826',
            color: '#fff',
            confirmButtonColor: '#3b82f6'
        });
        return;
    }

    let listHtml = '<div style="display: flex; flex-direction: column; gap: 10px; margin-top: 14px; text-align: left;">';
    occupants.forEach(occ => {
        const statusBadge = occ.is_active === 1 ?
            '<span style="color: #4ade80; font-size: 11px;">● Đang ở</span>' :
            '<span style="color: #f87171; font-size: 11px;">● Đã tạm khóa</span>';

        listHtml += `
            <div style="background: rgba(255,255,255,0.05); padding: 10px 14px; border-radius: 8px; border: 1px solid rgba(255,255,255,0.08); display: flex; justify-content: space-between; align-items: center;">
                <div>
                    <strong style="color: #fff; font-size: 14px;">${occ.name}</strong>
                    <div style="font-size: 12px; color: #94a3b8;">${occ.phone || 'Chưa có SĐT'}</div>
                </div>
                <div>${statusBadge}</div>
            </div>
        `;
    });
    listHtml += '</div>';

    Swal.fire({
        title: `Cư Dân Phòng ${roomNumber} (${occupants.length} người)`,
        html: listHtml,
        background: '#121826',
        color: '#fff',
        confirmButtonColor: '#3b82f6',
        confirmButtonText: 'Đóng'
    });
}

// =============================================================================
// 10. GỬI TIN NHẮN TÙY CHỌN RA MÀN HÌNH LCD
// =============================================================================

function openLcdMessageModal() {
    const modal = document.getElementById('lcd-message-modal');
    if (modal) modal.classList.add('show');
}

function closeLcdMessageModal() {
    const modal = document.getElementById('lcd-message-modal');
    if (modal) modal.classList.remove('show');
}

function sendCustomLcdMessage() {
    const l1 = document.getElementById('lcd-line-1').value.trim();
    const l2 = document.getElementById('lcd-line-2').value.trim();

    fetch('/api/send_lcd_message', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ line1: l1, line2: l2 })
    })
    .then(r => r.json())
    .then(data => {
        if (data.status === 'success') {
            closeLcdMessageModal();
            Swal.fire({
                toast: true,
                position: 'top-end',
                icon: 'success',
                title: 'Đã gửi thông báo ra LCD!',
                showConfirmButton: false,
                timer: 2500,
                background: '#121826',
                color: '#fff'
            });
        }
    });
}

// =============================================================================
// 12. TELEMETRY: ĐỊNH KỲ KIỂM TRA PHẦN CỨNG ESP32 (10 GIÂY/LẦN)
// =============================================================================

function pollSystemHealth() {
    fetch('/api/system_health')
    .then(r => r.json())
    .then(data => {
        const dot = document.getElementById('telemetry-esp-dot') || document.getElementById('telemetry-dot');
        const ping = document.getElementById('telemetry-esp-ping') || document.getElementById('telemetry-ping');
        const rssi = document.getElementById('telemetry-esp-rssi');
        const ipEl = document.getElementById('telemetry-esp-ip');
        const esp = data.esp32 || {};
        const online = esp.online !== undefined ? esp.online : data.esp32_online;

        if (online) {
            if (dot) dot.className = 'telemetry-dot online';
            if (ping) ping.innerText = esp.mode === 'cloud_esp32' ? 'Cloud Sync' : `${esp.ping_ms || data.ping_ms || 0} ms`;
            if (rssi) rssi.innerText = `${esp.rssi || data.esp32_rssi || -60} dBm`;
            if (ipEl && esp.ip) ipEl.innerText = esp.ip;
        } else {
            if (dot) dot.className = 'telemetry-dot';
            if (ping) ping.innerText = 'Cloud Demo';
            if (rssi) rssi.innerText = 'Mô phỏng Web';
        }
    })
    .catch(() => {});
}

// Bắt đầu chu kỳ thăm dò
setInterval(pollSystemHealth, 10000);

// =============================================================================
// 13. TÌM KIẾM NHANH TOÀN CỤC (CTRL + K) & MENU ĐIỆN THOẠI (MOBILE DRAWER)
// =============================================================================

function toggleMobileSidebar(forceOpen) {
    const sidebar = document.getElementById('dashboard-sidebar');
    const backdrop = document.getElementById('sidebar-backdrop');
    if (!sidebar) return;

    const shouldOpen = (forceOpen !== undefined) ? forceOpen : !sidebar.classList.contains('mobile-open');
    if (shouldOpen) {
        sidebar.classList.add('mobile-open');
        if (backdrop) backdrop.classList.add('show');
        document.body.style.overflow = 'hidden';
    } else {
        sidebar.classList.remove('mobile-open');
        if (backdrop) backdrop.classList.remove('show');
        document.body.style.overflow = '';
    }
}

document.addEventListener('keydown', function(e) {
    if ((e.ctrlKey || e.metaKey) && e.key === 'k') {
        e.preventDefault();
        const searchInput = document.getElementById('global-search-input');
        if (searchInput) searchInput.focus();
    }
    if (e.key === 'Escape') {
        toggleMobileSidebar(false);
        closeEnrollWizardModal();
        closeLcdMessageModal();
        const proofModal = document.getElementById('proof-modal');
        if (proofModal) proofModal.classList.remove('show');
    }
});

function handleGlobalSearch(event) {
    if (event.key === 'Enter') {
        const query = event.target.value.trim();
        if (query) {
            window.location.href = `/logs?search=${encodeURIComponent(query)}`;
        }
    }
}

// Modal xem ảnh bằng chứng
function openProofModal(imageUrl, name, time) {
    const modal = document.getElementById('proof-modal');
    const img = document.getElementById('proof-modal-img');
    const nameEl = document.getElementById('proof-meta-name');
    const timeEl = document.getElementById('proof-meta-time');

    if (modal && img) {
        img.src = imageUrl;
        if (nameEl) nameEl.innerText = `Cư dân: ${name || 'Chưa rõ'}`;
        if (timeEl) timeEl.innerText = `Thời gian: ${time || 'Chưa rõ'}`;
        modal.classList.add('show');
        if (typeof lucide !== 'undefined') lucide.createIcons();
    }
}

function closeProofModal() {
    const modal = document.getElementById('proof-modal');
    if (modal) modal.classList.remove('show');
}


// =============================================================================
// 14. CẤU HÌNH NGUỒN CAMERA RTSP NGOÀI CỔNG / ĐIỆN THOẠI (YKIEN2)
// =============================================================================

function openCameraConfigModal() {
    const modal = document.getElementById('camera-config-modal');
    if (!modal) return;

    fetch('/api/camera/source')
    .then(r => r.json())
    .then(data => {
        const src = data.camera_src;
        const inputGroup = document.getElementById('rtsp-input-group');
        const inputField = document.getElementById('camera-source-input');

        if (src === '0' || src === '') {
            const rbWebcam = document.getElementById('cam-type-webcam');
            if (rbWebcam) rbWebcam.checked = true;
            if (inputGroup) inputGroup.style.display = 'none';
        } else {
            const rbRtsp = document.getElementById('cam-type-rtsp');
            if (rbRtsp) rbRtsp.checked = true;
            if (inputGroup) inputGroup.style.display = 'block';
            if (inputField) inputField.value = src;
        }
        modal.classList.add('show');
        if (typeof lucide !== 'undefined') lucide.createIcons();
    })
    .catch(() => {
        modal.classList.add('show');
    });
}

function closeCameraConfigModal() {
    const modal = document.getElementById('camera-config-modal');
    if (modal) modal.classList.remove('show');
}

function toggleCamInputType() {
    const rbWebcam = document.getElementById('cam-type-webcam');
    const isWebcam = rbWebcam ? rbWebcam.checked : false;
    const inputGroup = document.getElementById('rtsp-input-group');
    if (inputGroup) {
        inputGroup.style.display = isWebcam ? 'none' : 'block';
    }
}

function saveCameraSourceConfig() {
    const rbWebcam = document.getElementById('cam-type-webcam');
    const isWebcam = rbWebcam ? rbWebcam.checked : false;
    const rtspUrl = document.getElementById('camera-source-input').value.trim();
    const targetSource = isWebcam ? '0' : rtspUrl;

    if (!isWebcam && !rtspUrl) {
        Swal.fire({
            icon: 'warning',
            title: 'Thiếu đường dẫn RTSP',
            text: 'Vui lòng nhập URL của camera ngoài cổng hoặc điện thoại!',
            background: '#121826',
            color: '#fff'
        });
        return;
    }

    Swal.fire({
        title: 'Đang chuyển nguồn Camera...',
        text: 'Vui lòng chờ OpenCV kết nối tới luồng video mới',
        allowOutsideClick: false,
        background: '#121826',
        color: '#fff',
        didOpen: () => {
            Swal.showLoading();
        }
    });

    fetch('/api/camera/source', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ camera_src: targetSource })
    })
    .then(r => r.json())
    .then(data => {
        closeCameraConfigModal();
        Swal.fire({
            icon: 'success',
            title: 'Đã Đổi Nguồn Camera!',
            text: data.message,
            timer: 2000,
            showConfirmButton: false,
            background: '#121826',
            color: '#fff'
        });
    })
    .catch(err => {
        Swal.fire({
            icon: 'error',
            title: 'Lỗi',
            text: err.message,
            background: '#121826',
            color: '#fff'
        });
    });
}

// =============================================================================
// 15. CHUYỂN ĐỔI CHẾ ĐỘ CAMERA: CHỈ GIÁM SÁT CCTV vs QUÉT MỞ CỬA 2FA
// =============================================================================

function toggleCameraMode() {
    fetch('/api/camera/mode', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
    })
    .then(r => r.json())
    .then(data => {
        updateCameraModeUI(data.door_trigger_enabled);
        Swal.fire({
            toast: true,
            position: 'top-end',
            icon: data.door_trigger_enabled ? 'info' : 'success',
            title: data.message,
            timer: 2000,
            showConfirmButton: false,
            background: '#121826',
            color: '#fff'
        });
    })
    .catch(err => {
        console.error('Lỗi chuyển chế độ camera:', err);
    });
}

function updateCameraModeUI(enabled) {
    const btn = document.getElementById('btn-toggle-camera-mode');
    const txt = document.getElementById('camera-mode-text');
    const icon = document.getElementById('camera-mode-icon');
    const liveTag = document.getElementById('camera-live-mode-tag');

    if (btn && txt) {
        if (enabled) {
            btn.className = 'btn-scan-mode-toggle active-gate';
            txt.innerText = 'Đang Quét Mở Cửa (2FA)';
            if (icon) icon.setAttribute('data-lucide', 'scan-face');
            if (liveTag) {
                liveTag.innerText = 'CỬA RA VÀO • QUÉT 2FA MỞ CỬA';
                liveTag.className = 'hud-live-indicator-pill gate-active';
            }
        } else {
            btn.className = 'btn-scan-mode-toggle cctv-only';
            txt.innerText = 'Chỉ Giám Sát CCTV';
            if (icon) icon.setAttribute('data-lucide', 'eye');
            if (liveTag) {
                liveTag.innerText = 'CHỦ TRỌ • CHỈ GIÁM SÁT CCTV';
                liveTag.className = 'hud-live-indicator-pill cctv-mode';
            }
        }
        if (typeof lucide !== 'undefined') lucide.createIcons();
    }
}

// Khởi tạo trạng thái ban đầu của chế độ camera
window.addEventListener('DOMContentLoaded', () => {
    fetch('/api/camera/mode')
    .then(r => r.json())
    .then(data => {
        updateCameraModeUI(data.door_trigger_enabled);
    })
    .catch(() => {});
});

// =============================================================================
// 16. WEBCAM ĐIỆN THOẠI / TRÌNH DUYỆT + HIỂN THỊ TRỰC TIẾP & FALLBACK DI ĐỘNG
// =============================================================================

let g_browser_cam_stream = null;
let g_browser_cam_running = false;
let g_browser_cam_canvas = null;
let g_browser_cam_facing = 'user';
let g_mjpeg_fallback_active = false;
let g_last_overlay = null;

// Tự động chuyển sang ảnh JPEG polling nếu điện thoại / proxy không hiển thị được MJPEG
function initVideoFeedFallback() {
    const imgs = document.querySelectorAll('img[data-stream="mjpeg"]');
    if (!imgs.length) return;

    imgs.forEach((img) => {
        let loadedOnce = false;
        img.addEventListener('load', () => {
            loadedOnce = true;
        });
        img.addEventListener('error', () => {
            if (!g_browser_cam_running) startSnapshotPolling();
        });
        setTimeout(() => {
            if (!loadedOnce && !g_browser_cam_running && img.naturalWidth === 0) {
                startSnapshotPolling();
            }
        }, 2500);
    });
}

function startSnapshotPolling() {
    if (g_mjpeg_fallback_active) return;
    g_mjpeg_fallback_active = true;
    console.log('[Camera] Kích hoạt chế độ ảnh tương thích di động (/api/video_frame.jpg)');

    const imgs = document.querySelectorAll('img[data-stream="mjpeg"]');
    imgs.forEach((img) => {
        let active = true;
        const scheduleNext = () => {
            if (!active || g_browser_cam_running) {
                setTimeout(scheduleNext, 350);
                return;
            }
            const loader = new Image();
            loader.onload = () => {
                img.src = loader.src;
                setTimeout(scheduleNext, 140);
            };
            loader.onerror = () => {
                setTimeout(scheduleNext, 500);
            };
            loader.src = '/api/video_frame.jpg?t=' + Date.now();
        };
        scheduleNext();
    });
}

function restartCameraStream() {
    if (g_browser_cam_running) {
        stopBrowserCamera(true);
        startBrowserCamera();
        return;
    }
    const imgs = document.querySelectorAll('img[data-stream="mjpeg"]');
    imgs.forEach((img) => {
        img.src = (g_mjpeg_fallback_active ? '/api/video_frame.jpg?t=' : '/video_feed?t=') + Date.now();
    });
}

function toggleFullscreenVideo() {
    const el = document.querySelector('.video-monitor-wrapper') || document.querySelector('.kiosk-video-container');
    if (!el) return;
    if (!document.fullscreenElement && el.requestFullscreen) {
        el.requestFullscreen().catch(() => {});
    } else if (document.exitFullscreen) {
        document.exitFullscreen().catch(() => {});
    }
}

function triggerSnapshot() {
    window.open('/api/video_frame.jpg?t=' + Date.now(), '_blank');
}

function toggleBrowserCamera() {
    if (g_browser_cam_stream) {
        stopBrowserCamera();
    } else {
        startBrowserCamera();
    }
}

async function flipBrowserCamera() {
    g_browser_cam_facing = (g_browser_cam_facing === 'user') ? 'environment' : 'user';
    if (g_browser_cam_stream) {
        stopBrowserCamera(true);
        await startBrowserCamera();
    }
}

function attachStreamToLocalVideos(stream) {
    const videos = document.querySelectorAll('video.local-webcam-video');
    const canvases = document.querySelectorAll('canvas.local-ai-canvas');
    const mjpegImgs = document.querySelectorAll('img[data-stream="mjpeg"]');
    const mirror = (g_browser_cam_facing === 'user');

    mjpegImgs.forEach((img) => {
        img.style.display = stream ? 'none' : '';
    });

    videos.forEach((vid) => {
        vid.setAttribute('playsinline', '');
        vid.setAttribute('webkit-playsinline', '');
        vid.muted = true;
        vid.autoplay = true;
        if (stream) {
            vid.srcObject = stream;
            vid.style.display = 'block';
            vid.classList.toggle('mirrored', mirror);
            const p = vid.play();
            if (p && typeof p.catch === 'function') p.catch(() => {});
        } else {
            vid.srcObject = null;
            vid.style.display = 'none';
        }
    });

    canvases.forEach((cvs) => {
        cvs.style.display = stream ? 'block' : 'none';
        if (!stream) {
            const cctx = cvs.getContext('2d');
            if (cctx) cctx.clearRect(0, 0, cvs.width, cvs.height);
        }
    });
}

function drawOverlayOnCanvases(overlay) {
    if (!overlay) return;
    g_last_overlay = overlay;
    const mirror = (g_browser_cam_facing === 'user');
    const canvases = document.querySelectorAll('canvas.local-ai-canvas');

    canvases.forEach((cvs) => {
        const parent = cvs.parentElement;
        if (!parent || parent.offsetParent === null) return;
        const cw = parent.clientWidth || 640;
        const ch = parent.clientHeight || 480;
        if (cvs.width !== cw || cvs.height !== ch) {
            cvs.width = cw;
            cvs.height = ch;
        }
        const ctx = cvs.getContext('2d');
        if (!ctx) return;
        ctx.clearRect(0, 0, cw, ch);

        const srcW = overlay.width || 640;
        const srcH = overlay.height || 480;
        // Quy đổi tọa độ từ frame gốc (srcW x srcH) sang khung hiển thị object-fit: cover (cw x ch)
        const scale = Math.max(cw / srcW, ch / srcH);
        const offsetX = (cw - srcW * scale) / 2;
        const offsetY = (ch - srcH * scale) / 2;

        if (overlay.is_paused) {
            ctx.fillStyle = 'rgba(15, 23, 42, 0.78)';
            ctx.fillRect(0, 0, cw, 54);
            ctx.fillStyle = '#38bdf8';
            ctx.font = 'bold 14px "Plus Jakarta Sans", sans-serif';
            ctx.fillText(`ĐÃ NHẬN DIỆN: ${overlay.paused_name || ''}`, 14, 24);
            ctx.fillStyle = '#e2e8f0';
            ctx.font = '12px "Plus Jakarta Sans", sans-serif';
            ctx.fillText('Vui lòng xác thực vân tay để mở cửa...', 14, 44);
            return;
        }

        if (overlay.is_enrolling && overlay.enroll_hud) {
            const eh = overlay.enroll_hud;
            ctx.fillStyle = 'rgba(15, 23, 42, 0.8)';
            ctx.fillRect(12, 12, cw - 24, 52);
            ctx.fillStyle = '#38bdf8';
            ctx.font = 'bold 13px "Plus Jakarta Sans", sans-serif';
            ctx.fillText(`Face ID: ${eh.samples_captured}/${eh.total_samples} — ${eh.instruction || ''}`, 22, 34);
            if (eh.warning_msg) {
                ctx.fillStyle = '#f87171';
                ctx.font = '12px "Plus Jakarta Sans", sans-serif';
                ctx.fillText(eh.warning_msg, 22, 54);
            }
        }

        const faces = overlay.faces || [];
        faces.forEach((f) => {
            if (!f.bbox || f.bbox.length < 4) return;
            let [x1, y1, x2, y2] = f.bbox;
            if (mirror) {
                const nx1 = srcW - x2;
                const nx2 = srcW - x1;
                x1 = nx1;
                x2 = nx2;
            }
            const dx = x1 * scale + offsetX;
            const dy = y1 * scale + offsetY;
            const dw = (x2 - x1) * scale;
            const dh = (y2 - y1) * scale;
            const known = f.label && f.label !== 'Unknown';
            const color = known ? '#4ade80' : '#f87171';

            ctx.strokeStyle = color;
            ctx.lineWidth = 2.5;
            ctx.strokeRect(dx, dy, dw, dh);

            const text = known ? `${f.label} ${Math.round((f.score || 0) * 100)}%` : 'Người lạ';
            ctx.font = 'bold 12px "Plus Jakarta Sans", sans-serif';
            const tw = ctx.measureText(text).width + 12;
            const tagY = Math.max(0, dy - 22);
            ctx.fillStyle = color;
            ctx.fillRect(dx, tagY, tw, 20);
            ctx.fillStyle = '#090d16';
            ctx.fillText(text, dx + 6, tagY + 14);
        });
    });
}

async function startBrowserCamera() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        alert('Trình duyệt trên điện thoại cần mở bằng HTTPS (ví dụ link .onrender.com) mới bật được Camera.');
        return;
    }

    try {
        g_browser_cam_stream = await navigator.mediaDevices.getUserMedia({
            video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: g_browser_cam_facing },
            audio: false
        });

        g_browser_cam_running = true;
        attachStreamToLocalVideos(g_browser_cam_stream);

        if (!g_browser_cam_canvas) {
            g_browser_cam_canvas = document.createElement('canvas');
            g_browser_cam_canvas.width = 640;
            g_browser_cam_canvas.height = 480;
        }
        const ctx = g_browser_cam_canvas.getContext('2d');
        if (socket && socket.connected) socket.emit('browser_camera_state', { enabled: true });

        updateBrowserCamButton(true);

        // Gửi frame tuần tự (chờ server trả lời mới gửi tiếp -> không nghẽn mạng 4G)
        const pumpFrame = () => {
            if (!g_browser_cam_running || !g_browser_cam_stream) return;

            const activeVid = Array.from(document.querySelectorAll('video.local-webcam-video'))
                .find((v) => v.videoWidth > 0 && v.videoHeight > 0);

            if (!activeVid) {
                setTimeout(pumpFrame, 150);
                return;
            }

            const vw = activeVid.videoWidth;
            const vh = activeVid.videoHeight;
            if (g_browser_cam_canvas.width !== vw || g_browser_cam_canvas.height !== vh) {
                g_browser_cam_canvas.width = vw;
                g_browser_cam_canvas.height = vh;
            }
            ctx.drawImage(activeVid, 0, 0, vw, vh);

            g_browser_cam_canvas.toBlob((blob) => {
                if (!blob || !g_browser_cam_running) {
                    setTimeout(pumpFrame, 200);
                    return;
                }
                fetch('/api/browser_frame', {
                    method: 'POST',
                    headers: { 'Content-Type': 'image/jpeg' },
                    body: blob
                })
                .then((r) => r.json())
                .then((res) => {
                    if (res && res.overlay) drawOverlayOnCanvases(res.overlay);
                })
                .catch(() => {})
                .finally(() => {
                    if (g_browser_cam_running) setTimeout(pumpFrame, 160);
                });
            }, 'image/jpeg', 0.65);
        };
        setTimeout(pumpFrame, 250);
    } catch (err) {
        console.error('Không thể bật Webcam điện thoại/trình duyệt:', err);
        alert('Không thể mở Camera: Vui lòng cấp quyền Camera cho trình duyệt (' + (err.message || err) + ')');
    }
}

function stopBrowserCamera(keepBrowserMode = false) {
    g_browser_cam_running = false;

    if (g_browser_cam_stream) {
        g_browser_cam_stream.getTracks().forEach(t => t.stop());
        g_browser_cam_stream = null;
    }
    attachStreamToLocalVideos(null);

    if (!keepBrowserMode && socket && socket.connected) {
        socket.emit('browser_camera_state', { enabled: false });
    }
    updateBrowserCamButton(false);
}

function updateBrowserCamButton(active) {
    const btn = document.getElementById('btn-browser-cam-toggle');
    const lbl = document.getElementById('browser-cam-label');
    const flipBtn = document.getElementById('btn-flip-cam');
    if (flipBtn) {
        flipBtn.style.display = active ? 'inline-flex' : 'none';
    }
    if (!btn || !lbl) return;
    if (active) {
        lbl.innerText = 'Tắt Webcam';
        btn.style.background = 'rgba(239, 68, 68, 0.2)';
        btn.style.borderColor = 'rgba(239, 68, 68, 0.45)';
        btn.style.color = '#f87171';
    } else {
        lbl.innerText = 'Bật Webcam';
        btn.style.background = '';
        btn.style.borderColor = '';
        btn.style.color = '';
    }
}

window.addEventListener('DOMContentLoaded', () => {
    initVideoFeedFallback();
});
