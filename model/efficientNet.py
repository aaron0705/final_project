import cv2
import numpy as np
import time

from .base_model import BaseAiModel


class EfficientNet(BaseAiModel):
    WARMUP_RUNS = 100

    def __init__(
        self,
        model_path: str,
        input_size: tuple[int, int] = (224, 224),
        score_threshold: float = 0.5,
        class_names: list[str] | None = None,
        mean: tuple[float, float, float] = (
            0.485, 0.456, 0.406
        ),
        std: tuple[float, float, float] = (
            0.229, 0.224, 0.225
        ),
        output_is_logits: bool = True
    ):
        super().__init__(
            model_path=model_path,
            input_size=input_size,
            score_threshold=score_threshold
        )

        self.class_names = class_names
        self.mean = np.array(mean, dtype=np.float32).reshape(1, 1, 3)
        self.std = np.array(std, dtype=np.float32).reshape(1, 1, 3)
        self.output_is_logits = output_is_logits
        self._warmup()

    def _warmup(self):
        """Run the ONNX session 20 times so its first real inference is faster."""
        height, width = self.input_size
        dummy_input = np.zeros((1, 3, height, width), dtype=np.float32)
        for _ in range(self.WARMUP_RUNS):
            self.inference(dummy_input)

    def preprocess(self, image):
        image = cv2.resize(
            image,
            (self.input_size[1], self.input_size[0])
        )

        image = cv2.cvtColor(
            image,
            cv2.COLOR_BGR2RGB
        )

        image = image.astype(np.float32) / 255.0

        image = (image - self.mean) / self.std

        image = np.transpose(
            image,
            (2, 0, 1)
        )

        image = np.expand_dims(
            image,
            axis=0
        )

        return np.ascontiguousarray(image, dtype=np.float32)

    def softmax(self, logits):
        logits = logits - np.max(logits, axis=1, keepdims=True)

        exp_values = np.exp(logits)

        return exp_values / np.sum(
            exp_values,
            axis=1,
            keepdims=True
        )

    def postprocess(self, outputs):
        predictions = np.asarray(
            outputs[0],
            dtype=np.float32
        )

        predictions = predictions.reshape(
            predictions.shape[0],
            -1
        )

        if self.output_is_logits:
            probabilities = self.softmax(predictions)
        else:
            probabilities = predictions

        class_id = int(np.argmax(probabilities[0]))
        score = float(probabilities[0][class_id])

        class_name = (
            self.class_names[class_id]
            if self.class_names is not None
            else str(class_id)
        )

        return {
            "class_id": class_id,
            "class_name": class_name,
            "score": score,
            "probabilities": probabilities[0],
            "is_valid": score >= self.score_threshold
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
