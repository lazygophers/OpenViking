"""Hot reload: an ov.conf save takes effect in the running server.

Tests drive the public seam a Studio save uses: write the file with
``save_config_file`` and apply it with ``reload_config_file``.
"""

import copy
import json

import pytest

from openviking.config import ScopeKind, hot_reload
from openviking.config.binding import manager_over_source
from openviking.config.config_file import config_schema, read_config_file, save_config_file
from openviking.config.source import MemoryConfigSource
from openviking_cli.utils.config import get_openviking_config
from openviking_cli.utils.config.open_viking_config import OpenVikingConfigSingleton


@pytest.fixture
def ov_conf(tmp_path, monkeypatch):
    raw = {
        "vlm": {
            "model": "gpt-4o",
            "provider": "openai",
            "api_key": "dummy-review-key",
            "temperature": 0.4,
        },
        "storage": {"workspace": str(tmp_path / "data")},
    }
    path = tmp_path / "ov.conf"
    path.write_text(json.dumps(raw))
    for name in ("_instance", "_config_file", "_config_file_revision", "_config_file_content"):
        monkeypatch.setattr(OpenVikingConfigSingleton, name, None)
    OpenVikingConfigSingleton.initialize(config_path=str(path))
    monkeypatch.setattr(hot_reload, "_state", {})
    return path, raw


def _save(raw: dict) -> None:
    save_config_file(json.dumps(raw), read_config_file()["revision"])


async def _manager():
    manager = manager_over_source(MemoryConfigSource(), base_config=get_openviking_config())
    await manager.initialize()
    return manager


async def test_save_applies_field_to_running_config_without_restart(ov_conf):
    _, raw = ov_conf
    raw["vlm"]["temperature"] = 0.9
    _save(raw)
    result = await hot_reload.reload_config_file()
    assert "vlm.temperature" in result["applied"]
    assert result["restart_pending"] == []
    assert result["failed_consumers"] == []
    assert get_openviking_config().vlm.temperature == 0.9
    assert hot_reload.status() == {"restart_pending": [], "reload_error": None}


async def test_consumers_switch_and_failures_are_listed_without_rollback(ov_conf):
    _, raw = ov_conf
    manager = await _manager()
    seen = []

    async def broken(event):
        raise RuntimeError("endpoint unreachable")

    async def recorder(event):
        seen.append(event.new_config.vlm.temperature)

    manager.add_update_consumer(scope=ScopeKind.CLUSTER, sections={"vlm"}, consumer=broken)
    manager.add_update_consumer(scope=ScopeKind.CLUSTER, sections={"vlm"}, consumer=recorder)
    raw["vlm"]["temperature"] = 0.7
    _save(raw)
    result = await hot_reload.reload_config_file(manager=manager)
    assert [item["error"] for item in result["failed_consumers"]] == ["endpoint unreachable"]
    assert result["failed_consumers"][0]["name"].endswith("broken")
    assert seen == [0.7]
    assert get_openviking_config().vlm.temperature == 0.7


async def test_duplicate_trigger_reloads_once(ov_conf):
    _, raw = ov_conf
    manager = await _manager()
    calls = []

    async def recorder(event):
        calls.append(event)

    manager.add_update_consumer(scope=ScopeKind.CLUSTER, sections={"vlm"}, consumer=recorder)
    raw["vlm"]["temperature"] = 0.8
    _save(raw)
    first = await hot_reload.reload_config_file(manager=manager)
    second = await hot_reload.reload_config_file(manager=manager)
    assert "vlm.temperature" in first["applied"]
    assert second["applied"] == []
    assert len(calls) == 1


async def test_restart_only_change_is_pending_until_reverted(ov_conf, monkeypatch):
    _, raw = ov_conf
    schema = copy.deepcopy(config_schema())
    schema["properties"]["server"]["properties"]["port"][hot_reload.RESTART_FLAG] = True
    monkeypatch.setattr(hot_reload, "config_schema", lambda: schema)
    raw["server"] = {"port": 1934}
    raw["vlm"]["temperature"] = 0.6
    _save(raw)
    result = await hot_reload.reload_config_file()
    assert result["restart_pending"] == ["server.port"]
    assert "server.port" not in result["applied"]
    assert "vlm.temperature" in result["applied"]
    assert hot_reload.status()["restart_pending"] == ["server.port"]
    raw["server"] = {"port": 1933}
    _save(raw)
    assert (await hot_reload.reload_config_file())["restart_pending"] == []
    assert hot_reload.status()["restart_pending"] == []


