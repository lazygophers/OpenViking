"""File watcher: external ov.conf edits hot-reload through the same path.

Tests drive the watcher the server wires up: a polling loop over the file that
delegates every stable change to ``hot_reload.reload_config_file``.
"""

import asyncio
import json
import os
import tempfile
from contextlib import suppress

import pytest

from openviking.config import ScopeKind, hot_reload
from openviking.config.binding import manager_over_source
from openviking.config.config_file import read_config_file, save_config_file
from openviking.config.file_watcher import watch_config_file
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


async def _watch(path, results, errors):
    async def on_change():
        try:
            results.append(await hot_reload.reload_config_file())
        except Exception as exc:  # the server wrapper logs; the loop keeps running
            errors.append(exc)

    return asyncio.create_task(
        watch_config_file(on_change, path, interval=0.01, debounce=0.05)
    )


async def _wait_until(condition, timeout=2.0):
    for _ in range(int(timeout / 0.01)):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached within timeout")


async def _stop(task):
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


async def test_external_edit_applies_without_restart(ov_conf):
    path, raw = ov_conf
    results, errors = [], []
    task = await _watch(path, results, errors)
    try:
        await asyncio.sleep(0.1)  # baseline hash captured
        raw["vlm"]["temperature"] = 0.9
        path.write_text(json.dumps(raw))
        await _wait_until(lambda: bool(results))
        assert errors == []
        assert "vlm.temperature" in results[0]["applied"]
        assert get_openviking_config().vlm.temperature == 0.9
    finally:
        await _stop(task)


async def test_partial_then_final_write_reloads_final_content_once(ov_conf):
    path, raw = ov_conf
    results, errors = [], []
    task = await _watch(path, results, errors)
    try:
        await asyncio.sleep(0.1)
        raw["vlm"]["temperature"] = 0.7
        path.write_text(json.dumps(raw))  # first (already valid) write
        raw["vlm"]["temperature"] = 0.8
        path.write_text(json.dumps(raw))  # final write inside the debounce window
        fd, tmp = tempfile.mkstemp(prefix="ov.conf.", dir=path.parent)
        with os.fdopen(fd, "w") as handle:
            json.dump(raw, handle)
        os.replace(tmp, path)  # atomic replace of the same final content
        await _wait_until(lambda: len(results) >= 1)
        await asyncio.sleep(0.3)  # let further polls run; no extra reload may land
        assert errors == []
        assert len(results) == 1
        assert get_openviking_config().vlm.temperature == 0.8
    finally:
        await _stop(task)


async def test_studio_save_echo_does_not_reload_again(ov_conf):
    path, raw = ov_conf
    manager = manager_over_source(MemoryConfigSource(), base_config=get_openviking_config())
    await manager.initialize()
    calls = []

    async def recorder(event):
        calls.append(event)

    manager.add_update_consumer(scope=ScopeKind.CLUSTER, sections={"vlm"}, consumer=recorder)
    results, errors = [], []
    task = await _watch(path, results, errors)
    try:
        await asyncio.sleep(0.1)
        raw["vlm"]["temperature"] = 0.6
        save_config_file(json.dumps(raw), read_config_file()["revision"])
        assert "vlm.temperature" in (await hot_reload.reload_config_file(manager=manager))[
            "applied"
        ]
        assert len(calls) == 1
        await asyncio.sleep(0.5)  # watcher polls the changed file; the echo dedupes
        assert errors == []
        assert len(results) == 1  # reload ran but was skipped by the revision check
        assert results[0]["applied"] == []
        assert len(calls) == 1
    finally:
        await _stop(task)


async def test_invalid_json_does_not_apply_and_error_is_exposed(ov_conf):
    path, raw = ov_conf
    results, errors = [], []
    task = await _watch(path, results, errors)
    try:
        await asyncio.sleep(0.1)
        path.write_text('{"vlm": {"temperature": ')
        await _wait_until(lambda: bool(errors))
        assert get_openviking_config().vlm.temperature == 0.4
        assert hot_reload.status()["reload_error"]
        raw["vlm"]["temperature"] = 0.5
        path.write_text(json.dumps(raw))
        await _wait_until(lambda: bool(results))
        assert "vlm.temperature" in results[0]["applied"]
        assert get_openviking_config().vlm.temperature == 0.5
        assert hot_reload.status()["reload_error"] is None
    finally:
        await _stop(task)
