"""Parser `enabled` switches reject their read entry points (feishu/webfeed/code).

Mirrors the anydoc gate (parsers/anydoc.py:62): a disabled parser rejects
processing with an error instead of fetching and parsing silently.
"""

import pytest

import openviking_cli.utils.config as config_module
from openviking.parse.accessors.base import require_parser_enabled
from openviking.parse.accessors.feishu_accessor import FeishuAccessor
from openviking.parse.accessors.git_accessor import GitAccessor
from openviking.parse.accessors.web_feed_accessor import WebFeedAccessor
from openviking_cli.utils.config.parser_config import CodeConfig, FeishuConfig, WebFeedConfig


class _Config:
    pass


def _patch_sections(monkeypatch, **sections):
    config = _Config()
    for name, value in sections.items():
        setattr(config, name, value)
    monkeypatch.setattr(config_module, "get_openviking_config", lambda: config)


async def test_disabled_feishu_accessor_rejects_read(monkeypatch):
    _patch_sections(monkeypatch, feishu=FeishuConfig(enabled=False))
    with pytest.raises(RuntimeError, match="feishu.enabled is false"):
        await FeishuAccessor().access("https://example.feishu.cn/docs/doc-1")


async def test_disabled_webfeed_accessor_rejects_read(monkeypatch):
    _patch_sections(monkeypatch, webfeed=WebFeedConfig(enabled=False))
    with pytest.raises(RuntimeError, match="webfeed.enabled is false"):
        await WebFeedAccessor().access("https://example.com/sitemap.xml")


async def test_disabled_code_accessor_rejects_read(monkeypatch):
    _patch_sections(monkeypatch, code=CodeConfig(enabled=False))
    with pytest.raises(RuntimeError, match="code.enabled is false"):
        await GitAccessor().access("https://github.com/example/repo")


async def test_enabled_or_missing_sections_pass_the_gate(monkeypatch):
    _patch_sections(monkeypatch, code=CodeConfig(enabled=True))
    require_parser_enabled("code")
    config = _Config()  # no parser sections at all
    monkeypatch.setattr(config_module, "get_openviking_config", lambda: config)
    require_parser_enabled("feishu")
