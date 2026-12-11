import cv2
import numpy as np
from .base_model import BaseAiModel
import time


class YoloOnnx(BaseAiModel):
    WARMUP_RUNS = 100

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._warmup()

    def _warmup(self):
        """Run the ONNX session 20 times so its first real inference is faster."""
        height, width = self.input_size
        dummy_input = np.zeros((1, 3, height, width), dtype=np.float32)
        for _ in range(self.WARMUP_RUNS):
            self.inference(dummy_input)

    def preprocess(self, image):
        height, width = self.input_size

        image_resized = cv2.resize(image, (width, height))
        image_rgb = cv2.cvtColor(image_resized, cv2.COLOR_BGR2RGB)

        input_tensor = image_rgb.astype(np.float32) / 255.0
        input_tensor = np.transpose(input_tensor, (2, 0, 1))
        input_tensor = np.expand_dims(input_tensor, axis=0)

        return np.ascontiguousarray(input_tensor, dtype=np.float32)

    
    def postprocess(self, outputs):
        predictions = np.asarray(outputs[0], dtype=np.float32)[0].T

        if predictions.shape[1] != 5:
            raise ValueError(
                f"Unexpected YOLO output shape: {predictions.shape}"
            )

        best_index = np.argmax(predictions[:, 4])
        best_prediction = predictions[best_index]

        score = float(best_prediction[4])

        if score < self.score_threshold:
            return None

        x, y, width, height = best_prediction[:4]

        return {
            "bbox": [
                float(x),
                float(y),
                float(width),
                float(height)
            ],
            "score": score
        }

  
    def predict(self, image):
        start = time.perf_counter()
        input_tensor = self.preprocess(image)
        preprocess_time = time.perf_counter() - start

        start = time.perf_counter()
        outputs = self.inference(input_tensor)
        inference_time = time.perf_counter() - start

        start = time.perf_counter()
        result = self.postprocess(outputs)
        postprocess_time = time.perf_counter() - start

        print(f"preprocess time:  {preprocess_time:.3f} ms")
        print(f"inference time:     {inference_time:.3f} ms")
        print(f"postprocess time:     {postprocess_time:.3f} ms")

        return result
