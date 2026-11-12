# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Process-wide progress record for built-in local model downloads.

The download sites (local_embedders / local_rerank / local_query_planner)
call record_* around their HTTP streaming loop; the Studio admin endpoint
reads get_download_statuses to show cache misses with live progress.
"""

from __future__ import annotations

import time
from threading import Lock
from typing import Any, Dict, Optional

_LOCK = Lock()
_STATUSES: Dict[str, Dict[str, Any]] = {}


def record_start(model_name: str, total_bytes: Optional[int] = None) -> None:
    with _LOCK:
        _STATUSES[model_name] = {
            "state": "downloading",
            "downloaded_bytes": 0,
            "total_bytes": total_bytes,
            "error": None,
            "updated_at": time.time(),
        }


def record_progress(
    model_name: str,
    downloaded_bytes: int,
    total_bytes: Optional[int] = None,
) -> None:
    with _LOCK:
        status = _STATUSES.get(model_name)
        if status is not None and status["state"] == "downloading":
            status["downloaded_bytes"] = downloaded_bytes
            if total_bytes is not None:
                status["total_bytes"] = total_bytes
            status["updated_at"] = time.time()


def record_finished(model_name: str, error: Optional[str] = None) -> None:
    with _LOCK:
        status = _STATUSES.get(model_name)
        if status is None:
            status = {
                "downloaded_bytes": 0,
                "total_bytes": None,
                "updated_at": time.time(),
            }
            _STATUSES[model_name] = status
        status["state"] = "failed" if error else "done"
        status["error"] = error
        status["updated_at"] = time.time()


def get_download_statuses() -> Dict[str, Dict[str, Any]]:
    with _LOCK:
        return {name: dict(status) for name, status in _STATUSES.items()}
