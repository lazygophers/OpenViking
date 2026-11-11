# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Local OCR models for OpenViking (optional ``ocr-rapid`` extra)."""

from openviking.models.ocr.rapidocr import RapidOcrEngine, get_ocr_engine

__all__ = ["RapidOcrEngine", "get_ocr_engine"]
