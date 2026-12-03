import cv2
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
ONNX_DIR = BASE_DIR / "onnx"

from model.yolo import YoloOnnx
from model.efficientNet import EfficientNet

OUTPUT_DIR = PROJECT_DIR / "test"
OUTPUT_IMAGE = OUTPUT_DIR / "test.jpg"

CAMERA_INDEX = 0

CLASS_NAMES = [
    "back",
    "down",
    "left",
    "right",
    "straight"
]

YOLO_INPUT_SIZE = (640, 640)
EFFICIENTNET_INPUT_SIZE = (224, 224)

YOLO_THRESHOLD = 0.3
EFFICIENTNET_THRESHOLD = 0.3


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


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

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

    camera = cv2.VideoCapture(CAMERA_INDEX)

    if not camera.isOpened():
        raise RuntimeError("Cannot open webcam")

    try:
        i = 0
        for i in range(100):
            ret, frame = camera.read()

            if not ret or frame is None:
                print(f"Frame {i}: Cannot capture frame from webcam")
                continue

            original_height, original_width = frame.shape[:2]

            yolo_result = yolo.predict(frame)

            if yolo_result is None:
                print("No driver detected")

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
                        else "Unknown"
                    )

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

            success = cv2.imwrite(
                str(OUTPUT_DIR / f"frame_{i}.jpg"),
                frame
            )

            if not success:
                raise RuntimeError(
                    f"Cannot save result: {OUTPUT_DIR / f'frame_{i}.jpg'}"
                )

            print(f"Result saved to: {OUTPUT_DIR / f'frame_{i}.jpg'}")

    finally:
        camera.release()


if __name__ == "__main__":
    main()

