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
