/* Dashboard nhận hình từ USB camera gắn với Raspberry Pi qua /stream.mjpg. */
(() => {
  const $ = (id) => document.getElementById(id);
  const el = {
    video: $("video"), overlay: $("overlay"), videoEmpty: $("videoEmpty"),
    videoBadge: $("videoBadge"), videoDir: $("videoDir"),
    alarmBanner: $("alarmBanner"), alarmText: $("alarmText"),
    connPill: $("connPill"), connText: $("connText"),
    camPill: $("camPill"), camText: $("camText"),
    statusBig: $("statusBig"), statusSub: $("statusSub"),
    timerText: $("timerText"), timerFill: $("timerFill"),
    warnBox: $("warnBox"), warnMsg: $("warnMsg"), headDot: $("headDot"),
    mDirection: $("mDirection"), mYaw: $("mYaw"), mPitch: $("mPitch"),
    mRoll: $("mRoll"), mConf: $("mConf"),
    bYaw: $("bYaw"), bPitch: $("bPitch"), bRoll: $("bRoll"),
    log: $("log"), clearLog: $("clearLog"),
  };

  const DIR_TEXT = {
    FORWARD: "Nhìn thẳng", LEFT: "Quay trái", RIGHT: "Quay phải",
    UP: "Ngẩng lên", DOWN: "Cúi xuống", NO_FACE: "Không thấy mặt",
  };
  const STATUS_SUB = {
    NORMAL: "Tài xế tập trung",
    WARNING: "Có dấu hiệu mất tập trung",
    NO_SIGNAL: "Chưa nhận được dữ liệu từ AI",
  };
  const RANGE = { yaw: 60, pitch: 40, roll: 40 };
  const DIR_POS = { FORWARD: [0, 0], LEFT: [-0.6, 0], RIGHT: [0.6, 0], UP: [0, 0.6], DOWN: [0, -0.6] };
  let retry = 0;
  let prevStatus = null;
  let prevDir = null;
  let lastDet = null;
  let warnAfter = 2;

  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const fmt = (v) => (v == null ? "—" : `${Number(v).toFixed(1)}°`);

  function addLog(text, kind = "info") {
    const li = document.createElement("li");
    li.className = kind;
    const t = document.createElement("time");
    t.textContent = new Date().toLocaleTimeString("vi-VN");
    const s = document.createElement("span");
    s.textContent = text;
    li.append(t, s);
    el.log.prepend(li);
    while (el.log.children.length > 100) el.log.lastChild.remove();
  }

  function setBar(node, value, range) {
    const pct = clamp(value / range, -1, 1) * 50;
    if (pct >= 0) { node.style.left = "50%"; node.style.width = `${pct}%`; }
    else { node.style.left = `${50 + pct}%`; node.style.width = `${-pct}%`; }
  }

  function drawBox() {
    const rect = el.video.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    el.overlay.width = Math.round(rect.width * dpr);
    el.overlay.height = Math.round(rect.height * dpr);
    const ctx = el.overlay.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, rect.width, rect.height);
    if (!lastDet || !lastDet.bbox) return;
    const iw = el.video.naturalWidth, ih = el.video.naturalHeight;
    if (!iw || !ih) return;
    const scale = Math.min(rect.width / iw, rect.height / ih);
    const dw = iw * scale, dh = ih * scale;
    const ox = (rect.width - dw) / 2, oy = (rect.height - dh) / 2;
    const [x1, y1, x2, y2] = lastDet.bbox;
    const bx = ox + x1 * dw, by = oy + y1 * dh;
    const bw = (x2 - x1) * dw, bh = (y2 - y1) * dh;
    const color = lastDet.warning ? "#ef4444" : "#22c55e";
    ctx.lineWidth = 3;
    ctx.strokeStyle = color;
    ctx.strokeRect(bx, by, bw, bh);
    const label = `${lastDet.label || lastDet.direction} ${Math.round((lastDet.confidence || 0) * 100)}%`;
    ctx.font = "600 14px Segoe UI, sans-serif";
    const ty = by - 24 < 0 ? by + 2 : by - 24;
    ctx.fillStyle = color;
    ctx.fillRect(bx - 1.5, ty, ctx.measureText(label).width + 12, 22);
    ctx.fillStyle = "#fff";
    ctx.fillText(label, bx + 4, ty + 16);
  }

  function render(msg) {
    if (!msg || msg.type !== "state") return;
    const hp = msg.head_pose || {};
    const status = msg.driver_status || "NO_SIGNAL";
    const warning = msg.warning || {};
    const threshold = warning.threshold || warnAfter;
    const dir = hp.direction || "--";

    document.body.dataset.status = status;
    el.mDirection.textContent = dir === "NO_FACE" ? "" : dir;
    el.mDirection.title = dir === "NO_FACE" ? "" : (DIR_TEXT[dir] || "");
    el.mYaw.textContent = fmt(hp.yaw);
    el.mPitch.textContent = fmt(hp.pitch);
    el.mRoll.textContent = fmt(hp.roll);
    el.mConf.textContent = msg.face_detected ? `${Math.round((hp.confidence ?? 0) * 100)}%` : "—";
    setBar(el.bYaw, hp.yaw ?? 0, RANGE.yaw);
    setBar(el.bPitch, hp.pitch ?? 0, RANGE.pitch);
    setBar(el.bRoll, hp.roll ?? 0, RANGE.roll);

    let fx, fy;
    if (hp.yaw != null && hp.pitch != null) {
      fx = clamp(hp.yaw / RANGE.yaw, -1, 1);
      fy = clamp(hp.pitch / RANGE.pitch, -1, 1);
    } else {
      [fx, fy] = DIR_POS[dir] || [0, 0];
    }
    el.headDot.style.transform = `translate(${fx * 100}px, ${-fy * 100}px) rotate(${hp.roll ?? 0}deg)`;
    el.headDot.style.opacity = msg.face_detected ? 1 : 0.35;

    const detection = msg.detection || {};
    lastDet = detection.bbox ? {
      bbox: detection.bbox, label: detection.label, direction: dir,
      confidence: hp.confidence, warning: status === "WARNING",
    } : null;
    drawBox();

    // Các mã trạng thái vẫn được backend dùng, nhưng không hiện NO_SIGNAL/NO_FACE lên giao diện.
    el.statusBig.textContent = status === "NO_SIGNAL" ? "" : status;
    el.statusSub.textContent = status === "NO_SIGNAL"
      ? ""
      : (status === "WARNING" && warning.message) || STATUS_SUB[status] || "";
    el.videoBadge.textContent = status === "NO_SIGNAL" ? "" : status;
    el.videoBadge.style.color = status === "WARNING" ? "#fca5a5" : status === "NORMAL" ? "#86efac" : "#cbd5e1";
    el.videoDir.textContent = dir === "NO_FACE" ? "" : (DIR_TEXT[dir] ? `${dir} · ${DIR_TEXT[dir]}` : dir);

    const duration = warning.off_duration || 0;
    el.timerText.textContent = `${duration.toFixed(1)} / ${threshold.toFixed(1)} s`;
    el.timerFill.style.width = `${clamp(duration / threshold, 0, 1) * 100}%`;
    el.timerFill.classList.toggle("hot", status === "WARNING");
    const active = !!warning.active;
    el.alarmBanner.hidden = !active;
    el.alarmText.textContent = active ? `CẢNH BÁO: ${warning.message || "mất tập trung"}` : "";
    el.warnBox.classList.toggle("active", active);
    el.warnMsg.textContent = active ? warning.message || "Mất tập trung" : "Không có cảnh báo";

    if (status !== prevStatus) {
      if (status === "WARNING") addLog(`WARNING — ${warning.message || "mất tập trung"}`, "warn");
      else if (status === "NORMAL" && prevStatus === "WARNING") addLog("Trở lại NORMAL — tài xế nhìn thẳng", "ok");
      else if (status === "NO_SIGNAL" && prevStatus !== null) addLog("Mất tín hiệu từ AI", "warn");
      else if (status === "NORMAL" && (prevStatus === null || prevStatus === "NO_SIGNAL")) addLog("Bắt đầu nhận dữ liệu từ AI", "info");
      prevStatus = status;
    }
    if (dir !== prevDir && status !== "NO_SIGNAL") {
      if (prevDir !== null && dir !== "NO_FACE") addLog(`Hướng đầu: ${DIR_TEXT[dir] || dir}`, "info");
      prevDir = dir;
    }
  }

  function connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const socket = new WebSocket(`${proto}://${location.host}/ws`);
    socket.onopen = () => {
      retry = 0;
      el.connPill.className = "pill ok";
      el.connText.textContent = "Đã kết nối";
      addLog("WebSocket đã kết nối", "ok");
    };
    socket.onmessage = (event) => {
      try { render(JSON.parse(event.data)); }
      catch (error) { console.error("Dữ liệu trạng thái không hợp lệ:", error); }
    };
    socket.onclose = () => {
      el.connPill.className = "pill bad";
      el.connText.textContent = "Mất kết nối — đang thử lại…";
      document.body.dataset.status = "NO_SIGNAL";
      el.statusBig.textContent = "";
      el.statusSub.textContent = "";
      el.videoBadge.textContent = "";
      el.videoDir.textContent = "";
      el.alarmBanner.hidden = true;
      prevStatus = "NO_SIGNAL";
      setTimeout(connect, Math.min(1000 * 2 ** retry++, 8000));
    };
    socket.onerror = () => socket.close();
  }

  async function updateCameraStatus() {
    try {
      const response = await fetch("/api/health", { cache: "no-store" });
      const health = await response.json();
      const online = health.camera_online === true;
      el.camPill.className = `pill ${online ? "ok" : "bad"}`;
      el.camText.textContent = online ? "USB camera trên Raspberry Pi" : "Không nhận được USB camera từ Pi";
      el.videoEmpty.textContent = online
        ? "Đang tải hình từ USB camera trên Raspberry Pi…"
        : "Chưa có hình. Kiểm tra camera USB, /dev/video0 và quyền truy cập trên Raspberry Pi.";
      el.videoEmpty.hidden = online && el.video.complete && el.video.naturalWidth > 0;
    } catch (_) {
      el.camPill.className = "pill bad";
      el.camText.textContent = "Không kết nối được Raspberry Pi";
      el.videoEmpty.textContent = "Không kết nối được máy chủ camera.";
      el.videoEmpty.hidden = false;
    }
  }

  el.video.addEventListener("load", () => {
    el.videoEmpty.hidden = true;
    drawBox();
  });
  el.clearLog.addEventListener("click", () => { el.log.innerHTML = ""; });
  window.addEventListener("resize", drawBox);

  fetch("/api/config", { cache: "no-store" })
    .then((response) => response.json())
    .then((config) => { warnAfter = config.warn_after || warnAfter; })
    .catch(() => {});
  connect();
  updateCameraStatus();
  setInterval(updateCameraStatus, 2000);
})();
