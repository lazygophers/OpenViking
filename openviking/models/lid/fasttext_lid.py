# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Text language identification powered by fastText (lid.176.ftz).

The engine loads lazily on first use and stays resident in-process; the
compressed lid.176.ftz model (~917 KB, CC-BY-SA 3.0) is downloaded on
first use into the shared OpenViking model cache and verified by sha256.
"""

from __future__ import annotations

import hashlib
import importlib
import os
from pathlib import Path
from threading import Lock
from typing import Optional

import requests

from openviking.models.embedder.local_embedders import DEFAULT_LOCAL_MODEL_CACHE_DIR
from openviking_cli.utils import get_logger

logger = get_logger(__name__)

# fastText's official hosting for the compressed language-identification model.
LID_MODEL_FILENAME = "lid.176.ftz"
LID_DOWNLOAD_URL = "https://dl.fbaipublicfiles.com/fasttext/supervised-models/lid.176.ftz"
LID_MODEL_SHA256 = "8f3472cfe8738a7b6099e8e999c3cbfae0dcd15696aac7d7738a8039db603e83"

# fastText predicts per line; the input is whitespace-flattened and sampled to
# keep detection cheap on large documents.
_MAX_SAMPLE_CHARS = 1000

# Resident fastText model, shared by every caller in the process.
_RESIDENT_MODEL = None
_RESIDENT_LOCK = Lock()


def _import_fasttext():
    try:
        return importlib.import_module("fasttext")
    except ImportError as exc:
        raise ValueError(
            "Language detection is enabled but 'fasttext' is not installed. "
            'Install it with: pip install "openviking[lid]"'
        ) from exc


def get_lid_model_path(cache_dir: Optional[str] = None) -> Path:
    cache_root = Path(cache_dir or DEFAULT_LOCAL_MODEL_CACHE_DIR).expanduser().resolve()
    return cache_root / LID_MODEL_FILENAME


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download_model(url: str, target: Path) -> None:
    logger.info("Downloading language identification model to %s", target)
    tmp_target = target.with_suffix(target.suffix + ".part")
    try:
        with requests.get(url, stream=True, timeout=(10, 300)) as response:
            response.raise_for_status()
            with tmp_target.open("wb") as fh:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        fh.write(chunk)
        os.replace(tmp_target, target)
    except Exception as exc:
        tmp_target.unlink(missing_ok=True)
        raise ValueError(
            f"Failed to download language identification model from {url} to {target}: {exc}"
        ) from exc


def _ensure_model(cache_dir: Optional[str] = None):
    """Return the process-resident fastText model, downloading it on first use."""
    global _RESIDENT_MODEL
    with _RESIDENT_LOCK:
        if _RESIDENT_MODEL is not None:
            return _RESIDENT_MODEL
        fasttext = _import_fasttext()
        target = get_lid_model_path(cache_dir)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            _download_model(LID_DOWNLOAD_URL, target)
        actual = sha256_file(target)
        if actual != LID_MODEL_SHA256:
            raise ValueError(
                f"Language identification model sha256 mismatch for {target}: "
                f"expected {LID_MODEL_SHA256}, got {actual}. "
                "Delete the file to re-download."
            )
        logger.info("Loading fastText language identification model %s", target)
        try:
            _RESIDENT_MODEL = fasttext.load_model(str(target))
        except Exception as exc:
            raise ValueError(
                f"Failed to load language identification model from {target}: {exc}"
            ) from exc
        return _RESIDENT_MODEL


class FastTextLanguageDetector:
    """Lazily loads lid.176.ftz and keeps it resident; predicts per document."""

    def __init__(self, cache_dir: Optional[str] = None):
        self._cache_dir = cache_dir

    def detect(self, text: str) -> Optional[str]:
        """Return the ISO 639-1 code of the dominant language (e.g. 'en', 'zh').

        Returns None when the sample is empty or no language is predicted.
        """
        sample = " ".join((text or "").split())[:_MAX_SAMPLE_CHARS]
        if not sample:
            return None
        model = _ensure_model(self._cache_dir)
        labels, probabilities = model.predict(sample)
        if not labels:
            return None
        label = str(labels[0]).removeprefix("__label__")
        logger.debug("Detected language %s (p=%.3f)", label, float(probabilities[0]))
        return label or None


# Cache of the process-resident detector instance.
_DETECTOR: Optional[FastTextLanguageDetector] = None
_DETECTOR_LOCK = Lock()


def get_language_detector() -> FastTextLanguageDetector:
    """Return the process-resident language detector; the model loads on first use."""
    global _DETECTOR
    with _DETECTOR_LOCK:
        if _DETECTOR is None:
            _DETECTOR = FastTextLanguageDetector()
        return _DETECTOR


def detect_language(text: str) -> Optional[str]:
    """Detect the language of ``text``; see FastTextLanguageDetector.detect."""
    return get_language_detector().detect(text)
