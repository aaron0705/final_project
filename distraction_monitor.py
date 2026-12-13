"""Theo dõi mất tập trung trong tiến trình riêng, không chặn luồng camera/AI."""
import json
import multiprocessing as mp
import queue
import time
import urllib.request
from collections import Counter, deque
from typing import Optional

from notificatiion import play_mp3_for_duration, load_config, stop_warning


STRAIGHT = {"straight", "forward", "front"}
TO_DASHBOARD = {"left": "LEFT", "right": "RIGHT", "up": "UP", "down": "DOWN"}

SPEAKER_CONFIG = load_config()


class Window:
    """Cửa sổ nhãn tối đa 3 giây; nhãn không có/mất mặt tính là không thẳng."""

    def __init__(self, window_s: float = 3.0, fps: float = 10.0, threshold: float = 0.8) -> None:
        self.size = max(1, int(round(window_s * fps)))
        self.labels: deque[str] = deque(maxlen=self.size)
        self.threshold = threshold


    def push(self, label: Optional[str]) -> None:
        normalized = (label or "no_face").strip().lower() or "no_face"
        self.labels.append(normalized)

    def evaluate(self) -> tuple[bool, float, Optional[str]]:
        """Trả về (mất tập trung, tỉ lệ không thẳng, nhãn không thẳng phổ biến nhất)."""
        if len(self.labels) < self.size:
            return False, 0.0, None

        bad = [label for label in self.labels if label not in STRAIGHT]
        ratio = len(bad) / len(self.labels)
        top = Counter(bad).most_common(1)[0][0] if bad else None
        return ratio > self.threshold, ratio, top


def _send(url: str, distracted: bool, top: Optional[str]) -> None:
    """Gửi trạng thái từ tiến trình con; timeout để không ảnh hưởng vòng AI."""
    direction = "FORWARD" if not distracted else TO_DASHBOARD.get(top or "", "NO_FACE")
    payload = {
        "direction": direction,
        "confidence": 1.0,
        "face_detected": direction != "NO_FACE",
        # Backend dùng cờ này để hiện cảnh báo ngay theo luật cửa sổ 3 giây.
        "distraction_active": distracted,
    }
    try:
        request = urllib.request.Request(
            f"{url}/api/pose",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=2):
            pass
    except Exception as exc:
        print("Gửi trạng thái mất tập trung lên dashboard lỗi:", exc, flush=True)


def _worker(q, flag, url, window_s: float, fps: float, threshold: float,
            check_every: float) -> None:
    """Tiến trình con: cập nhật cửa sổ và kiểm tra định kỳ."""
    window = Window(window_s, fps, threshold)
    state = False
    last_sent = 0.0
    next_check = time.monotonic()

    while True:
        timeout = max(0.0, next_check - time.monotonic())
        try:
            label = q.get(timeout=timeout)
            if label == "__stop__":
                stop_warning()
                return
            window.push(label)
        except queue.Empty:
            pass

        if time.monotonic() < next_check:
            continue
        next_check = time.monotonic() + check_every

        # Chưa đủ dữ liệu 3 giây thì chưa báo NORMAL hay WARNING.
        if len(window.labels) < window.size:
            continue

        distracted, ratio, top = window.evaluate()
        if distracted != state:
            state = distracted
            flag.value = int(state)
            if state:
                print(f"MẤT TẬP TRUNG ({ratio:.0%} nhãn không phải straight)", flush=True)
                try:
                    play_mp3_for_duration(SPEAKER_CONFIG['mp3_path'], SPEAKER_CONFIG['warning_duration'])
                except Exception as exc:
                    print("Không thể phát âm thanh cảnh báo:", exc, flush=True)

            else:
                print("Đã tập trung trở lại", flush=True)
                try:
                    stop_warning()
                except Exception as exc:
                    print("Không thể dừng âm thanh cảnh báo:", exc, flush=True)
            if url:
                _send(url, state, top)
            last_sent = time.monotonic()
        elif url and time.monotonic() - last_sent > 0.5:
            # Heartbeat giữ trạng thái AI online trên dashboard.
            _send(url, state, top)
            last_sent = time.monotonic()


class DistractionMonitor:
    """API không chờ để đẩy nhãn sang tiến trình monitor dùng multiprocessing spawn."""

    def __init__(self, dashboard_url: Optional[str] = "http://127.0.0.1:8000",
                 window_s: float = 3.0, fps: float = 10.0, threshold: float = 0.8,
                 check_every: float = 0.2) -> None:
        context = mp.get_context("spawn")
        self._queue = context.Queue(maxsize=1000)
        self._flag = context.Value("i", 0)
        normalized_url = dashboard_url.rstrip("/") if dashboard_url else None
        self._process = context.Process(
            target=_worker,
            name="distraction-monitor",
            daemon=True,
            args=(self._queue, self._flag, normalized_url, window_s, fps, threshold, check_every),
        )
        # Giữ tên thuộc tính cũ để tương thích với test_distraction.py hiện có.
        self._q = self._queue
        self._proc = self._process
        self._started = False

    @property
    def distracted(self) -> bool:
        return bool(self._flag.value)

    def start(self) -> "DistractionMonitor":
        if self._started:
            if self._process.is_alive():
                return self
            raise RuntimeError("DistractionMonitor đã dừng và không thể khởi động lại")
        self._process.start()
        self._started = True
        return self

    def push(self, label: Optional[str]) -> None:
        """Không chờ tiến trình con; nếu queue đầy thì bỏ nhãn hiện tại."""
        try:
            self._queue.put_nowait(label)
        except queue.Full:
            pass

    def stop(self) -> None:
        if not self._process.is_alive():
            return
        try:
            self._queue.put_nowait("__stop__")
        except queue.Full:
            pass
        self._process.join(timeout=2)
        if self._process.is_alive():
            self._process.terminate()
            self._process.join(timeout=1)
