import logging
import time
import threading
from typing import TYPE_CHECKING

import grpc
from cogniflex.inference import analyzer_pb2, analyzer_pb2_grpc

if TYPE_CHECKING:
    from cogniflex_inference.detectors.photo import MultitypePictureDetector
    from cogniflex_inference.detectors.text import TextDetector

VIDEO_UNSUPPORTED_DETAILS = "Video analysis is not supported yet"


class AnalyzerServicer(analyzer_pb2_grpc.AnalyzerServicer):
    def __init__(
        self,
        photo_detector: "MultitypePictureDetector",
        text_detector: "TextDetector",
        max_concurrent_photo: int = 1,
        max_concurrent_text: int = 1,
    ) -> None:
        self.photo_detector = photo_detector
        self.text_detector = text_detector
        # Bound concurrent inferences per model family (1 = fully serialised).
        self._photo_slots = threading.Semaphore(max_concurrent_photo)
        self._text_slots = threading.Semaphore(max_concurrent_text)

    def AnalyzePhoto(
        self,
        request: analyzer_pb2.PhotoRequest,
        context: grpc.ServicerContext,
    ) -> analyzer_pb2.AnalyzeReply:
        image_bytes = request.image_data

        logging.info("=" * 60)
        logging.info("[Photo] New request received")
        logging.info("[Photo] Peer: %s", context.peer())
        logging.info(
            "[Photo] Data size: %s bytes (%.2f MB)",
            len(image_bytes),
            len(image_bytes) / 1024 / 1024,
        )

        if not image_bytes:
            logging.warning("[Photo] Empty request received, returning error")
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Empty image bytes received")
            return analyzer_pb2.AnalyzeReply()

        start_time = time.time()

        try:
            with self._photo_slots:
                confidence, pred = self.photo_detector.predict_picture(image_bytes)
            return _reply_from_prediction("Photo", start_time, confidence, pred)
        except Exception as e:
            _set_internal_error(context, "Photo", start_time, e)
            return analyzer_pb2.AnalyzeReply()

    def AnalyzeVideo(
        self,
        request: analyzer_pb2.VideoRequest,
        context: grpc.ServicerContext,
    ) -> analyzer_pb2.AnalyzeReply:
        # No real video model exists yet; never fabricate a verdict.
        logging.warning("[Video] Request rejected: video analysis is not implemented")
        context.set_code(grpc.StatusCode.UNIMPLEMENTED)
        context.set_details(VIDEO_UNSUPPORTED_DETAILS)
        return analyzer_pb2.AnalyzeReply()

    def AnalyzeText(
        self,
        request: analyzer_pb2.TextRequest,
        context: grpc.ServicerContext,
    ) -> analyzer_pb2.AnalyzeReply:
        text = request.text

        logging.info("=" * 60)
        logging.info("[Text] New request received")
        logging.info("[Text] Peer: %s", context.peer())
        logging.info("[Text] Text length: %s chars", len(text))

        if not text:
            logging.warning("[Text] Empty request received, returning error")
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Empty text received")
            return analyzer_pb2.AnalyzeReply()

        start_time = time.time()

        try:
            with self._text_slots:
                confidence, pred = self.text_detector.predict_text(text)
            return _reply_from_prediction("Text", start_time, confidence, pred)
        except Exception as e:
            _set_internal_error(context, "Text", start_time, e)
            return analyzer_pb2.AnalyzeReply()


def _reply_from_prediction(operation, start_time, confidence, pred):
    predicted_class = "human" if pred == 0 else "ai"
    elapsed = time.time() - start_time

    logging.info("[%s] Inference completed in %.3fs", operation, elapsed)
    logging.info(
        "[%s] Result: class=%s, confidence=%.4f",
        operation,
        predicted_class,
        confidence,
    )

    reply = analyzer_pb2.AnalyzeReply()
    setattr(reply, "class", predicted_class)
    reply.confidence = float(confidence)
    return reply


def _set_internal_error(
    context: grpc.ServicerContext,
    operation: str,
    start_time: float,
    error: Exception,
) -> None:
    # Exception messages from tokenizers/PIL/OpenCV may embed request content,
    # so only the exception type is logged and the client gets a generic detail.
    elapsed = time.time() - start_time
    logging.error(
        "[%s] Inference failed after %.3fs: %s",
        operation,
        elapsed,
        type(error).__name__,
    )
    context.set_code(grpc.StatusCode.INTERNAL)
    context.set_details(f"{operation} inference failed")
