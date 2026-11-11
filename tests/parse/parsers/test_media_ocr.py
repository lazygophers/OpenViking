# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Image OCR via rapidocr.

Default tests stub the OCR engine so no model download is needed. The
real-engine test is opt-in: it only runs when rapidocr-onnxruntime is
importable (install the ``ocr-rapid`` extra into the venv); the OCR models
ship inside the rapidocr package, no download happens.
"""

import importlib.util
import sys
from unittest.mock import patch

import pytest

from openviking.models.ocr import get_ocr_engine
from openviking.models.ocr import rapidocr as ocr_module
from openviking.parse.output import LocalParseOutputStore
from openviking.parse.parsers.media.image import ImageParser
from openviking_cli.utils.config.parser_config import ImageConfig


def _make_image(tmp_path, text=None):
    from PIL import Image, ImageDraw, ImageFont

    path = tmp_path / "card.png"
    img = Image.new("RGB", (640, 240), "white")
    draw = ImageDraw.Draw(img)
    if text:
        font = ImageFont.load_default(size=64)
        draw.text((20, 80), text, fill="black", font=font)
    img.save(path)
    return path


class _FakeEngine:
    def __init__(self, blocks=(("hello world", 0.97), ("second line", 0.92))):
        self.blocks = list(blocks)
        self.calls = []

    def recognize(self, image):
        self.calls.append(image)
        return self.blocks


@pytest.mark.asyncio
async def test_ocr_writes_artifact_and_meta(tmp_path):
    source = _make_image(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))
    fake = _FakeEngine()

    with patch("openviking.parse.parsers.media.image.get_ocr_engine", return_value=fake):
        result = await ImageParser(config=ImageConfig(enable_ocr=True)).parse(
            source, parse_output_store=store
        )

    meta = result.root.meta
    assert meta["ocr_text"] == "hello world\nsecond line"
    assert meta["ocr_text_blocks"] == 2
    ocr_files = sorted((tmp_path / "artifacts").glob("**/ocr.md"))
    assert len(ocr_files) == 1
    assert ocr_files[0].read_text(encoding="utf-8") == "hello world\nsecond line"


@pytest.mark.asyncio
async def test_ocr_default_config_keeps_current_behavior(tmp_path):
    source = _make_image(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    def _fail(*args, **kwargs):
        raise AssertionError("get_ocr_engine must not be called without enable_ocr")

    with patch("openviking.parse.parsers.media.image.get_ocr_engine", _fail):
        result = await ImageParser().parse(source, parse_output_store=store)

    assert "ocr_text" not in result.root.meta
    assert not list((tmp_path / "artifacts").glob("**/ocr.md"))


@pytest.mark.asyncio
async def test_ocr_empty_result_writes_empty_artifact(tmp_path):
    from PIL import Image

    path = tmp_path / "blank.png"
    Image.new("RGB", (320, 120), "white").save(path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))
    fake = _FakeEngine(blocks=())

    with patch("openviking.parse.parsers.media.image.get_ocr_engine", return_value=fake):
        result = await ImageParser(config=ImageConfig(enable_ocr=True)).parse(
            path, parse_output_store=store
        )

    meta = result.root.meta
    assert meta["ocr_text"] == ""
    assert meta["ocr_text_blocks"] == 0


def test_missing_ocr_dependency_reports_install_hint():
    ocr_module._ENGINE = None
    with patch.dict(sys.modules, {"rapidocr_onnxruntime": None}):
        engine = get_ocr_engine()
        with pytest.raises(ValueError, match=r"openviking\[ocr-rapid\]"):
            engine.recognize(None)


def test_ocr_lang_validation():
    ImageConfig().validate()
    ImageConfig(ocr_lang=None).validate()
    with pytest.raises(ValueError, match="ocr_lang supports only auto-detection"):
        ImageConfig(ocr_lang="chi_sim").validate()


@pytest.mark.skipif(
    importlib.util.find_spec("rapidocr_onnxruntime") is None,
    reason="opt-in: rapidocr-onnxruntime not installed in the venv (pip install 'openviking[ocr-rapid]')",
)
@pytest.mark.asyncio
async def test_image_real_ocr_with_pillow_text(tmp_path):
    source = _make_image(tmp_path, text="OpenViking 2026")
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    result = await ImageParser(config=ImageConfig(enable_ocr=True)).parse(
        source, parse_output_store=store
    )

    meta = result.root.meta
    assert meta["ocr_text_blocks"] >= 1
    assert "openviking" in meta["ocr_text"].lower()
    ocr_files = sorted((tmp_path / "artifacts").glob("**/ocr.md"))
    assert len(ocr_files) == 1
