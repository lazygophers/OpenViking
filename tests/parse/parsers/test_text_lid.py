# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Text language identification via fastText (lid.176.ftz).

Default tests stub the detector so no model download or fasttext install is
needed. The real-model test is opt-in: it only runs when fasttext is
importable (install the ``lid`` extra into the venv) and the model file is
already in ~/.cache/openviking/models (otherwise the first run downloads it).
"""

import importlib.util
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from openviking.models.lid import fasttext_lid as lid_module
from openviking.models.lid import get_language_detector
from openviking.parse.output import LocalParseOutputStore
from openviking.parse.parsers.text import TextParser
from openviking_cli.utils.config.parser_config import HTMLConfig, TextConfig


@pytest.mark.asyncio
async def test_detect_language_writes_meta(tmp_path):
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    with patch("openviking.models.lid.detect_language", return_value="en") as detect:
        result = await TextParser(config=TextConfig(detect_language=True)).parse_content(
            "Hello world, this is plain text.", parse_output_store=store
        )

    detect.assert_called_once()
    assert result.meta["language"] == "en"


@pytest.mark.asyncio
async def test_default_config_keeps_current_behavior(tmp_path):
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    def _fail(*args, **kwargs):
        raise AssertionError("detect_language must not run without detect_language=true")

    with patch("openviking.models.lid.detect_language", _fail):
        result = await TextParser(config=TextConfig()).parse_content(
            "Hello world, this is plain text.", parse_output_store=store
        )

    assert "language" not in result.meta


@pytest.mark.asyncio
async def test_html_detect_language_writes_meta(tmp_path):
    from openviking.parse.parsers.html import HTMLParser

    store = LocalParseOutputStore(str(tmp_path / "artifacts"))
    html = "<html><body><h1>Bonjour</h1><p>Ceci est un test.</p></body></html>"

    with patch("openviking.models.lid.detect_language", return_value="fr") as detect:
        result = await HTMLParser(config=HTMLConfig(detect_language=True)).parse_content(
            html, parse_output_store=store
        )

    detect.assert_called_once()
    assert result.meta["language"] == "fr"


def test_missing_fasttext_dependency_reports_install_hint():
    lid_module._RESIDENT_MODEL = None
    with patch.dict(sys.modules, {"fasttext": None}):
        detector = get_language_detector()
        with pytest.raises(ValueError, match=r"openviking\[lid\]"):
            detector.detect("Hello world")


def _model_cached() -> bool:
    from openviking.models.lid.fasttext_lid import get_lid_model_path

    return Path(get_lid_model_path()).exists()


@pytest.mark.skipif(
    importlib.util.find_spec("fasttext") is None or not _model_cached(),
    reason=(
        "opt-in: fasttext not installed (pip install 'openviking[lid]') "
        "or lid.176.ftz not in ~/.cache/openviking/models"
    ),
)
@pytest.mark.asyncio
async def test_real_model_detects_english_and_chinese(tmp_path):
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))
    parser = TextParser(config=TextConfig(detect_language=True))

    english = await parser.parse_content(
        "The quick brown fox jumps over the lazy dog near the river bank every morning.",
        parse_output_store=store,
    )
    assert english.meta["language"] == "en"

    chinese = await parser.parse_content(
        "这是一段用于验证语种识别的中文样本文字，希望识别结果正确返回中文标签。",
        parse_output_store=store,
    )
    assert chinese.meta["language"] == "zh"
