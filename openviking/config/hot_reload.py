# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Apply ov.conf changes to the running server without a restart.

``reload_config_file`` loads the file, validates it exactly like startup (CLI
overrides and ``$VAR`` expansion included), diffs it field by field against the
active file, swaps the process-wide config and publishes the change through the
runtime config manager's consumers. A failed validation leaves the active
config untouched and is reported by ``status``. Fields whose schema carries
``RESTART_FLAG`` only apply after a restart and are listed as pending.
"""

from __future__ import annotations

import json
import os

from openviking.config.config_file import _path, _read, _revision, _validate, config_schema
from openviking_cli.utils.config import get_openviking_config, set_openviking_config
from openviking_cli.utils.config.open_viking_config import OpenVikingConfigSingleton
from openviking_cli.utils.config.runtime_field import RESTART_REQUIRED_KEY

# JSON Schema extension (Pydantic json_schema_extra) marking a restart-only field.
RESTART_FLAG = RESTART_REQUIRED_KEY

# Process-local: a restart starts from an empty state, which clears pending fields.
# shortcut: unsynchronized; callers serialize reloads (Studio saves hold the restart lock).
_state: dict = {}


def _view(content: str, server_overrides: dict | None) -> dict:
    from openviking.server.config import ServerConfig

    config = _validate(content, server_overrides)
    server = json.loads(os.path.expandvars(content.lstrip("\ufeff"))).get("server") or {}
    server_config = ServerConfig.model_validate(server).model_copy(update=server_overrides or {})
    return {**config.model_dump(mode="json"), "server": server_config.model_dump(mode="json")}


def _diff(old, new, prefix: str = "") -> list[str]:
    if isinstance(old, dict) and isinstance(new, dict):
        return [
            path
            for key in sorted(old.keys() | new.keys())
            for path in _diff(old.get(key), new.get(key), f"{prefix}{key}.")
        ]
    return [] if old == new else [prefix[:-1]]


def _resolve(schema: dict, node):
    while isinstance(node, dict):
        if node.get(RESTART_FLAG):
            return node
        if "$ref" in node:
            node = schema["$defs"].get(node["$ref"].rsplit("/", 1)[-1])
            continue
        branch = next((b for b in node.get("anyOf", []) if "$ref" in b or "properties" in b), None)
        if branch is None:
            return node
        node = branch
    return {}


def _restart_only(path: str) -> bool:
    schema = config_schema()
    node = schema
    for key in path.split("."):
        node = _resolve(schema, (_resolve(schema, node).get("properties") or {}).get(key))
        if node.get(RESTART_FLAG):
            return True
    return False


def _startup_view(server_overrides: dict | None) -> dict:
    if "startup" not in _state:
        content = OpenVikingConfigSingleton.get_config_file_content()
        _state["startup"] = (
            _view(content.decode("utf-8-sig"), server_overrides)
            if content is not None
            else {**get_openviking_config().model_dump(mode="json"), "server": {}}
        )
    return _state["startup"]


def status() -> dict:
    """Restart-pending fields and the last reload error, for the config read API."""
    return {
        "restart_pending": list(_state.get("restart_pending", [])),
        "reload_error": _state.get("error"),
    }


async def reload_config_file(
    server_overrides: dict | None = None,
    manager=None,
    agent_evolution_override=None,
) -> dict:
    """Apply the current ov.conf; return applied, restart-pending and failed-consumer lists.

    ``agent_evolution_override`` re-applies the ``server.agent_evolution`` value the
    service captured at startup (``OpenVikingService.set_agent_evolution_config``) on
    top of the file config, so replacing the base config does not drop the overlay.
    """
    startup = _startup_view(server_overrides)
    try:
        data, content, config = _read(_path(), server_overrides)
        view = _view(content, server_overrides)
    except (ValueError, OSError) as exc:
        _state["error"] = str(exc)
        raise
    revision = _revision(data)
    active_revision = _state.get("revision") or OpenVikingConfigSingleton.get_config_file_revision()
    if revision == active_revision:
        _state["error"] = None
        return {
            "applied": [],
            "restart_pending": status()["restart_pending"],
            "failed_consumers": [],
        }
    changed = _diff(_state.get("view", startup), view)
    failures = []
    if manager is None:
        set_openviking_config(config)
    else:
        if agent_evolution_override is not None:
            config = config.model_copy(
                update={"agent_evolution": agent_evolution_override.model_copy(deep=True)}
            )
        failures = (await manager.replace_base_config(config)).failures
    _apply_server_config(view, changed)
    _state.update(
        revision=revision,
        view=view,
        error=None,
        restart_pending=[path for path in _diff(startup, view) if _restart_only(path)],
    )
    return {
        "applied": [path for path in changed if not _restart_only(path)],
        "restart_pending": status()["restart_pending"],
        "failed_consumers": [{"name": name, "error": error} for name, error in failures],
    }


def _apply_server_config(view: dict, changed: list[str]) -> None:
    """Copy changed hot ``server.*`` fields onto the running ``ServerConfig`` in place.

    ``app.state.config`` and ``dependencies._server_config`` hold the same object
    (server/app.py ``create_app``), so mutating it keeps every reference live.
    Restart-only server fields keep their startup values until a restart; in a
    hot section with flagged subfields (``user_config_defaults``), only the
    flagged subfield keeps its startup value.
    """
    from openviking.server.config import ServerConfig
    from openviking.server.dependencies import get_server_config

    live = get_server_config()
    if live is None or not view.get("server"):
        return
    new_server = ServerConfig.model_validate(view["server"])
    for path in changed:
        if not path.startswith("server."):
            continue
        key, _, sub = path[len("server.") :].partition(".")
        if _restart_only(f"server.{key}"):
            continue
        value = getattr(new_server, key)
        # Keep startup values of flagged subfields (e.g. user_config_defaults.
        # memory_policy) until restart, even when a hot sibling triggers the copy.
        section = getattr(live, key, None)
        if section is not None:
            for name in type(section).model_fields:
                if _restart_only(f"server.{key}.{name}"):
                    setattr(value, name, getattr(section, name))
        setattr(live, key, value)
