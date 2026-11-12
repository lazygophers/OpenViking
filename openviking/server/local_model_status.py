# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Read-only built-in local model inventory for the Studio settings page.

Reuses the same spec / cache-path / sha256 helpers the CLI doctor checks use
(doctor.py check_embedding / check_rerank / check_query_planner); no logic is
duplicated here beyond structuring their inputs into JSON.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any, Dict, List, Optional

from openviking.models.download_status import get_download_statuses


def _llama_runtime_available() -> bool:
    return importlib.util.find_spec("llama_cpp") is not None


def _cache_state(path: Path, expected_sha256: Optional[str]) -> Dict[str, Any]:
    state: Dict[str, Any] = {
        "exists": path.exists(),
        "path": str(path),
        "size_bytes": None,
        "sha256_valid": None,
    }
    if path.exists():
        state["size_bytes"] = path.stat().st_size
        if expected_sha256:
            from openviking.models.rerank.local_rerank import sha256_file

            state["sha256_valid"] = sha256_file(path) == expected_sha256
    return state


def _embedding_in_use(settings: Dict[str, Any], model_name: str) -> bool:
    dense = (settings.get("embedding") or {}).get("dense") or {}
    provider = str(dense.get("provider") or "local").lower()
    model = dense.get("model")
    if not model:
        from openviking.models.embedder.local_embedders import DEFAULT_LOCAL_DENSE_MODEL

        model = DEFAULT_LOCAL_DENSE_MODEL
    return provider == "local" and model == model_name


def _rerank_in_use(settings: Dict[str, Any], model_name: str) -> bool:
    rerank = settings.get("rerank")
    if not isinstance(rerank, dict) or not rerank:
        return False
    try:
        from openviking_cli.utils.config.rerank_config import RerankConfig

        cfg = RerankConfig(**rerank)
    except Exception:
        return False
    if cfg._effective_provider() != "local":
        return False
    configured = cfg.model_name
    if configured in (None, "", "doubao-seed-rerank"):
        from openviking.models.rerank.local_rerank import DEFAULT_LOCAL_RERANK_MODEL

        configured = DEFAULT_LOCAL_RERANK_MODEL
    return configured == model_name


def _query_planner_in_use(settings: Dict[str, Any], model_name: str) -> bool:
    planner = settings.get("query_planner")
    if not isinstance(planner, dict) or not planner:
        return False
    try:
        from openviking_cli.utils.config.vlm_config import QueryPlannerConfig

        cfg = QueryPlannerConfig(**planner)
    except Exception:
        return False
    if cfg.provider != "local":
        return False
    configured = cfg.model
    if not configured:
        from openviking.models.query_planner.local_query_planner import (
            DEFAULT_LOCAL_QUERY_PLANNER_MODEL,
        )

        configured = DEFAULT_LOCAL_QUERY_PLANNER_MODEL
    return configured == model_name


def _spec_entry(kind: str, spec: Any, cache_path: Path, in_use: bool) -> Dict[str, Any]:
    downloads = get_download_statuses()
    return {
        "kind": kind,
        "model_name": spec.model_name,
        "filename": spec.filename,
        "download_url": spec.download_url,
        "dimension": getattr(spec, "dimension", None),
        "sha256": getattr(spec, "sha256", None),
        "cache": _cache_state(cache_path, getattr(spec, "sha256", None)),
        "download": downloads.get(spec.model_name) or {"state": "idle"},
        "in_use": in_use,
    }


def local_model_statuses(settings: Dict[str, Any]) -> Dict[str, Any]:
    from openviking.models.embedder.local_embedders import (
        LOCAL_DENSE_MODEL_SPECS,
        get_local_model_cache_path,
    )
    from openviking.models.query_planner.local_query_planner import (
        LOCAL_QUERY_PLANNER_MODEL_SPECS,
        get_local_query_planner_cache_path,
    )
    from openviking.models.rerank.local_rerank import (
        LOCAL_RERANK_MODEL_SPECS,
        get_local_rerank_cache_path,
    )

    entries: List[Dict[str, Any]] = []
    dense = (settings.get("embedding") or {}).get("dense") or {}
    for kind, specs, cache_path_of, cache_dir, in_use_of in (
        (
            "embedding",
            LOCAL_DENSE_MODEL_SPECS,
            get_local_model_cache_path,
            dense.get("cache_dir"),
            _embedding_in_use,
        ),
        (
            "rerank",
            LOCAL_RERANK_MODEL_SPECS,
            get_local_rerank_cache_path,
            (settings.get("rerank") or {}).get("cache_dir"),
            _rerank_in_use,
        ),
        (
            "query_planner",
            LOCAL_QUERY_PLANNER_MODEL_SPECS,
            get_local_query_planner_cache_path,
            (settings.get("query_planner") or {}).get("cache_dir"),
            _query_planner_in_use,
        ),
    ):
        for name, spec in specs.items():
            entries.append(
                _spec_entry(
                    kind, spec, cache_path_of(name, cache_dir), in_use_of(settings, name)
                )
            )
    return {"models": entries, "llama_runtime_available": _llama_runtime_available()}
