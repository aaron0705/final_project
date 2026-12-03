import onnxruntime as ort
from config import CONFIG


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

        # Hai ONNX session chạy tuần tự trên cùng CPU của Pi. Giới hạn thread
        # tránh mỗi session tự chiếm toàn bộ lõi và tranh CPU với nhau.
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, int(CONFIG["ort_intra_op_threads"]))
        options.inter_op_num_threads = max(1, int(CONFIG["ort_inter_op_threads"]))
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        self.session = ort.InferenceSession(
            model_path,
            sess_options=options,
            providers=["CPUExecutionProvider"],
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
