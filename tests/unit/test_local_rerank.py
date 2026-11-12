# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Tests for the local GGUF rerank client (stubbed llama binding by default)."""

import hashlib
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from openviking.models.rerank import LocalRerankClient, RerankClient
from openviking.models.rerank.local_rerank import (
    get_local_rerank_cache_path,
    DEFAULT_LOCAL_RERANK_MODEL,
    LOCAL_RERANK_MODEL_SPECS,
    _RESIDENT_MODELS,
)
from openviking_cli.utils.config.rerank_config import RerankConfig

REAL_MODEL_PATH = get_local_rerank_cache_path(DEFAULT_LOCAL_RERANK_MODEL)


class _FakeResponse:
    headers = {"Content-Length": "4"}
    def __init__(self, payload: bytes):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size=1024 * 1024):
        del chunk_size
        yield self.payload


class _FakeLlama:
    init_kwargs = []
    inputs = []

    def __init__(self, **kwargs):
        self.__class__.init_kwargs.append(kwargs)

    def create_embedding(self, payload):
        self.__class__.inputs.append(payload)
        return {"data": [{"embedding": [1.24]}]}


@pytest.fixture(autouse=True)
def _reset_state():
    _FakeLlama.init_kwargs = []
    _FakeLlama.inputs = []
    _RESIDENT_MODELS.clear()


def _stub_llama(monkeypatch):
    monkeypatch.setattr(
        "openviking.models.rerank.local_rerank.importlib.import_module",
        lambda _name: SimpleNamespace(Llama=_FakeLlama),
    )


class TestLocalProviderOptIn:
    def test_unconfigured_rerank_behavior_unchanged(self):
        config = RerankConfig()
        assert config.is_available() is False
        assert RerankClient.from_config(config) is None

    def test_model_path_alone_does_not_enable_rerank(self):
        config = RerankConfig(model_path="/tmp/unused.gguf")
        assert config.is_available() is False

    def test_explicit_local_provider_dispatches(self):
        config = RerankConfig(provider="local")
        assert config.is_available() is True
        client = RerankClient.from_config(config)
        assert isinstance(client, LocalRerankClient)
        assert client.provider == "local"
        # Default model_name (doubao-seed-rerank) maps to the local spec model.
        assert client.model_name == DEFAULT_LOCAL_RERANK_MODEL
        # Lazy: constructing the client must not load llama_cpp.
        assert client._llama is None
        assert _RESIDENT_MODELS == {}

    def test_config_change_rebuilds_client(self, tmp_path):
        (tmp_path / "a.gguf").write_bytes(b"a")
        (tmp_path / "b.gguf").write_bytes(b"b")
        first = RerankClient.from_config(
            RerankConfig(provider="local", model_path=str(tmp_path / "a.gguf"))
        )
        second = RerankClient.from_config(
            RerankConfig(provider="local", model_path=str(tmp_path / "b.gguf"))
        )
        assert first._resolved_model_path != second._resolved_model_path


