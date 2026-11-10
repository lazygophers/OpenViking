# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Local speech transcription powered by faster-whisper."""

from __future__ import annotations

import importlib
from pathlib import Path
from threading import Lock
from typing import Dict, Optional, Tuple

from openviking_cli.utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_ASR_MODEL_CACHE_DIR = "~/.cache/openviking/models"
DEFAULT_ASR_MODEL = "small"
SUPPORTED_ASR_MODELS = ("tiny", "base", "small")

# Cache of process-resident transcribers, keyed by (model_name, resolved model dir).
_TRANSCRIBERS: Dict[Tuple[str, str], "WhisperTranscriber"] = {}
_TRANSCRIBERS_LOCK = Lock()


def _import_faster_whisper():
    try:
        module = importlib.import_module("faster_whisper")
    except ImportError as exc:
        raise ValueError(
            "Speech transcription is enabled but 'faster-whisper' is not installed. "
            'Install it with: pip install "openviking[asr]"'
        ) from exc
    whisper_model_cls = getattr(module, "WhisperModel", None)
    if whisper_model_cls is None:
        raise ValueError(
            "faster_whisper.WhisperModel is unavailable in the installed faster-whisper package."
        )
    return whisper_model_cls


class WhisperTranscriber:
    """Lazily loads a faster-whisper WhisperModel and keeps it resident."""

    def __init__(
        self,
        model_name: str = DEFAULT_ASR_MODEL,
        model_path: Optional[str] = None,
        cache_dir: Optional[str] = None,
    ):
        self.model_name = model_name
        self.model_path = model_path
        self.cache_dir = cache_dir or DEFAULT_ASR_MODEL_CACHE_DIR
        self._resolved_model_path = self._resolve_model_path()
        self._model = None
        self._model_lock = Lock()

    def _resolve_model_path(self) -> Optional[str]:
        if self.model_path:
            resolved = Path(self.model_path).expanduser().resolve()
            if not resolved.exists():
                raise ValueError(f"Speech transcription model file not found: {resolved}")
            return str(resolved)
        if self.model_name not in SUPPORTED_ASR_MODELS:
            raise ValueError(
                f"Unknown speech transcription model '{self.model_name}'. "
                f"Supported models: {list(SUPPORTED_ASR_MODELS)}"
            )
        return None

    def _ensure_model(self):
        if self._model is not None:
            return self._model
        with self._model_lock:
            if self._model is not None:
                return self._model
            whisper_model_cls = _import_faster_whisper()
            kwargs = {"device": "cpu", "compute_type": "int8"}
            if self._resolved_model_path:
                kwargs["model_size_or_path"] = self._resolved_model_path
            else:
                kwargs["model_size_or_path"] = self.model_name
                kwargs["download_root"] = str(Path(self.cache_dir).expanduser().resolve())
            logger.info(
                "Loading speech transcription model %s",
                self._resolved_model_path or self.model_name,
            )
            self._model = whisper_model_cls(**kwargs)
            return self._model

    def transcribe(self, path: Path, language: Optional[str] = None) -> str:
        """Transcribe an audio file and return the concatenated segment texts."""
        model = self._ensure_model()
        segments, _info = model.transcribe(str(path), language=language)
        return " ".join(segment.text.strip() for segment in segments).strip()


def get_transcriber(
    model_name: str = DEFAULT_ASR_MODEL,
    model_path: Optional[str] = None,
    cache_dir: Optional[str] = None,
) -> WhisperTranscriber:
    """Return a process-resident transcriber; the model loads on first use."""
    key = (model_name, str(Path(model_path).expanduser().resolve()) if model_path else "")
    with _TRANSCRIBERS_LOCK:
        transcriber = _TRANSCRIBERS.get(key)
        if transcriber is None:
            transcriber = WhisperTranscriber(
                model_name=model_name, model_path=model_path, cache_dir=cache_dir
            )
            _TRANSCRIBERS[key] = transcriber
        return transcriber


__all__ = [
    "DEFAULT_ASR_MODEL",
    "DEFAULT_ASR_MODEL_CACHE_DIR",
    "SUPPORTED_ASR_MODELS",
    "WhisperTranscriber",
    "get_transcriber",
]
