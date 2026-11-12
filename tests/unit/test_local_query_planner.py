# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Tests for the local GGUF query planner client (stubbed llama binding by default)."""

import hashlib
import importlib.util
from types import SimpleNamespace

import pytest

from openviking.models.query_planner.local_query_planner import (
    _RESIDENT_MODELS,
    DEFAULT_LOCAL_QUERY_PLANNER_MODEL,
    LOCAL_QUERY_PLANNER_MODEL_SPECS,
    LocalQueryPlannerClient,
    get_local_query_planner_cache_path,
)
from openviking_cli.utils.config.vlm_config import QueryPlannerConfig

REAL_MODEL_PATH = get_local_query_planner_cache_path(DEFAULT_LOCAL_QUERY_PLANNER_MODEL)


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
    reply = '{"queries": [], "reasoning": "ok"}'

    def __init__(self, **kwargs):
        self.__class__.init_kwargs.append(kwargs)

    def create_chat_completion(self, messages):
        self.__class__.inputs.append(messages)
        return {"choices": [{"message": {"role": "assistant", "content": self.__class__.reply}}]}


@pytest.fixture(autouse=True)
def _reset_state():
    _FakeLlama.init_kwargs = []
    _FakeLlama.inputs = []
    _FakeLlama.reply = '{"queries": [], "reasoning": "ok"}'
    _RESIDENT_MODELS.clear()


def _stub_llama(monkeypatch):
    monkeypatch.setattr(
        "openviking.models.query_planner.local_query_planner.importlib.import_module",
        lambda _name: SimpleNamespace(Llama=_FakeLlama),
    )


class TestLocalProviderOptIn:
    def test_unconfigured_planner_falls_back_to_vlm(self):
        config = QueryPlannerConfig()
        assert config.provider is None
        assert config._has_any_config() is False

    def test_local_provider_alone_enables_planner(self):
        config = QueryPlannerConfig(provider="local")
        assert config._has_any_config() is True
        # Known planner model id feeds the built-in prompt mapping.
        assert config.model == DEFAULT_LOCAL_QUERY_PLANNER_MODEL

    def test_vlm_section_rejects_local_provider(self):
        from openviking_cli.utils.config.vlm_config import VLMConfig

        with pytest.raises(ValueError, match="query_planner section"):
            VLMConfig(provider="local")

    def test_remote_provider_keeps_vlm_semantics(self):
        # Existing remote planner providers (e.g. litellm) stay valid.
        config = QueryPlannerConfig(provider="litellm", model="ollama/qwen3.5:4b")
        assert config.get_vlm_instance() is not None
        # provider='openai' without api_key/model still fails validation.
        with pytest.raises(ValueError):
            QueryPlannerConfig(provider="openai")

    def test_dispatches_to_local_client_and_stays_lazy(self):
        config = QueryPlannerConfig(provider="local")
        client = config.get_vlm_instance()
        assert isinstance(client, LocalQueryPlannerClient)
        assert client.provider == "local"
        assert client.model == DEFAULT_LOCAL_QUERY_PLANNER_MODEL
        # Lazy: constructing the client must not load llama_cpp.
        assert client._llama is None
        assert _RESIDENT_MODELS == {}

    def test_explicit_model_path_overrides_cache(self, tmp_path):
        model_path = tmp_path / "custom.gguf"
        model_path.write_bytes(b"gguf")
        client = QueryPlannerConfig(provider="local", model_path=str(model_path))
        client = client.get_vlm_instance()
        assert client._resolved_model_path == model_path.resolve()

    def test_config_resource_keeps_planner_subclass(self):
        # Resource creation must not flatten QueryPlannerConfig to VLMConfig or
        # provider='local' dispatch is lost after hot-reload.
        config = QueryPlannerConfig(provider="local")
        resource_config = type(config).model_validate(config.model_dump(mode="python"))
        assert isinstance(resource_config, QueryPlannerConfig)
        assert resource_config.provider == "local"
        assert resource_config.model == DEFAULT_LOCAL_QUERY_PLANNER_MODEL