def _restart_only_paths(schema: dict) -> set[str]:
    def resolve(node):
        if "$ref" in node:
            return node["$ref"], schema["$defs"][node["$ref"].rsplit("/", 1)[-1]]
        branch = next((b for b in node.get("anyOf", []) if "$ref" in b), None)
        return resolve(branch) if branch else (None, node)

    def walk(node, prefix, seen=frozenset()):
        ref, target = resolve(node)
        if ref and ref in seen:  # recursive definitions
            return
        for key, prop in (target.get("properties") or {}).items():
            path = f"{prefix}{key}"
            if prop.get(hot_reload.RESTART_FLAG):
                yield path
            else:
                yield from walk(prop, f"{path}.", seen | ({ref} if ref else frozenset()))

    return set(walk(schema, ""))


# Audit result (ticket 03): fields whose consumers capture the value at startup.
# The `rerank` and `log` sections were audited restart-only but became hot when
# their consumers registered update consumers (config/consumers.py, ticket 05).
AUDITED_RESTART_ONLY = {
    "default_account",
    "default_user",
    "service_name",
    "storage",
    "embedding.max_concurrent",
    "vlm.max_concurrent",
    # query_planner.max_concurrent is read per request (config/vlm.py) and is hot;
    # it no longer carries the restart flag inherited via VLMConfig (ticket 13).
    "rules",
    "retrieval.enable_intent",
    "retrieval.recall_intent_timeout_s",
    "retrieval.apply_rerank_to_context",
    "grep",
    "glob",
    "encryption",
    "git",
    "queue_workers.external_parse.max_concurrent",
    "queue_workers.add_resource.max_concurrent",
    "queue_workers.reindex.max_concurrent",
    "queue_workers.session_commit.max_concurrent",
    "queue_workers.external_task.max_concurrent",
    "compile_api",
    "gateway",
    "enable_watch_scheduler",
    "watch_leader_provider",
    "reconcile_system_assets_on_startup",
    "memory.session_auto_commit",
    "expiry",
    "oauth",
    "prompts.templates_dir",
    "runtime_config",
}


def test_schema_flags_exactly_the_audited_restart_only_fields():
    flagged = _restart_only_paths(config_schema())
    assert {p for p in flagged if not p.startswith("server.")} == AUDITED_RESTART_ONLY


# Audit result (ticket 03): server.* fields whose consumers capture the value at
# startup (bootstrap/app create_app, auth plugin initialize, session-service
# setters). Hot server fields (public_base_url, upload_signed_ttl_seconds,
# temp_upload.*, user_config_defaults.add_targets.*, profile_enabled) are read
# per request from the live ServerConfig and stay unflagged.
AUDITED_SERVER_RESTART_ONLY = {
    "server.host",
    "server.port",
    "server.workers",
    "server.executor_threads",
    "server.timeout_keep_alive",
    "server.auth_mode",
    "server.root_api_key",
    "server.oidc",
    "server.ldap",
    "server.cors_origins",
    "server.with_bot",
    "server.bot_api_url",
    "server.encryption_enabled",
    "server.api_key_hashing_enabled",
    "server.api_key_watch_enabled",
    "server.api_key_watch_interval_seconds",
    "server.account_store",
    "server.trusted_identity_flush_interval_seconds",
    "server.trusted_identity_pending_max_size",
    "server.observability",
    "server.usage_reporter",
    "server.ttl_adapter",
    "server.agent_evolution",
    "server.tool_output_externalization",
    "server.user_config_defaults.memory_policy",
    "server.user_config_defaults.auto_commit_policy",
}


def test_schema_flags_exactly_the_audited_server_restart_only_fields():
    flagged = {p for p in _restart_only_paths(config_schema()) if p.startswith("server.")}
    assert flagged == AUDITED_SERVER_RESTART_ONLY


