# Worker Lambda image (arm64): ffmpeg + OpenCV + onnxruntime + YOLOv8s ONNX.
# Build context is services/worker; run ./export_model.sh first so models/yolov8s.onnx exists.
FROM public.ecr.aws/lambda/python:3.12-arm64

RUN microdnf install -y tar xz && microdnf clean all \
 && curl -fsSL https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-arm64-static.tar.xz -o /tmp/ffmpeg.tar.xz \
 && tar -xJf /tmp/ffmpeg.tar.xz -C /tmp \
 && mv /tmp/ffmpeg-*-static/ffmpeg /tmp/ffmpeg-*-static/ffprobe /usr/local/bin/ \
 && rm -rf /tmp/ffmpeg*

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY . ${LAMBDA_TASK_ROOT}/services/worker/
RUN test -f ${LAMBDA_TASK_ROOT}/services/worker/models/yolov8s.onnx
ENV DETECTOR_MODEL=${LAMBDA_TASK_ROOT}/services/worker/models/yolov8s.onnx

CMD ["services.worker.handler.main"]
