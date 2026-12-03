"""Dashboard giám sát tài xế - backend FastAPI + WebSocket.

Luồng dữ liệu thật:
  USB camera -> OpenCV/ONNX -> DistractionMonitor -> /api/pose -> /ws -> dashboard

Chạy từ thư mục gốc: python3 -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
"""
import asyncio
import json
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

import cv2
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from config import CONFIG
from .alert import MESSAGES, NO_FACE, AlertEngine, classify_direction
from distraction_monitor import DistractionMonitor

from model.yolo import YoloOnnx
from model.efficientNet import EfficientNet

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
ONNX_DIR = BASE_DIR / "model" / "onnx"

WARN_AFTER = float(CONFIG["warn_after"])
AI_TIMEOUT = float(CONFIG["ai_timeout"])
CAMERA_DEVICE = str(CONFIG["camera_device"])
CAMERA_WIDTH = int(CONFIG["camera_width"])
CAMERA_HEIGHT = int(CONFIG["camera_height"])
CAMERA_FPS = float(CONFIG["fps"])
DISTRACTION_WINDOW_S = float(CONFIG["DISTRACTION_WINDOW_S"])
DISTRACTION_THRESHOLD = float(CONFIG["distraction_threshold"])

VALID_DIRECTIONS = {"FORWARD", "LEFT", "RIGHT", "UP", "DOWN", "NO_FACE"}

CLASS_NAMES = [
    "back",
    "down",
    "left",
    "right",
    "straight"
]

YOLO_INPUT_SIZE = (640, 640)
EFFICIENTNET_INPUT_SIZE = (224, 224)

YOLO_THRESHOLD = float(CONFIG["YOLO_THRESHOLD"])
EFFICIENTNET_THRESHOLD = float(CONFIG["EFFICIENTNET_THRESHOLD"])

yolo = YoloOnnx(
    model_path=str(ONNX_DIR / "yolo.onnx"),
    input_size=YOLO_INPUT_SIZE,
    score_threshold=YOLO_THRESHOLD
)

efficient_net = EfficientNet(
    model_path=str(ONNX_DIR / "lastest_efficientnet.onnx"),
    input_size=EFFICIENTNET_INPUT_SIZE,
    score_threshold=EFFICIENTNET_THRESHOLD,
    class_names=CLASS_NAMES,
    output_is_logits=True
)