class TestModelResolution:
    def test_explicit_model_path_missing_raises(self, tmp_path):
        missing = tmp_path / "nope.gguf"
        with pytest.raises(ValueError, match="not found"):
            LocalQueryPlannerClient(model_path=str(missing))

    def test_cached_sha256_mismatch_raises(self, tmp_path):
        cache_dir = tmp_path / "models"
        cache_dir.mkdir()
        filename = LOCAL_QUERY_PLANNER_MODEL_SPECS[DEFAULT_LOCAL_QUERY_PLANNER_MODEL].filename
        (cache_dir / filename).write_bytes(b"corrupted bytes")

        with pytest.raises(ValueError, match="sha256 mismatch"):
            LocalQueryPlannerClient(cache_dir=str(cache_dir))

    def test_download_verifies_sha_and_generates(self, monkeypatch, tmp_path):
        _stub_llama(monkeypatch)
        content = b"stub gguf payload"
        spec = LOCAL_QUERY_PLANNER_MODEL_SPECS[DEFAULT_LOCAL_QUERY_PLANNER_MODEL]
        monkeypatch.setitem(
            LOCAL_QUERY_PLANNER_MODEL_SPECS,
            DEFAULT_LOCAL_QUERY_PLANNER_MODEL,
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
            "openviking.models.query_planner.local_query_planner.requests.get",
            _fake_get,
        )

        cache_dir = tmp_path / "models"
        client = LocalQueryPlannerClient(cache_dir=str(cache_dir))
        response = client.get_completion("hello")

        downloaded = cache_dir / spec.filename
        assert downloaded.read_bytes() == content
        assert response == '{"queries": [], "reasoning": "ok"}'
        assert _FakeLlama.inputs == [[{"role": "user", "content": "hello"}]]

    def test_download_sha_mismatch_raises_and_cleans_up(self, monkeypatch, tmp_path):
        spec = LOCAL_QUERY_PLANNER_MODEL_SPECS[DEFAULT_LOCAL_QUERY_PLANNER_MODEL]
        monkeypatch.setitem(
            LOCAL_QUERY_PLANNER_MODEL_SPECS,
            DEFAULT_LOCAL_QUERY_PLANNER_MODEL,
            type(spec)(
                model_name=spec.model_name,
                filename=spec.filename,
                download_url="https://example.invalid/model.gguf",
                sha256="0" * 64,
            ),
        )
        monkeypatch.setattr(
            "openviking.models.query_planner.local_query_planner.requests.get",
            lambda url, stream=True, timeout=(10, 300): _FakeResponse(b"corrupted"),
        )

        cache_dir = tmp_path / "models"
        client = LocalQueryPlannerClient(cache_dir=str(cache_dir))
        with pytest.raises(ValueError, match="sha256 mismatch"):
            client.get_completion("hello")
        assert not (cache_dir / spec.filename).exists()
        assert not (cache_dir / (spec.filename + ".part")).exists()


