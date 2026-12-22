import logging
import os
import platform
import sys
import time
from concurrent import futures
from pathlib import Path

import grpc
import torch
from cogniflex.inference import analyzer_pb2_grpc

from cogniflex_inference.config import load_settings
from cogniflex_inference.detectors.photo import MultitypePictureDetector
from cogniflex_inference.grpc_service import AnalyzerServicer


def serve(service_root: Path, project_root: Path) -> None:
    settings = load_settings(service_root, project_root)
    max_message_length_bytes = settings.grpc.max_message_mb * 1024 * 1024

    if settings.grpc.torch_threads > 0:
        torch.set_num_threads(settings.grpc.torch_threads)
    logging.info("Torch intra-op threads: %s", torch.get_num_threads())

    photo_detector, text_detector = _preload_models(settings)

    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=settings.grpc.max_workers),
        options=[
            ("grpc.max_send_message_length", max_message_length_bytes),
            ("grpc.max_receive_message_length", max_message_length_bytes),
        ],
    )
    analyzer_pb2_grpc.add_AnalyzerServicer_to_server(
        AnalyzerServicer(
            photo_detector,
            text_detector,
            max_concurrent_photo=settings.grpc.max_concurrent_photo,
            max_concurrent_text=settings.grpc.max_concurrent_text,
        ),
        server,
    )
    server.add_insecure_port(f"{settings.grpc.host}:{settings.grpc.port}")

    logging.info("=" * 60)
    logging.info("ML Analyzer gRPC Server")
    logging.info("Python: %s", sys.version)
    logging.info("Platform: %s %s", platform.system(), platform.release())
    logging.info("Bind address: %s:%s", settings.grpc.host, settings.grpc.port)
    logging.info("Endpoints: AnalyzePhoto, AnalyzeText (AnalyzeVideo: UNIMPLEMENTED)")
    logging.info(
        "Max message size: %s MB (%s bytes)",
        settings.grpc.max_message_mb,
        max_message_length_bytes,
    )
    logging.info("Waiting for requests...")
    logging.info("=" * 60)

    server.start()

    try:
        server.wait_for_termination()
    except KeyboardInterrupt:
        logging.info("Shutting down server...")
        os._exit(0)


def _preload_models(settings):
    logging.info("Preloading all models...")
    start = time.time()

    with futures.ThreadPoolExecutor(max_workers=2) as executor:
        future_photo = executor.submit(_load_photo_model, settings)
        future_text = executor.submit(_load_text_model, settings)

        photo_detector = future_photo.result()
        text_detector = future_text.result()

    elapsed = time.time() - start
    logging.info("All models loaded in %.3fs", elapsed)
    return photo_detector, text_detector


def _load_photo_model(settings):
    logging.info("Loading photo detection models...")
    logging.info("  General: %s", settings.image_model.general_weights)
    logging.info("  Faces:   %s", settings.image_model.faces_weights)

    detector = MultitypePictureDetector(
        path_general=str(settings.image_model.general_weights),
        path_faces=str(settings.image_model.faces_weights),
    )
    logging.info("Photo models loaded successfully!")
    return detector


def _load_text_model(settings):
    from cogniflex_inference.detectors.text import TextDetector
    
    text_config = settings.text_model
    logging.info("Loading text detection model (RoBERTa)...")
    logging.info("  Model: %s", text_config.model_weights)
    
    detector = TextDetector(
        model_weights_path=str(text_config.model_weights),
        model_dir=str(text_config.model_dir)
    )
    logging.info("Text model loaded successfully!")
    
    logging.info("Warming up text model...")
    detector.predict_text("warmup")
    logging.info("Warmup done")
    
    return detector