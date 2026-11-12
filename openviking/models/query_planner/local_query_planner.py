# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Local GGUF query planner client powered by llama-cpp-python.

Mirror of openviking.models.rerank.local_rerank: lazy load, resident model
shared across client instances, explicit model_path is never downloaded,
missing files and sha256 mismatches fail loudly.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import os
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any, Dict, List, Optional

import requests

from openviking.models.embedder.local_embedders import DEFAULT_LOCAL_MODEL_CACHE_DIR
from openviking_cli.utils import get_logger

logger = get_logger(__name__)

# Same id as the ollama-tagged model so the built-in
# "known planner model -> prompt" mapping (intent_analyzer) recognizes it.
DEFAULT_LOCAL_QUERY_PLANNER_MODEL = "ollama/guoxuter/ov_intent_analysis_sft:v7_q8"

# Placeholder URL until ticket 08 publishes the GGUF as a lazygophers/OpenViking
# GitHub Release asset; update download_url then.
_RELEASE_URL_PLACEHOLDER = (
    "https://github.com/lazygophers/OpenViking/releases/download/"
    "models-v1/ov-intent-analysis-sft-v7-q8.gguf"
)


@dataclass(frozen=True)
class LocalQueryPlannerModelSpec:
    model_name: str
    filename: str
    download_url: str
    sha256: str


LOCAL_QUERY_PLANNER_MODEL_SPECS: Dict[str, LocalQueryPlannerModelSpec] = {
    DEFAULT_LOCAL_QUERY_PLANNER_MODEL: LocalQueryPlannerModelSpec(
        model_name=DEFAULT_LOCAL_QUERY_PLANNER_MODEL,
        filename="ov-intent-analysis-sft-v7-q8.gguf",
        download_url=_RELEASE_URL_PLACEHOLDER,
        sha256="aa98adccdec6a3be82d462563586abe1db520f93281ecc3f9bc3ff978b12d795",
    )
}


def get_local_query_planner_spec(model_name: str) -> LocalQueryPlannerModelSpec:
    try:
        return LOCAL_QUERY_PLANNER_MODEL_SPECS[model_name]
    except KeyError as exc:
        raise ValueError(
            f"Unknown local query planner model '{model_name}'. "
            f"Supported models: {list(LOCAL_QUERY_PLANNER_MODEL_SPECS.keys())}"
        ) from exc


def get_local_query_planner_cache_path(model_name: str, cache_dir: Optional[str] = None) -> Path:
    spec = get_local_query_planner_spec(model_name)
    cache_root = Path(cache_dir or DEFAULT_LOCAL_MODEL_CACHE_DIR).expanduser().resolve()
    return cache_root / spec.filename


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# Resident llama instances keyed by resolved model path; inference is
# serialized under the same lock because llama_cpp models are not thread-safe.
_RESIDENT_MODELS: Dict[str, Any] = {}
_RESIDENT_LOCK = Lock()