async def test_hot_server_fields_apply_in_place_and_restart_fields_do_not(ov_conf, monkeypatch):
    from openviking.server import dependencies
    from openviking.server.config import ServerConfig

    _, raw = ov_conf
    live = ServerConfig()
    monkeypatch.setattr(dependencies, "_server_config", live)
    raw["server"] = {
        "public_base_url": "https://example.com",
        "port": 2000,
        "temp_upload": {"ttl_seconds": 120},
        "user_config_defaults": {
            "add_targets": {"resource_uri": "viking://resources/shared-target"},
            "memory_policy": {"memory_types": ["self"]},
        },
    }
    raw["vlm"]["temperature"] = 0.9
    _save(raw)
    result = await hot_reload.reload_config_file()
    # Per-request readers (mcp_endpoint, resources router, TempUploadStore,
    # user_config defaults) see the hot values on the same object.
    assert live.public_base_url == "https://example.com"
    assert live.temp_upload.ttl_seconds == 120
    assert live.user_config_defaults.add_targets.resource_uri == "viking://resources/shared-target"
    # Restart-only fields keep their startup values.
    assert live.port == 1933
    assert live.user_config_defaults.memory_policy is None
    assert result["restart_pending"] == [
        "server.port",
        "server.user_config_defaults.memory_policy",
    ]
    assert "server.public_base_url" in result["applied"]
    assert "server.temp_upload.ttl_seconds" in result["applied"]
    assert "server.port" not in result["applied"]


async def test_audited_restart_only_change_is_pending_and_hot_change_applies(ov_conf, tmp_path):
    _, raw = ov_conf
    raw["storage"]["workspace"] = str(tmp_path / "moved")
    raw["retrieval"] = {"recall_rewrite_timeout_s": 7.5}
    _save(raw)
    result = await hot_reload.reload_config_file()
    # Derived storage paths (agfs.path, vectordb.path) follow the workspace.
    assert "storage.workspace" in result["restart_pending"]
    assert all(path.startswith("storage.") for path in result["restart_pending"])
    assert not any(path.startswith("storage.") for path in result["applied"])
    assert "retrieval.recall_rewrite_timeout_s" in result["applied"]
    assert get_openviking_config().retrieval.recall_rewrite_timeout_s == 7.5


async def test_reload_preserves_startup_agent_evolution_overlay(ov_conf):
    # Startup overlays server.agent_evolution onto the runtime-config base
    # (service/core.py _init_runtime_config_manager); a reload of the file config
    # (top-level agent_evolution) must not drop that overlay.
    from openviking_cli.utils.config.agent_evolution_config import AgentEvolutionConfig

    _, raw = ov_conf
    raw["agent_evolution"] = {"enabled": False}
    raw["server"] = {"agent_evolution": {"enabled": True}}
    raw["vlm"]["temperature"] = 0.9
    _save(raw)
    base = get_openviking_config().model_copy(
        update={"agent_evolution": AgentEvolutionConfig(enabled=True)}
    )
    manager = manager_over_source(MemoryConfigSource(), base_config=base)
    await manager.initialize()
    result = await hot_reload.reload_config_file(
        manager=manager, agent_evolution_override=AgentEvolutionConfig(enabled=True)
    )
    assert "vlm.temperature" in result["applied"]
    assert manager._base_config.agent_evolution.enabled is True

    # Without the override the file value would clobber the startup overlay.
    bare = manager_over_source(MemoryConfigSource(), base_config=base)
    await bare.initialize()
    raw["vlm"]["temperature"] = 0.8
    _save(raw)
    await hot_reload.reload_config_file(manager=bare)
    assert bare._base_config.agent_evolution.enabled is False


async def test_invalid_file_leaves_running_config_unchanged_and_exposes_error(ov_conf):
    path, raw = ov_conf
    path.write_text('{"vlm": {"temperature": "hot"}}')
    with pytest.raises(ValueError):
        await hot_reload.reload_config_file()
    assert get_openviking_config().vlm.temperature == 0.4
    assert hot_reload.status()["reload_error"]
    raw["vlm"]["temperature"] = 0.5
    path.write_text(json.dumps(raw))
    await hot_reload.reload_config_file()
    assert get_openviking_config().vlm.temperature == 0.5
    assert hot_reload.status()["reload_error"] is None


def test_boolean_secret_named_fields_are_not_password_inputs():
    formats = {}

    def walk(node):
        if isinstance(node, dict):
            for key, prop in (node.get("properties") or {}).items():
                if isinstance(prop, dict):
                    formats.setdefault(key, set()).add(prop.get("format"))
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(config_schema())
    assert formats["forward_api_key"] == {None}
    assert formats["api_key"] == {"password"}