class TestModelResolution:
    def test_explicit_model_path_missing_raises(self, tmp_path):
        missing = tmp_path / "nope.gguf"
        with pytest.raises(ValueError, match="not found"):
            LocalRerankClient(model_path=str(missing))

    def test_cached_model_sha256_mismatch_raises(self, tmp_path):
        cache_dir = tmp_path / "models"
        cache_dir.mkdir()
        filename = LOCAL_RERANK_MODEL_SPECS[DEFAULT_LOCAL_RERANK_MODEL].filename
        (cache_dir / filename).write_bytes(b"corrupted bytes")

        with pytest.raises(ValueError, match="sha256 mismatch"):
            LocalRerankClient(cache_dir=str(cache_dir))

    def test_download_verifies_sha256_and_loads(self, monkeypatch, tmp_path):
        _stub_llama(monkeypatch)
        content = b"stub gguf payload"
        spec = LOCAL_RERANK_MODEL_SPECS[DEFAULT_LOCAL_RERANK_MODEL]
        monkeypatch.setitem(
            LOCAL_RERANK_MODEL_SPECS,
            DEFAULT_LOCAL_RERANK_MODEL,
            type(spec)(
                model_name=spec.model_name,
                filename=spec.filename,
                download_url="https://example.invalid/model.gguf",
                sha256=hashlib.sha256(content).hexdigest(),
            ),
        )

        def _fake_get(url, stream=True, timeout=(10, 300)):
            assert url == "https://example.invalid/model.gguf"
            assert stream is True
            return _FakeResponse(content)

        monkeypatch.setattr(
            "openviking.models.rerank.local_rerank.requests.get", _fake_get
        )

        cache_dir = tmp_path / "models"
        client = LocalRerankClient(cache_dir=str(cache_dir))
        scores = client.rerank_batch("q", ["d1", "d2"])

        downloaded = cache_dir / spec.filename
        assert downloaded.read_bytes() == content
        assert scores == [1.24, 1.24]
        assert _FakeLlama.inputs == ["q</s></s>d1", "q</s></s>d2"]

    def test_download_sha256_mismatch_raises_and_cleans_part_file(
        self, monkeypatch, tmp_path
    ):
        spec = LOCAL_RERANK_MODEL_SPECS[DEFAULT_LOCAL_RERANK_MODEL]
        monkeypatch.setitem(
            LOCAL_RERANK_MODEL_SPECS,
            DEFAULT_LOCAL_RERANK_MODEL,
            type(spec)(
                model_name=spec.model_name,
                filename=spec.filename,
                download_url="https://example.invalid/model.gguf",
                sha256="0" * 64,
            ),
        )
        monkeypatch.setattr(
            "openviking.models.rerank.local_rerank.requests.get",
            lambda url, stream=True, timeout=(10, 300): _FakeResponse(b"corrupted"),
        )

        cache_dir = tmp_path / "models"
        client = LocalRerankClient(cache_dir=str(cache_dir))
        with pytest.raises(ValueError, match="sha256 mismatch"):
            client.rerank_batch("q", ["d"])
        assert not (cache_dir / spec.filename).exists()
        assert not (cache_dir / (spec.filename + ".part")).exists()


class TestLazyLoadAndScoring:
    def test_lazy_load_on_first_use(self, monkeypatch, tmp_path):
        _stub_llama(monkeypatch)
        model_path = tmp_path / "model.gguf"
        model_path.write_bytes(b"gguf")

        client = LocalRerankClient(model_path=str(model_path))
        assert _FakeLlama.init_kwargs == []

        scores = client.rerank_batch("query", ["doc one", "doc two"])
        assert scores == [1.24, 1.24]
        assert len(_FakeLlama.init_kwargs) == 1
        assert _FakeLlama.init_kwargs[0]["model_path"] == str(model_path.resolve())
        assert _FakeLlama.init_kwargs[0]["pooling_type"] == 4
        assert _FakeLlama.inputs == [
            "query</s></s>doc one",
            "query</s></s>doc two",
        ]

    def test_resident_model_shared_across_clients(self, monkeypatch, tmp_path):
        _stub_llama(monkeypatch)
        model_path = tmp_path / "model.gguf"
        model_path.write_bytes(b"gguf")

        first = LocalRerankClient(model_path=str(model_path))
        first.rerank_batch("q", ["d"])
        second = LocalRerankClient(model_path=str(model_path))
        second.rerank_batch("q", ["d"])

        assert len(_FakeLlama.init_kwargs) == 1

    def test_scoring_failure_returns_none(self, monkeypatch, tmp_path):
        model_path = tmp_path / "model.gguf"
        model_path.write_bytes(b"gguf")

        def _boom(self, payload):
            raise RuntimeError("inference failed")

        failing = type("FailingLlama", (_FakeLlama,), {"create_embedding": _boom})
        monkeypatch.setattr(
            "openviking.models.rerank.local_rerank.importlib.import_module",
            lambda _name: SimpleNamespace(Llama=failing),
        )
        client = LocalRerankClient(model_path=str(model_path))
        assert client.rerank_batch("q", ["d"]) is None

    def test_empty_documents_returns_empty(self):
        client = LocalRerankClient.__new__(LocalRerankClient)
        assert client.rerank_batch("q", []) == []


@pytest.mark.skipif(not REAL_MODEL_PATH.exists(), reason="bge-reranker GGUF not cached")
@pytest.mark.skipif(
    importlib.util.find_spec("llama_cpp") is None,
    reason="llama-cpp-python not installed",
)
class TestRealModelOptIn:
    def test_relevant_document_scores_above_irrelevant(self):
        client = LocalRerankClient()
        scores = client.rerank_batch(
            "如何申请退款",
            [
                "收到商品后七天内可以在订单页申请全额退款。",
                "今天天气很好，适合出门散步。",
            ],
        )
        assert scores is not None
        assert scores[0] > scores[1]


# keep flake8 quiet about unused imports used only indirectly
_ = (MagicMock, patch)
