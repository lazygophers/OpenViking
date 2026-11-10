# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Speech-to-text models for OpenViking (optional ``asr`` extra)."""

from openviking.models.asr.whisper import (
    DEFAULT_ASR_MODEL,
    DEFAULT_ASR_MODEL_CACHE_DIR,
    SUPPORTED_ASR_MODELS,
    WhisperTranscriber,
    get_transcriber,
)

__all__ = [
    "DEFAULT_ASR_MODEL",
    "DEFAULT_ASR_MODEL_CACHE_DIR",
    "SUPPORTED_ASR_MODELS",
    "WhisperTranscriber",
    "get_transcriber",
]