def draw_result(image, bbox, label, score):
    x1, y1, x2, y2 = bbox

    cv2.rectangle(
        image,
        (x1, y1),
        (x2, y2),
        (0, 255, 0),
        2
    )

    cv2.putText(
        image,
        f"{label}: {score:.2f}",
        (x1, max(y1 - 10, 20)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (0, 255, 0),
        2
    )


class PoseIn(BaseModel):
    """Kết quả AI cho một khung hình.

    Object Detection: chỉ cần `direction` + `confidence` (+ `bbox`).
    Head pose: gửi `yaw/pitch/roll`, `direction` có thể bỏ trống để backend tự phân loại.
    """
    yaw: Optional[float] = None
    pitch: Optional[float] = None
    roll: Optional[float] = None
    direction: Optional[str] = Field(None, description="FORWARD|LEFT|RIGHT|UP|DOWN|NO_FACE; bỏ trống thì tự tính từ yaw/pitch")
    confidence: float = Field(1.0, ge=0.0, le=1.0)
    face_detected: bool = True
    label: Optional[str] = Field(None, description="tên lớp gốc của mô hình detection, để hiển thị")
    bbox: Optional[list[float]] = Field(None, min_length=4, max_length=4,
                                        description="[x1, y1, x2, y2] chuẩn hoá 0..1 theo kích thước khung hình")
    timestamp: Optional[float] = None
    # Kết quả cuối của DistractionMonitor (đã xét cửa sổ 3 giây).
    distraction_active: Optional[bool] = None

    @field_validator("direction")
    @classmethod
    def _check_direction(cls, v):
        if v is None:
            return v
        v = v.upper()
        if v not in VALID_DIRECTIONS:
            raise ValueError(f"direction phải thuộc {sorted(VALID_DIRECTIONS)}")
        return v


class Hub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()
        self.engine = AlertEngine(warn_after=WARN_AFTER)
        self.last_ai = 0.0                       # lần gần nhất AI gửi dữ liệu (monotonic)
        self.last_message: dict = self._empty_message()
        # Khung hình được camera USB gắn trực tiếp với máy chạy backend (Pi) đọc.
        self.frame: Optional[bytes] = None
        self.frame_seq = 0
        self.frame_time = 0.0

    def set_frame(self, jpeg: bytes) -> None:
        self.frame = jpeg
        self.frame_seq += 1
        self.frame_time = time.monotonic()

    def camera_online(self) -> bool:
        return self.frame is not None and time.monotonic() - self.frame_time < 3.0

    def ai_online(self) -> bool:
        return self.last_ai > 0 and time.monotonic() - self.last_ai < AI_TIMEOUT

    def _empty_message(self) -> dict:
        return {
            "type": "state",
            "timestamp": time.time(),
            "ai_online": False,
            "head_pose": {"direction": NO_FACE, "yaw": None, "pitch": None, "roll": None, "confidence": 0.0},
            "detection": {"label": None, "bbox": None},
            "face_detected": False,
            "driver_status": "NO_SIGNAL",
            "warning": {"active": False, "code": None, "message": "", "off_duration": 0.0, "threshold": WARN_AFTER},
        }

    def process(self, pose: PoseIn) -> dict:
        now = time.monotonic()
        self.last_ai = now
        if not pose.face_detected:
            direction = NO_FACE
        elif pose.direction:
            direction = pose.direction
        elif pose.yaw is not None and pose.pitch is not None:
            direction = classify_direction(pose.yaw, pose.pitch)
        else:
            direction = NO_FACE      # không có hướng cũng không có góc -> coi như không thấy mặt
        has_face = direction != NO_FACE
        if pose.distraction_active is None:
            warning = self.engine.update(direction, now, pose.confidence if has_face else 0.0)
        else:
            # Monitor đã áp dụng luật >80% trong 3 giây; tránh cộng thêm WARN_AFTER.
            self.engine.reset()
            warning = {
                "active": pose.distraction_active,
                "code": direction if pose.distraction_active else None,
                "message": MESSAGES.get(direction, "Tài xế mất tập trung") if pose.distraction_active else "",
                "off_duration": DISTRACTION_WINDOW_S if pose.distraction_active else 0.0,
                "threshold": DISTRACTION_WINDOW_S,
            }

        def r(v, n=1):
            return None if v is None else round(v, n)

        msg = {
            "type": "state",
            "timestamp": pose.timestamp or time.time(),
            "ai_online": True,
            "head_pose": {
                "direction": direction,
                "yaw": r(pose.yaw),        # None nếu mô hình không cho góc (Object Detection)
                "pitch": r(pose.pitch),
                "roll": r(pose.roll),
                "confidence": r(pose.confidence, 2),
            },
            "detection": {
                "label": pose.label,
                "bbox": [round(v, 4) for v in pose.bbox] if pose.bbox and has_face else None,
            },
            "face_detected": has_face,
            "driver_status": "WARNING" if warning["active"] else "NORMAL",
            "warning": warning,
        }
        self.last_message = msg
        return msg

    async def broadcast(self, msg: dict) -> None:
        if not self.clients:
            return
        text = json.dumps(msg)
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


hub = Hub()


class PiCamera:
    """Đọc camera USB trên chính Raspberry Pi, không dùng camera trình duyệt."""

    def __init__(self, monitor: DistractionMonitor) -> None:
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.monitor = monitor

    @staticmethod
    def _source():
        # CAMERA_DEVICE có thể là số (0) hoặc thiết bị V4L2 (/dev/video0).
        return int(CAMERA_DEVICE) if CAMERA_DEVICE.isdigit() else CAMERA_DEVICE

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._capture_loop, name="usb-camera", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def _capture_loop(self) -> None:
        delay = 1.0 / max(CAMERA_FPS, 1)
        while not self._stop.is_set():
            cap = None
            try:
                # Raspberry Pi/Linux: explicitly use V4L2 and honor CAMERA_DEVICE
                # (either an index such as "0" or a path such as "/dev/video0").
                cap = cv2.VideoCapture(self._source(), cv2.CAP_V4L2)
                if not cap.isOpened():
                    print(f"Cannot open camera: {CAMERA_DEVICE}")
                    self._stop.wait(2)
                    continue
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAMERA_WIDTH)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAMERA_HEIGHT)
                cap.set(cv2.CAP_PROP_FPS, CAMERA_FPS)
                while not self._stop.is_set():
                    started = time.monotonic()
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        break

                    original_height, original_width = frame.shape[:2]

                    yolo_result = yolo.predict(frame)

                    if yolo_result is None:
                        print("No driver detected")
                        self.monitor.push(None)

                    else:
                        print("YOLO RESULT:", yolo_result)
                        x, y, width, height = yolo_result["bbox"]

                        scale_x = original_width / YOLO_INPUT_SIZE[1]
                        scale_y = original_height / YOLO_INPUT_SIZE[0]

                        x1 = max(
                            0,
                            int((x - width / 2) * scale_x)
                        )

                        y1 = max(
                            0,
                            int((y - height / 2) * scale_y)
                        )

                        x2 = min(
                            original_width,
                            int((x + width / 2) * scale_x)
                        )

                        y2 = min(
                            original_height,
                            int((y + height / 2) * scale_y)
                        )

                        if x2 > x1 and y2 > y1:
                            driver_image = frame[y1:y2, x1:x2]

                            efficient_net_result = efficient_net.predict(
                                driver_image
                            )

                            label = (
                                efficient_net_result["class_name"]
                                if efficient_net_result["is_valid"]
                                else None
                            )
                            self.monitor.push(label)

                            score = efficient_net_result["score"]

                            draw_result(
                                frame,
                                (x1, y1, x2, y2),
                                label,
                                score
                            )

                            print(
                                f"Detected behavior: {label}, "
                                f"confidence: {score:.4f}"
                            )

                        else:
                            print("Invalid bounding box")
                            self.monitor.push(None)

                    encoded, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                    if encoded:
                        hub.set_frame(jpeg.tobytes())
                    self._stop.wait(max(0.0, delay - (time.monotonic() - started)))
            except Exception as exc:
                # Reopen after transient camera or V4L2 errors.
                print(f"Camera capture error: {exc}")
            finally:
                if cap is not None:
                    cap.release()
            self._stop.wait(1)


