# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Audio/video parsers must fill real metadata via the ffprobe subprocess.

Generated media files come from ffmpeg lavfi sources and live in tmp_path only
(nothing is committed to the repository). When ffprobe is unavailable the
parsers must still succeed and keep the placeholder (0) metadata values.
"""

import shutil
import subprocess
from unittest.mock import patch

import pytest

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


def _make_mp4(tmp_path):
    path = tmp_path / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=1:size=128x96:rate=10",
            "-pix_fmt",
            "yuv420p",
            "-y",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path


@pytest.mark.asyncio
async def test_audio_metadata_real_values(tmp_path):
    source = _make_wav(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    result = await AudioParser().parse(source, parse_output_store=store)

    meta = result.root.meta
    assert 0.9 <= meta["duration"] <= 1.5
    assert meta["sample_rate"] > 0
    assert meta["channels"] >= 1
    assert meta["format"]


@pytest.mark.asyncio
async def test_audio_parse_succeeds_without_ffprobe(tmp_path):
    source = _make_wav(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    with patch("shutil.which", return_value=None):
        result = await AudioParser().parse(source, parse_output_store=store)

    meta = result.root.meta
    assert meta["duration"] == 0
    assert meta["sample_rate"] == 0
    assert meta["channels"] == 0
    assert meta["format"] == "wav"


@pytest.mark.asyncio
async def test_audio_extract_metadata_false_keeps_placeholders(tmp_path):
    source = _make_wav(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    result = await AudioParser(config=AudioConfig(extract_metadata=False)).parse(
        source, parse_output_store=store
    )

    meta = result.root.meta
    assert meta["duration"] == 0
    assert meta["sample_rate"] == 0
    assert meta["channels"] == 0


@pytest.mark.asyncio
async def test_video_metadata_real_values(tmp_path):
    source = _make_mp4(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    result = await VideoParser().parse(source, parse_output_store=store)

    meta = result.root.meta
    assert 0.9 <= meta["duration"] <= 1.5
    assert meta["width"] > 0
    assert meta["height"] > 0
    assert meta["fps"] > 0
    assert meta["codec"]
    assert meta["format"]


@pytest.mark.asyncio
async def test_video_rejects_when_exceeding_max_duration(tmp_path):
    source = _make_mp4(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    with pytest.raises(ValueError, match="exceeds the configured maximum"):
        await VideoParser(config=VideoConfig(max_duration=0.5)).parse(
            source, parse_output_store=store
        )


@pytest.mark.asyncio
async def test_video_max_duration_unset_allows_any_duration(tmp_path):
    source = _make_mp4(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    result = await VideoParser(config=VideoConfig()).parse(source, parse_output_store=store)

    assert result.root.meta["duration"] > 0


def _make_mp4_long(tmp_path):
    path = tmp_path / "long.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=6:size=128x96:rate=10",
            "-pix_fmt",
            "yuv420p",
            "-y",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path


@pytest.mark.asyncio
async def test_video_extract_frames_writes_artifacts(tmp_path):
    source = _make_mp4_long(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    result = await VideoParser(
        config=VideoConfig(extract_frames=True, frame_interval=2.0)
    ).parse(source, parse_output_store=store)

    meta = result.root.meta
    assert 2 <= meta["frame_count"] <= 4
    assert meta["frame_interval"] == 2.0
    frames = sorted((tmp_path / "artifacts").glob("**/frames/frame_*.jpg"))
    assert len(frames) == meta["frame_count"]
    assert frames[0].read_bytes()[:2] == b"\xff\xd8"


@pytest.mark.asyncio
async def test_video_extract_frames_disabled_matches_current_behavior(tmp_path):
    source = _make_mp4(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    result = await VideoParser().parse(source, parse_output_store=store)

    meta = result.root.meta
    assert meta["duration"] > 0
    assert "frame_count" not in meta
    assert "frame_interval" not in meta
    assert not list((tmp_path / "artifacts").glob("**/frames/*.jpg"))


@pytest.mark.asyncio
async def test_video_extract_frames_requires_ffmpeg(tmp_path):
    source = _make_mp4(tmp_path)
    store = LocalParseOutputStore(str(tmp_path / "artifacts"))

    with patch("shutil.which", return_value=None), pytest.raises(
        ValueError, match="ffmpeg was not found"
    ):
        await VideoParser(config=VideoConfig(extract_frames=True)).parse(
            source, parse_output_store=store
        )