class TestLazyLoadAndGeneration:
    def test_lazy_load_on_first_use(self, monkeypatch, tmp_path):
        _stub_llama(monkeypatch)
        model_path = tmp_path / "model.gguf"
        model_path.write_bytes(b"gguf")

        client = LocalQueryPlannerClient(model_path=str(model_path))
        assert _FakeLlama.init_kwargs == []

        response = client.get_completion("plan this")
        assert _FakeLlama.init_kwargs == [
            {"model_path": str(model_path.resolve()), "verbose": False, "n_ctx": 4096}
        ]
        assert response == '{"queries": [], "reasoning": "ok"}'
        assert _FakeLlama.inputs == [[{"role": "user", "content": "plan this"}]]

    def test_resident_model_shared_across_clients(self, monkeypatch, tmp_path):
        _stub_llama(monkeypatch)
        model_path = tmp_path / "model.gguf"
        model_path.write_bytes(b"gguf")

        first = LocalQueryPlannerClient(model_path=str(model_path))
        first.get_completion("q1")
        second = LocalQueryPlannerClient(model_path=str(model_path))
        second.get_completion("q2")

        assert len(_FakeLlama.init_kwargs) == 1

    def test_generation_failure_raises(self, monkeypatch, tmp_path):
        model_path = tmp_path / "model.gguf"
        model_path.write_bytes(b"gguf")

        def _boom(self, messages):
            raise RuntimeError("inference failed")

        failing = type("FailingLlama", (_FakeLlama,), {"create_chat_completion": _boom})
        monkeypatch.setattr(
            "openviking.models.query_planner.local_query_planner.importlib.import_module",
            lambda _name: SimpleNamespace(Llama=failing),
        )
        client = LocalQueryPlannerClient(model_path=str(model_path))
        with pytest.raises(ValueError, match="generation failed"):
            client.get_completion("q")

    def test_async_completion_matches_sync(self, monkeypatch, tmp_path):
        import asyncio

        _stub_llama(monkeypatch)
        model_path = tmp_path / "model.gguf"
        model_path.write_bytes(b"gguf")

        client = LocalQueryPlannerClient(model_path=str(model_path))
        response = asyncio.run(client.get_completion_async("async prompt"))
        assert response == '{"queries": [], "reasoning": "ok"}'
        assert _FakeLlama.inputs == [[{"role": "user", "content": "async prompt"}]]


class TestPromptMappingRecognizesLocalModel:
    def test_local_model_resolves_sft_prompt(self):
        from openviking.retrieve.intent_analyzer import (
            DEFAULT_INTENT_ANALYSIS_PROMPT,
            QUERY_PLANNER_PROMPT_BY_MODEL,
            resolve_intent_analysis_prompt_id,
        )

        handle = SimpleNamespace(model=DEFAULT_LOCAL_QUERY_PLANNER_MODEL)
        resolved = resolve_intent_analysis_prompt_id(handle)
        assert resolved != DEFAULT_INTENT_ANALYSIS_PROMPT
        assert resolved == QUERY_PLANNER_PROMPT_BY_MODEL[DEFAULT_LOCAL_QUERY_PLANNER_MODEL]

    def test_unmapped_model_keeps_default_prompt(self):
        from openviking.retrieve.intent_analyzer import (
            DEFAULT_INTENT_ANALYSIS_PROMPT,
            resolve_intent_analysis_prompt_id,
        )

        handle = SimpleNamespace(model="some-other-model")
        assert resolve_intent_analysis_prompt_id(handle) == DEFAULT_INTENT_ANALYSIS_PROMPT


@pytest.mark.skipif(not REAL_MODEL_PATH.exists(), reason="planner GGUF not cached")
@pytest.mark.skipif(
    importlib.util.find_spec("llama_cpp") is None,
    reason="llama-cpp-python not installed",
)
class TestRealModelOptIn:
    def test_chitchat_returns_no_queries_and_knowledge_returns_plan(self):
        from openviking.prompts.manager import PromptManager
        from openviking.retrieve.intent_analyzer import resolve_intent_analysis_prompt_id
        from openviking_cli.utils.llm import parse_json_from_response

        prompt_id = resolve_intent_analysis_prompt_id(
            SimpleNamespace(model=DEFAULT_LOCAL_QUERY_PLANNER_MODEL)
        )
        manager = PromptManager(templates_dir=PromptManager._get_bundled_templates_dir())
        client = LocalQueryPlannerClient()

        def _plan(current_message: str):
            rendered = manager.render(
                prompt_id,
                {
                    "compression_summary": "",
                    "recent_messages": "",
                    "current_message": current_message,
                    "context_type": "",
                    "target_abstract": "",
                },
            )
            return parse_json_from_response(client.get_completion(rendered))

        chitchat = _plan("今天心情不错，随便聊聊")
        assert chitchat is not None
        assert chitchat.get("queries") == []

        plan = _plan("OpenViking 怎么配置本地 rerank？")
        assert plan is not None
        assert len(plan.get("queries", [])) > 0