distraction_monitor = DistractionMonitor(
    dashboard_url=str(CONFIG["url"]),
    window_s=DISTRACTION_WINDOW_S,
    fps=CAMERA_FPS,
    threshold=DISTRACTION_THRESHOLD,
)
pi_camera = PiCamera(distraction_monitor)


async def watchdog_task() -> None:
    """Nếu AI ngừng gửi dữ liệu thì báo NO_SIGNAL (xử lý trường hợp kết nối bị gián đoạn)."""
    while True:
        await asyncio.sleep(0.5)
        if hub.last_message.get("driver_status") != "NO_SIGNAL" and not hub.ai_online():
            hub.engine.reset()
            hub.last_message = hub._empty_message()
            await hub.broadcast(hub.last_message)


@asynccontextmanager
async def lifespan(app: FastAPI):
    distraction_monitor.start()
    pi_camera.start()
    task = asyncio.create_task(watchdog_task())
    yield
    task.cancel()
    pi_camera.stop()
    distraction_monitor.stop()


app = FastAPI(title="Driver Monitoring Dashboard", lifespan=lifespan)


# ---------------------------------------------------------------- REST
@app.get("/api/health")
def health():
    return {"status": "ok", "clients": len(hub.clients), "camera_online": hub.camera_online(),
            "ai_online": hub.ai_online()}


@app.get("/api/config")
def config():
    return {"warn_after": WARN_AFTER}


@app.get("/api/state")
def state():
    return hub.last_message


@app.post("/api/pose")
async def ingest_pose(pose: PoseIn):
    """AI gửi kết quả cho một khung hình (HTTP)."""
    await hub.broadcast(hub.process(pose))
    return {"accepted": True}


# ---------------------------------------------------------------- WebSocket
@app.websocket("/ws")
async def ws_dashboard(ws: WebSocket):
    await ws.accept()
    hub.clients.add(ws)
    await ws.send_text(json.dumps(hub.last_message))
    try:
        while True:
            await ws.receive_text()     # giữ kết nối, bỏ qua tin nhắn từ trình duyệt
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(ws)


@app.websocket("/ws/ingest")
async def ws_ingest(ws: WebSocket):
    """AI gửi kết quả qua WebSocket (mỗi tin nhắn là một JSON PoseIn)."""
    await ws.accept()
    try:
        while True:
            raw = await ws.receive_text()
            try:
                pose = PoseIn(**json.loads(raw))
            except Exception as e:
                await ws.send_text(json.dumps({"error": str(e)}))
                continue
            await hub.broadcast(hub.process(pose))
    except WebSocketDisconnect:
        pass


@app.get("/api/frame.jpg")
def latest_frame():
    """Khung hình mới nhất từ USB camera gắn vào Pi."""
    if hub.frame is None:
        raise HTTPException(503, "Chưa nhận được hình từ USB camera trên Pi")
    return Response(hub.frame, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/stream.mjpg")
async def mjpeg_stream():
    """Luồng từ USB camera của Pi cho dashboard và AI."""
    boundary = "frame"

    async def gen():
        seq = -1
        while True:
            if hub.frame is not None and hub.frame_seq != seq:
                seq = hub.frame_seq
                jpg = hub.frame
                yield (f"--{boundary}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpg)}\r\n\r\n").encode() \
                    + jpg + b"\r\n"
            await asyncio.sleep(0.02)

    return StreamingResponse(gen(), media_type=f"multipart/x-mixed-replace; boundary={boundary}",
                             headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- Static
@app.get("/")
def index():
    return FileResponse(FRONTEND_DIR / "index.html", headers={"Cache-Control": "no-store"})


class NoCacheStatic(StaticFiles):
    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "no-store"
        return resp


app.mount("/static", NoCacheStatic(directory=FRONTEND_DIR), name="static")
