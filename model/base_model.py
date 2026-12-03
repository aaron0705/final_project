import onnxruntime as ort


class BaseAiModel:
    def __init__(
        self,
        model_path: str,
        input_size: tuple[int, int],
        score_threshold: float = 0.5
    ):
        self.model_path = model_path
        self.input_size = input_size
        self.score_threshold = score_threshold

        self.session = ort.InferenceSession(
            model_path,
            providers=["CPUExecutionProvider"]
        )

        self.input_name = self.session.get_inputs()[0].name
        self.output_names = [
            output.name for output in self.session.get_outputs()
        ]

    def preprocess(self, image):
        print("Need implement")
        raise NotImplementedError

    def inference(self, input_tensor):
        outputs = self.session.run(
            self.output_names,
            {self.input_name: input_tensor}
        )
        return outputs

    def postprocess(self, outputs):
        print("Need implement")
        raise NotImplementedError
