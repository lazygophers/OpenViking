# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Local image OCR powered by rapidocr-onnxruntime.

The engine loads lazily on first use and stays resident in-process; the
rapidocr detection/recognition models ship inside the package, so no model
download is needed.
"""

from __future__ import annotations

import importlib
from threading import Lock
from typing import List, Optional, Tuple

from openviking_cli.utils.logger import get_logger

logger = get_logger(__name__)

# Cache of the process-resident engine. rapidocr bundles Chinese and English
# models, so a single engine serves every image.
_ENGINE: Optional["RapidOcrEngine"] = None
_ENGINE_LOCK = Lock()


def _import_rapidocr():
    try:
        return importlib.import_module("rapidocr_onnxruntime")
    except ImportError as exc:
        raise ValueError(
            "Image OCR is enabled but 'rapidocr-onnxruntime' is not installed. "
            'Install it with: pip install "openviking[ocr-rapid]"'
        ) from exc


class RapidOcrEngine:
    """Lazily loads a rapidocr RapidOCR instance and keeps it resident."""

    def __init__(self):
        self._engine = None
        self._engine_lock = Lock()

    def _ensure_engine(self):
        if self._engine is not None:
            return self._engine
        with self._engine_lock:
            if self._engine is not None:
                return self._engine
            rapidocr_module = _import_rapidocr()
            logger.info("Loading rapidocr OCR engine (built-in ch/en models)")
            self._engine = rapidocr_module.RapidOCR()
            return self._engine

    def recognize(self, image) -> List[Tuple[str, float]]:
        """Run OCR on an image (path, bytes, or ndarray).

        Returns:
            List of (text, confidence) blocks, top-to-bottom. Empty list when
            no text is detected.
        """
        engine = self._ensure_engine()
        result, _elapse = engine(image)
        if not result:
            return []
        return [(str(block[1]), float(block[2])) for block in result]


def get_ocr_engine() -> RapidOcrEngine:
    """Return the process-resident OCR engine; the model loads on first use."""
    global _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is None:
            _ENGINE = RapidOcrEngine()
        return _ENGINE