async def test_vlm_model_change_uses_new_model_on_next_call(ov_conf, monkeypatch):
    from openviking.config.vlm import AccountVLMProvider
    from openviking.models.vlm.token_usage import TokenUsageTracker

    clients = []

    class Client:
        def __init__(self, config):
            self.model = config["model"]
            self._token_tracker = TokenUsageTracker()
            clients.append(self)

        async def get_completion_async(self, prompt, max_tokens, **kwargs):
            return f"{self.model}:{max_tokens}"

        def close(self):
            pass

    monkeypatch.setattr("openviking.models.vlm.VLMFactory.create", Client)
    manager = await _manager()
    provider = AccountVLMProvider(manager)
    _, raw = ov_conf

    handle = await provider.get_vlm("acct")
    assert await handle.get_completion_async("p", max_tokens=8) == "gpt-4o:8"

    raw["vlm"]["model"] = "glm-4.6v"
    _save(raw)
    result = await hot_reload.reload_config_file(manager=manager)
    assert "vlm.model" in result["applied"]
    handle = await provider.get_vlm("acct")
    assert await handle.get_completion_async("p", max_tokens=8) == "glm-4.6v:8"


async def test_log_output_change_writes_to_new_path(ov_conf):
    import logging

    from openviking.config.consumers import apply_log_config_change

    path, raw = ov_conf
    manager = await _manager()
    manager.add_update_consumer(
        scope=ScopeKind.CLUSTER, sections={"log"}, consumer=apply_log_config_change
    )
    new_log = path.parent / "reloaded.log"
    raw["log"] = {"output": str(new_log)}
    _save(raw)
    result = await hot_reload.reload_config_file(manager=manager)
    assert "log.output" in result["applied"]
    logging.getLogger("openviking.hot_reload_test").warning("log hot-switch marker")
    assert "log hot-switch marker" in new_log.read_text(encoding="utf-8")

    # Restore the stdout handler so later tests do not log into this tmp file.
    raw.pop("log", None)
    _save(raw)
    await hot_reload.reload_config_file(manager=manager)


async def test_registered_consumers_isolate_failures_and_others_switch(ov_conf, monkeypatch):
    from types import SimpleNamespace

    from openviking.config import consumers
    from openviking.config.consumers import rerank_config_consumer
    from openviking.config.vlm import AccountVLMProvider
    from openviking.models.vlm.token_usage import TokenUsageTracker

    class Client:
        def __init__(self, config):
            self.model = config["model"]
            self._token_tracker = TokenUsageTracker()

        async def get_completion_async(self, prompt, max_tokens, **kwargs):
            return f"{self.model}:{max_tokens}"

        def close(self):
            pass

    monkeypatch.setattr("openviking.models.vlm.VLMFactory.create", Client)
    manager = await _manager()
    provider = AccountVLMProvider(manager)
    fs = SimpleNamespace(rerank_config=None)
    manager.add_update_consumer(
        scope=ScopeKind.CLUSTER,
        sections={"rerank"},
        consumer=rerank_config_consumer(lambda: fs),
    )
    manager.add_update_consumer(
        scope=ScopeKind.CLUSTER,
        sections={"log"},
        consumer=consumers.apply_log_config_change,
    )

    def broken_reconfigure():
        raise RuntimeError("log sink unreachable")

    monkeypatch.setattr(
        "openviking_cli.utils.logger.reconfigure_logging", broken_reconfigure
    )
    _, raw = ov_conf
    raw["vlm"]["model"] = "vlm-hot"
    raw["rerank"] = {"threshold": 0.5}
    raw["log"] = {"level": "ERROR"}
    raw["retrieval"] = {"recall_rewrite_timeout_s": 3.5}
    _save(raw)
    result = await hot_reload.reload_config_file(manager=manager)
    assert [item["name"] for item in result["failed_consumers"]] == [
        "apply_log_config_change"
    ]
    assert result["failed_consumers"][0]["error"] == "log sink unreachable"
    # VLM and rerank consumers already switched; no rollback.
    handle = await provider.get_vlm("acct")
    assert await handle.get_completion_async("p", max_tokens=1) == "vlm-hot:1"
    assert fs.rerank_config.threshold == 0.5