class LocalQueryPlannerClient:
    """Local GGUF query planner; same completion interface as VLM clients."""

    def __init__(
        self,
        model_name: str = DEFAULT_LOCAL_QUERY_PLANNER_MODEL,
        model_path: Optional[str] = None,
        cache_dir: Optional[str] = None,
    ):
        spec = get_local_query_planner_spec(model_name)
        self.model_name = spec.model_name
        self.model = spec.model_name
        self.provider = "local"
        self.model_path = model_path
        self.cache_dir = cache_dir or DEFAULT_LOCAL_MODEL_CACHE_DIR
        self._token_tracker: Any = None
        self._resolved_model_path = self._resolve_model_path()
        self._llama: Any = None

    def _resolve_model_path(self) -> Path:
        if self.model_path:
            resolved = Path(self.model_path).expanduser().resolve()
            if not resolved.exists():
                raise ValueError(f"Local query planner model file not found: {resolved}")
            return resolved

        target = get_local_query_planner_cache_path(self.model_name, self.cache_dir)
        if target.exists():
            expected = get_local_query_planner_spec(self.model_name).sha256
            actual = sha256_file(target)
            if actual != expected:
                raise ValueError(
                    f"Local query planner model sha256 mismatch for {target}: "
                    f"expected {expected}, got {actual}. "
                    "Delete the file to re-download."
                )
            return target
        # Not cached yet: download on first use.
        return target

    def _download_model(self, url: str, target: Path) -> None:
        logger.info("Downloading local query planner model %s to %s", self.model, target)
        from openviking.models.download_status import (
            record_finished,
            record_progress,
            record_start,
        )

        tmp_target = target.with_suffix(target.suffix + ".part")
        try:
            with requests.get(url, stream=True, timeout=(10, 300)) as response:
                response.raise_for_status()
                total = response.headers.get("Content-Length")
                record_start(self.model, int(total) if total else None)
                with tmp_target.open("wb") as fh:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            fh.write(chunk)
                            record_progress(self.model, fh.tell())
            os.replace(tmp_target, target)
            record_finished(self.model)
        except Exception as exc:
            record_finished(self.model, str(exc))
            tmp_target.unlink(missing_ok=True)
            raise ValueError(
                f"Failed to download local query planner model '{self.model}' from {url} "
                f"to {target}: {exc}"
            ) from exc

    def _import_llama(self):
        try:
            module = importlib.import_module("llama_cpp")
        except ImportError as exc:
            raise ValueError(
                "Local query planner is enabled but 'llama-cpp-python' is not installed. "
                'Install it with: pip install "openviking[local-query-planner]". '
                "If you prefer a remote provider, unset query_planner.provider "
                "in ov.conf to fall back to the vlm section."
            ) from exc
        llama_cls = getattr(module, "Llama", None)
        if llama_cls is None:
            raise ValueError(
                "llama_cpp.Llama is unavailable in the installed llama-cpp-python package."
            )
        return llama_cls

    def _ensure_loaded(self):
        with _RESIDENT_LOCK:
            if not self._resolved_model_path.exists():
                spec = get_local_query_planner_spec(self.model_name)
                self._resolved_model_path.parent.mkdir(parents=True, exist_ok=True)
                self._download_model(spec.download_url, self._resolved_model_path)
                actual = sha256_file(self._resolved_model_path)
                if actual != spec.sha256:
                    self._resolved_model_path.unlink(missing_ok=True)
                    raise ValueError(
                        f"Local query planner model sha256 mismatch for "
                        f"{self._resolved_model_path}: expected {spec.sha256}, "
                        f"got {actual}. Delete the file to re-download."
                    )
            key = str(self._resolved_model_path)
            llama = _RESIDENT_MODELS.get(key)
            if llama is None:
                llama_cls = self._import_llama()
                try:
                    # The GGUF ships its own chat template; create_chat_completion
                    # applies it, no prompt assembly needed here.
                    llama = llama_cls(model_path=key, verbose=False, n_ctx=4096)
                except Exception as exc:
                    raise ValueError(
                        f"Failed to load local query planner model from {key}: {exc}"
                    ) from exc
                _RESIDENT_MODELS[key] = llama
            self._llama = llama
            return llama

    def get_completion(
        self,
        prompt: str = "",
        thinking: Optional[bool] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[Any] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        del thinking, tools, tool_choice
        started = time.monotonic()
        llama = self._ensure_loaded()
        chat_messages = messages or [{"role": "user", "content": prompt}]
        try:
            with _RESIDENT_LOCK:
                payload = llama.create_chat_completion(messages=chat_messages)
        except Exception as exc:
            raise ValueError(f"Local query planner generation failed: {exc}") from exc
        if isinstance(payload, str):
            response = payload
        else:
            choices = payload.get("choices") if isinstance(payload, dict) else None
            if not choices:
                raise ValueError("Unexpected llama-cpp-python chat completion response format")
            message = choices[0].get("message") or {}
            response = message.get("content") or ""
        if self._token_tracker is not None:
            update = getattr(self._token_tracker, "update_token_usage", None)
            if callable(update):
                update(
                    model_name=self.model,
                    provider="local",
                    prompt_tokens=len(prompt) // 4,
                    completion_tokens=len(response) // 4,
                    duration_seconds=time.monotonic() - started,
                )
        return response

    async def get_completion_async(
        self,
        prompt: str = "",
        thinking: Optional[bool] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[Any] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
        max_tokens: Optional[int] = None,
    ) -> str:
        del max_tokens
        return await asyncio.to_thread(
            self.get_completion, prompt, thinking, tools, tool_choice, messages
        )

    def close(self) -> None:
        """No-op: the resident llama instance is process-wide shared state."""
        return None

    @classmethod
    def from_config(cls, config) -> "LocalQueryPlannerClient":
        """Create LocalQueryPlannerClient from QueryPlannerConfig with provider='local'."""
        model_name = config.model
        if model_name in (None, DEFAULT_LOCAL_QUERY_PLANNER_MODEL):
            model_name = DEFAULT_LOCAL_QUERY_PLANNER_MODEL
        return cls(
            model_name=model_name,
            model_path=getattr(config, "model_path", None),
            cache_dir=getattr(config, "cache_dir", None),
        )
