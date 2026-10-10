"""YOLOv8 (COCO) ONNX person/ball detector on CPU via onnxruntime. Boxes only, no identity."""
import os
from pathlib import Path

import cv2
import numpy as np

PERSON, BALL = 0, 32
DEFAULT_MODEL = Path(os.environ.get("DETECTOR_MODEL", Path(__file__).parent / "models" / "yolov8s.onnx"))


class Detector:
    def __init__(self, model: Path = DEFAULT_MODEL):
        import onnxruntime as ort
        if not Path(model).is_file():
            raise FileNotFoundError(f"Detector model missing: {model} (see services/worker/export_model.sh)")
        options = ort.SessionOptions()
        # onnxruntime cannot read the CPU list on Lambda ("Error in cpuinfo") and under-threads; be explicit.
        options.intra_op_num_threads = os.cpu_count() or 1
        self.session = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0]
        self.in_h, self.in_w = self.input.shape[2], self.input.shape[3]

    def __call__(self, frame: np.ndarray, conf: float = 0.1) -> list[dict]:
        h, w = frame.shape[:2]
        scale = min(self.in_w / w, self.in_h / h)
        nw, nh = round(w * scale), round(h * scale)
        canvas = np.full((self.in_h, self.in_w, 3), 114, np.uint8)
        canvas[:nh, :nw] = cv2.resize(frame, (nw, nh))
        blob = canvas[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255.0
        pred = self.session.run(None, {self.input.name: blob})[0][0].T  # (N, 4 + 80)
        out = []
        for cls in (PERSON, BALL):
            scores = pred[:, 4 + cls]
            keep = scores >= conf
            if not keep.any():
                continue
            cx, cy, bw, bh = (pred[keep, :4] / scale).T
            boxes = np.stack([cx - bw / 2, cy - bh / 2, bw, bh], 1)
            idx = cv2.dnn.NMSBoxes(boxes.tolist(), scores[keep].tolist(), conf, 0.5)
            for i in np.array(idx).flatten():
                x, y, bw_, bh_ = boxes[i]
                out.append({"cls": "person" if cls == PERSON else "ball",
                            "bbox": [float(max(0, x)), float(max(0, y)), float(min(w, x + bw_)), float(min(h, y + bh_))],
                            "conf": float(scores[keep][i])})
        return out
