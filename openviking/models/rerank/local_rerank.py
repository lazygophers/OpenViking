# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Local GGUF rerank client powered by llama-cpp-python.

Follows the same conventions as openviking.models.embedder.local_embedders:
an explicit model_path is never downloaded, missing files and sha256
mismatches fail loudly, and the model loads lazily on first use and stays
resident in-process, shared across client instances for the same file.
"""

from __future__ import annotations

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
from openviking.models.rerank.base import RerankBase
from openviking_cli.utils import get_logger

logger = get_logger(__name__)

# bge-reranker expects query + "</s></s>" + document as one input pair.
_RERANK_PAIR_SEPARATOR = "</s></s>"

DEFAULT_LOCAL_RERANK_MODEL = "bge-reranker-base"

_RELEASE_DOWNLOAD_URL = (
    "https://github.com/lazygophers/OpenViking/releases/download/"
    "bge-reranker-base-q8_0/bge-reranker-base-Q8_0.gguf"
)


@dataclass(frozen=True)
class LocalRerankModelSpec:
    model_name: str
    filename: str
    download_url: str
    sha256: str


LOCAL_RERANK_MODEL_SPECS: Dict[str, LocalRerankModelSpec] = {
    DEFAULT_LOCAL_RERANK_MODEL: LocalRerankModelSpec(
        model_name=DEFAULT_LOCAL_RERANK_MODEL,
        filename="bge-reranker-base-Q8_0.gguf",
        download_url=_RELEASE_DOWNLOAD_URL,
        sha256="13694e8f18de540b31d63af4bfb7fa342ff184eec016736afa0930ffa89de735",
    )
}


def get_local_rerank_spec(model_name: str) -> LocalRerankModelSpec:
    try:
        return LOCAL_RERANK_MODEL_SPECS[model_name]
    except KeyError as exc:
        raise ValueError(
            f"Unknown local rerank model '{model_name}'. "
            f"Supported models: {list(LOCAL_RERANK_MODEL_SPECS.keys())}"
        ) from exc


def get_local_rerank_cache_path(model_name: str, cache_dir: Optional[str] = None) -> Path:
    spec = get_local_rerank_spec(model_name)
    cache_root = Path(cache_dir or DEFAULT_LOCAL_MODEL_CACHE_DIR).expanduser().resolve()
    return cache_root / spec.filename


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# Resident llama instances keyed by resolved model path. HierarchicalRetriever
# builds a fresh client per search, so the heavy GGUF load is shared here.
_RESIDENT_MODELS: Dict[str, Any] = {}
_RESIDENT_LOCK = Lock()


class LocalRerankClient(RerankBase):
    """Local GGUF rerank client, same interface as VikingDB RerankClient."""

    def __init__(
        self,
        model_name: str = DEFAULT_LOCAL_RERANK_MODEL,
        model_path: Optional[str] = None,
        cache_dir: Optional[str] = None,
    ):
        super().__init__()
        spec = get_local_rerank_spec(model_name)
        self.model_name = spec.model_name
        self.provider = "local"
        self.model_path = model_path
        self.cache_dir = cache_dir or DEFAULT_LOCAL_MODEL_CACHE_DIR
        self._resolved_model_path = self._resolve_model_path()
        self._llama = None

    def _resolve_model_path(self) -> Path:
        if self.model_path:
            resolved = Path(self.model_path).expanduser().resolve()
            if not resolved.exists():
                raise ValueError(f"Local rerank model file not found: {resolved}")
            return resolved

        target = get_local_rerank_cache_path(self.model_name, self.cache_dir)
        if target.exists():
            expected = get_local_rerank_spec(self.model_name).sha256
            actual = sha256_file(target)
            if actual != expected:
                raise ValueError(
                    f"Local rerank model sha256 mismatch for {target}: "
                    f"expected {expected}, got {actual}. "
                    "Delete the file to re-download."
                )
            return target
        # Not cached yet: download on first use.
        return target

    def _download_model(self, url: str, target: Path) -> None:
        logger.info("Downloading local rerank model %s to %s", self.model_name, target)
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
                record_start(self.model_name, int(total) if total else None)
                with tmp_target.open("wb") as fh:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            fh.write(chunk)
                            record_progress(self.model_name, fh.tell())
            os.replace(tmp_target, target)
            record_finished(self.model_name)
        except Exception as exc:
            record_finished(self.model_name, str(exc))
            tmp_target.unlink(missing_ok=True)
            raise ValueError(
                f"Failed to download local rerank model '{self.model_name}' from {url} "
                f"to {target}: {exc}"
            ) from exc

    def _import_llama(self):
        try:
            module = importlib.import_module("llama_cpp")
        except ImportError as exc:
            raise ValueError(
                "Local rerank is enabled but 'llama-cpp-python' is not installed. "
                'Install it with: pip install "openviking[local-rerank]". '
                "If you prefer a remote provider, set rerank.provider explicitly in ov.conf."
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
                spec = get_local_rerank_spec(self.model_name)
                self._resolved_model_path.parent.mkdir(parents=True, exist_ok=True)
                self._download_model(spec.download_url, self._resolved_model_path)
                actual = sha256_file(self._resolved_model_path)
                if actual != spec.sha256:
                    self._resolved_model_path.unlink(missing_ok=True)
                    raise ValueError(
                        f"Local rerank model sha256 mismatch for "
                        f"{self._resolved_model_path}: expected {spec.sha256}, "
                        f"got {actual}. Delete the file to re-download."
                    )
            key = str(self._resolved_model_path)
            llama = _RESIDENT_MODELS.get(key)
            if llama is None:
                llama_cls = self._import_llama()
                try:
                    llama = llama_cls(
                        model_path=key,
                        embedding=True,
                        pooling_type=4,  # LLAMA_POOLING_TYPE_RANK for bge rerankers
                        verbose=False,
                    )
                except Exception as exc:
                    raise ValueError(
                        f"Failed to load local rerank model from {key}: {exc}"
                    ) from exc
                _RESIDENT_MODELS[key] = llama
            self._llama = llama
            return llama

    def _score_pair(self, llama, query: str, document: str) -> float:
        pair = f"{query}{_RERANK_PAIR_SEPARATOR}{document}"
        payload = llama.create_embedding(pair)
        data = payload.get("data") if isinstance(payload, dict) else None
        if not data or not isinstance(data[0], dict) or "embedding" not in data[0]:
            raise RuntimeError("Unexpected llama-cpp-python rerank response format")
        return float(data[0]["embedding"][0])

    def rerank_batch(self, query: str, documents: List[str]) -> Optional[List[float]]:
        """Score documents against a query; None on failure (fall back to vector scores)."""
        if not documents:
            return []
        started = time.monotonic()
        # Configuration errors (missing file, bad sha256, missing binding) must
        # surface instead of silently degrading to vector scores.
        llama = self._ensure_loaded()
        try:
            scores: List[float] = []
            with _RESIDENT_LOCK:
                for document in documents:
                    scores.append(self._score_pair(llama, query, document))
        except Exception as exc:
            logger.error(f"[LocalRerank] Rerank failed: {exc}")
            return None
        estimated = self._estimate_tokens(query)
        for document in documents:
            estimated += self._estimate_tokens(str(document))
        self.update_token_usage(
            model_name=self.model_name,
            provider="local",
            prompt_tokens=estimated,
            completion_tokens=0,
            duration_seconds=time.monotonic() - started,
        )
        logger.debug(f"[LocalRerank] Reranked {len(documents)} documents")
        return scores

    @classmethod
    def from_config(cls, config) -> Optional["LocalRerankClient"]:
        """Create LocalRerankClient from RerankConfig with provider='local'."""
        if not config or not config.is_available():
            return None
        if config._effective_provider() != "local":
            return None
        model_name = config.model_name
        if model_name in (None, "", "doubao-seed-rerank"):
            model_name = DEFAULT_LOCAL_RERANK_MODEL
        return cls(
            model_name=model_name,
            model_path=config.model_path,
            cache_dir=config.cache_dir,
        )