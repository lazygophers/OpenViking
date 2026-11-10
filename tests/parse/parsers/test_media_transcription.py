# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Audio/video transcription via faster-whisper.

Default tests stub the transcriber so no model download is needed. The
real-model test is opt-in: it only runs when faster-whisper is importable
(install the ``asr`` extra into the venv) and downloads the tiny model into
~/.cache/openviking/models on first use.
"""

import importlib.util
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest

from openviking.models.asr import whisper as asr_module
from openviking.parse.output import LocalParseOutputStore
from openviking.parse.parsers.media.audio import AudioParser
from openviking.parse.parsers.media.video import VideoParser
from openviking_cli.utils.config.parser_config import AudioConfig, VideoConfig

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)


def _make_wav(tmp_path):
    path = tmp_path / "tone.wav"
    subprocess.run(
        ["ffmpeg", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-y", str(path)],
        check=True,
        capture_output=True,
    )
    return path


def _make_mp4_with_audio(tmp_path):
    path = tmp_path / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=1:size=128x96:rate=10",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-shortest",
            "-y",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path


class _FakeTranscriber:
    def __init__(self, text="hello world"):
        self.text = text
        self.calls = []

    def transcribe(self, path, language=None):
        self.calls.append((str(path), language))
        return self.text


@pytest.mark.asyncio
async def test_audio_transcription_writes_transcript(tmp_path):
    source = _make_wav(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))
    fake = _FakeTranscriber()

    with patch("openviking.parse.parsers.media.audio.get_transcriber", return_value=fake):
        result = await AudioParser(config=AudioConfig(transcription_model="small")).parse(
            source, parse_output_store=store
        )

    meta = result.root.meta
    assert meta["transcript"] == "hello world"
    transcripts = sorted((tmp_path / "artifacts").glob("**/transcript.md"))
    assert len(transcripts) == 1
    assert transcripts[0].read_text(encoding="utf-8") == "hello world"
    # Language unset means auto-detect (None passed through).
    assert fake.calls[0][1] is None


@pytest.mark.asyncio
async def test_audio_transcription_passes_language(tmp_path):
    source = _make_wav(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))
    fake = _FakeTranscriber()

    with patch("openviking.parse.parsers.media.audio.get_transcriber", return_value=fake):
        await AudioParser(config=AudioConfig(transcription_model="tiny", language="en")).parse(
            source, parse_output_store=store
        )

    assert fake.calls[0][1] == "en"


@pytest.mark.asyncio
async def test_audio_default_config_keeps_current_behavior(tmp_path):
    source = _make_wav(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    def _fail(*args, **kwargs):
        raise AssertionError("get_transcriber must not be called without transcription_model")

    with patch("openviking.parse.parsers.media.audio.get_transcriber", _fail):
        result = await AudioParser().parse(source, parse_output_store=store)

    assert "transcript" not in result.root.meta
    assert not list((tmp_path / "artifacts").glob("**/transcript.md"))


@pytest.mark.asyncio
async def test_video_transcription_writes_transcript(tmp_path):
    source = _make_mp4_with_audio(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))
    fake = _FakeTranscriber()

    with patch("openviking.parse.parsers.media.video.get_transcriber", return_value=fake):
        result = await VideoParser(config=VideoConfig(enable_transcription=True)).parse(
            source, parse_output_store=store
        )

    meta = result.root.meta
    assert meta["transcript"] == "hello world"
    assert sorted((tmp_path / "artifacts").glob("**/transcript.md"))
    # The transcriber receives the extracted WAV audio track, not the video.
    transcribed = Path(fake.calls[0][0])
    assert transcribed.suffix == ".wav"
    assert not transcribed.exists()  # temp wav cleaned up


@pytest.mark.asyncio
async def test_video_transcription_disabled_by_default(tmp_path):
    source = _make_mp4_with_audio(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    def _fail(*args, **kwargs):
        raise AssertionError("get_transcriber must not be called when disabled")

    with patch("openviking.parse.parsers.media.video.get_transcriber", _fail):
        result = await VideoParser().parse(source, parse_output_store=store)

    assert "transcript" not in result.root.meta
    assert not list((tmp_path / "artifacts").glob("**/transcript.md"))


@pytest.mark.asyncio
async def test_video_transcription_requires_ffmpeg(tmp_path):
    source = _make_mp4_with_audio(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    with (
        patch("shutil.which", return_value=None),
        pytest.raises(ValueError, match="ffmpeg was not found"),
    ):
        await VideoParser(config=VideoConfig(enable_transcription=True)).parse(
            source, parse_output_store=store
        )


@pytest.mark.asyncio
async def test_video_transcription_extraction_failure_rejects(tmp_path):
    source = _make_mp4_with_audio(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    with (
        patch("openviking.parse.parsers.media.video.extract_audio_track", return_value=None),
        pytest.raises(ValueError, match="audio track"),
    ):
        await VideoParser(config=VideoConfig(enable_transcription=True)).parse(
            source, parse_output_store=store
        )


def test_transcription_model_validation():
    AudioConfig(transcription_model="tiny").validate()
    AudioConfig(transcription_model="base").validate()
    AudioConfig(transcription_model="small").validate()
    AudioConfig(transcription_model="").validate()
    with pytest.raises(ValueError, match="transcription_model must be one of"):
        AudioConfig(transcription_model="whisper-large-v3").validate()


def test_missing_asr_dependency_reports_install_hint():
    asr_module._TRANSCRIBERS.clear()
    with patch.dict(sys.modules, {"faster_whisper": None}):
        transcriber = asr_module.get_transcriber("tiny")
        with pytest.raises(ValueError, match=r"openviking\[asr\]"):
            transcriber.transcribe(Path("/nonexistent/audio.wav"))


def test_unknown_model_rejected_without_download():
    with pytest.raises(ValueError, match="Supported models"):
        asr_module.get_transcriber("whisper-large-v3")
    asr_module._TRANSCRIBERS.clear()


def test_model_path_override_must_exist():
    missing = Path(uuid.uuid4().hex)
    with pytest.raises(ValueError, match="model file not found"):
        asr_module.get_transcriber("tiny", model_path=str(missing))
    asr_module._TRANSCRIBERS.clear()


@pytest.mark.skipif(
    importlib.util.find_spec("faster_whisper") is None,
    reason="opt-in: faster-whisper not installed in the venv (pip install 'openviking[asr]')",
)
@pytest.mark.asyncio
async def test_audio_real_transcription_with_tiny_model(tmp_path):
    source = _make_wav(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    result = await AudioParser(config=AudioConfig(transcription_model="tiny")).parse(
        source, parse_output_store=store
    )

    meta = result.root.meta
    assert isinstance(meta["transcript"], str)
    transcripts = sorted((tmp_path / "artifacts").glob("**/transcript.md"))
    assert len(transcripts) == 1
