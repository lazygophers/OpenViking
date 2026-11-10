"""Parser config fields change what a parser produces.

Each test sets one ov.conf parser field and asserts the parse result changes,
while the unset field keeps the current behavior.
"""

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from openviking.config import hot_reload
from openviking.config.binding import manager_over_source
from openviking.config.config_file import read_config_file, save_config_file
from openviking.config.source import MemoryConfigSource
from openviking.parse import registry as parse_registry
from openviking.parse.output import LocalParseOutputStore
from openviking.parse.parsers.html import HTMLParser
from openviking.parse.parsers.markdown import MarkdownParser
from openviking.parse.parsers.media import utils as media_utils
from openviking.parse.parsers.text import TextParser
from openviking.parse.registry import ParserRegistry
from openviking_cli.utils.config import get_openviking_config
from openviking_cli.utils.config.open_viking_config import OpenVikingConfigSingleton
from openviking_cli.utils.config.parser_config import (
    AudioConfig,
    HTMLConfig,
    ImageConfig,
    MarkdownConfig,
    TextConfig,
    VideoConfig,
)
from openviking_cli.utils.config.vlm_config import VLMConfig


async def _files(parser, tmp_path, content: str, **kwargs) -> dict[str, str]:
    """Parse ``content`` and return the stored markdown files keyed by relative path."""
    store = LocalParseOutputStore(local_root=str(tmp_path / "out"))
    result = await parser.parse_content(
        content, source_path="doc.md", parse_output_store=store, **kwargs
    )
    root = Path(result.artifact_ref.root)
    return {
        str(path.relative_to(root)): path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*.md"))
    }


async def _parse_file(parser, tmp_path, path: Path):
    store = LocalParseOutputStore(local_root=str(tmp_path / "out"))
    result = await parser.parse(str(path), parse_output_store=store)
    root = Path(result.artifact_ref.root)
    return result, "\n".join(p.read_text(encoding="utf-8") for p in sorted(root.rglob("*.md")))


# ---------------------------------------------------------------- shared fields


async def test_disabled_parser_raises(tmp_path):
    doc = tmp_path / "a.md"
    doc.write_text("# A\n\nbody")
    enabled = ParserRegistry(parser_configs={"markdown": MarkdownConfig()})
    store = LocalParseOutputStore(local_root=str(tmp_path / "out"))
    await enabled.parse(str(doc), parse_output_store=store)

    disabled = ParserRegistry(
        parser_configs={
            "markdown": MarkdownConfig(enabled=False),
            "text": TextConfig(enabled=False),
        }
    )
    with pytest.raises(RuntimeError, match="disabled"):
        await disabled.parse(str(doc))
    with pytest.raises(RuntimeError, match="disabled"):
        await disabled.parse("raw text content\nsecond line")


async def test_max_content_length_processes_all_content_in_batches(tmp_path):
    words = [f"w{i:05d}" for i in range(1200)]
    content = "\n\n".join(" ".join(words[i : i + 10]) for i in range(0, len(words), 10))

    default = await _files(MarkdownParser(config=MarkdownConfig()), tmp_path / "d", content)
    batched = await _files(
        MarkdownParser(config=MarkdownConfig(max_content_length=3000)), tmp_path / "b", content
    )

    assert not any("batch" in path for path in default)
    batch_dirs = {Path(path).parts[1] for path in batched}
    assert len(batch_dirs) >= 3 and all("batch" in name for name in batch_dirs)
    stored = " ".join(batched.values()).split()
    assert sorted(stored) == sorted(words)


async def test_encoding_decodes_files_with_configured_encoding(tmp_path):
    doc = tmp_path / "note.md"
    doc.write_bytes("café".encode("utf-8"))

    _, default = await _parse_file(MarkdownParser(config=MarkdownConfig()), tmp_path / "d", doc)
    _, latin = await _parse_file(
        MarkdownParser(config=MarkdownConfig(encoding="latin-1")), tmp_path / "l", doc
    )

    assert "café" in default
    assert "cafÃ©" in latin


async def test_section_size_flexibility_lets_sections_overflow(tmp_path):
    content = "\n\n".join("x" * 99 for _ in range(24))  # 2398 chars > 2000 budget

    default = await _files(MarkdownParser(config=MarkdownConfig()), tmp_path / "d", content)
    flexible = await _files(
        MarkdownParser(config=MarkdownConfig(section_size_flexibility=0.3)), tmp_path / "f", content
    )

    assert len(default) == 2
    assert len(flexible) == 1


# ---------------------------------------------------------------- markdown


def _sectioned_doc() -> str:
    body = "\n\n".join("lorem ipsum dolor sit amet " * 4 for _ in range(16))
    return f"# Top\n\n{body}\n\n## Middle\n\n{body}\n\n### Deep\n\n{body}\n"


async def test_max_heading_depth_limits_split_headings(tmp_path):
    content = _sectioned_doc()

    default = await _files(MarkdownParser(config=MarkdownConfig()), tmp_path / "d", content)
    shallow = await _files(
        MarkdownParser(config=MarkdownConfig(max_heading_depth=2)), tmp_path / "s", content
    )

    assert any("Deep" in path for path in default)
    assert not any("Deep" in path for path in shallow)
    assert "### Deep" in "\n".join(shallow.values())


async def test_preserve_links_false_keeps_link_text_only(tmp_path):
    content = "See [the site](https://example.org/page) and ![logo](https://example.org/l.png)."

    default = await _files(MarkdownParser(config=MarkdownConfig()), tmp_path / "d", content)
    plain = await _files(
        MarkdownParser(config=MarkdownConfig(preserve_links=False)), tmp_path / "p", content
    )

    assert "[the site](https://example.org/page)" in "".join(default.values())
    stored = "".join(plain.values())
    assert "See the site and" in stored
    assert "https://example.org/page" not in stored
    assert "![logo](https://example.org/l.png)" in stored


async def test_include_metadata_false_drops_frontmatter_metadata(tmp_path):
    content = "---\ntitle: Report\nauthor: Ann\n---\n\nbody text"
    store = LocalParseOutputStore(local_root=str(tmp_path / "out"))

    default = await MarkdownParser(config=MarkdownConfig()).parse_content(
        content, parse_output_store=store
    )
    without = await MarkdownParser(config=MarkdownConfig(include_metadata=False)).parse_content(
        content, parse_output_store=store
    )

    assert default.meta["frontmatter"]["author"] == "Ann"
    assert default.root.meta["author"] == "Ann"
    assert "frontmatter" not in without.meta
    assert without.root.meta == {}


# ---------------------------------------------------------------- html

_PAGE = """<html><head><title>Page Title</title></head><body>
<nav>NAVIGATION MENU ITEMS</nav>
<article><h1>Heading One</h1>
<p>Body paragraph with a <a href="https://x.org/a">link</a> and enough words to be extracted
by trafilatura as the main content of this page.</p>
<h2>Heading Two</h2>
<p>Another paragraph of real text content here for extraction purposes and more words.</p>
</article></body></html>"""


async def _html(tmp_path, page: str = _PAGE, **fields) -> str:
    files = await _files(HTMLParser(config=HTMLConfig(**fields)), tmp_path, page)
    return "\n".join(files.values())


async def test_html_extract_metadata_false_skips_page_title(tmp_path):
    page = re.sub(r"<h[12]>[^<]*</h[12]>", "", _PAGE)
    assert "# Page Title" in await _html(tmp_path / "d", page)
    assert "Page Title" not in await _html(tmp_path / "m", page, extract_metadata=False)


async def test_html_extract_text_only_drops_markup(tmp_path):
    assert "[link](https://x.org/a)" in await _html(tmp_path / "d")
    text = await _html(tmp_path / "t", extract_text_only=True)
    assert "Body paragraph with a link" in text
    assert "](" not in text
    assert "# " not in text


async def test_html_preserve_structure_false_flattens_headings(tmp_path):
    assert "## Heading Two" in await _html(tmp_path / "d")
    flat = await _html(tmp_path / "f", preserve_structure=False)
    assert "Heading Two" in flat
    assert "#" not in flat


async def test_html_clean_html_false_keeps_boilerplate(tmp_path):
    assert "NAVIGATION MENU ITEMS" not in await _html(tmp_path / "d")
    assert "NAVIGATION MENU ITEMS" in await _html(tmp_path / "r", clean_html=False)


# ---------------------------------------------------------------- text


async def test_text_preserve_line_breaks_false_joins_lines(tmp_path):
    content = "line one\nline two\n\nnext paragraph"

    default = await _files(TextParser(config=TextConfig()), tmp_path / "d", content)
    joined = await _files(
        TextParser(config=TextConfig(preserve_line_breaks=False)), tmp_path / "j", content
    )

    assert "line one\nline two" in "".join(default.values())
    assert "line one line two\n\nnext paragraph" in "".join(joined.values())


async def test_text_split_by_paragraphs_false_splits_by_characters(tmp_path):
    content = "\n\n".join(f"p{i:03d}" + "y" * 95 for i in range(30))  # 99-char paragraphs

    default = await _files(TextParser(config=TextConfig()), tmp_path / "d", content)
    chars = await _files(
        TextParser(config=TextConfig(split_by_paragraphs=False)), tmp_path / "c", content
    )

    first_default = default[sorted(default)[0]]
    first_chars = chars[sorted(chars)[0]]
    assert first_default.endswith("y" * 95) and len(first_default) < 2000
    assert len(first_chars) == 2000


async def test_text_max_paragraph_length_splits_long_paragraphs(tmp_path):
    content = " ".join(f"t{i:04d}" for i in range(500))  # one 2999-char paragraph

    default = await _files(TextParser(config=TextConfig()), tmp_path / "d", content)
    short = await _files(
        TextParser(config=TextConfig(max_paragraph_length=500)), tmp_path / "s", content
    )

    assert all("\n\n" not in part for part in default.values())
    pieces = [p for part in short.values() for p in part.split("\n\n")]
    assert pieces and all(len(p) <= 500 for p in pieces)
    assert "".join(pieces).replace(" ", "") == content.replace(" ", "")


# ---------------------------------------------------------------- media


class _FS:
    def __init__(self, content: bytes):
        self.content = content

    async def stat(self, *_args, **_kwargs):
        return {"size": len(self.content)}

    async def read(self, _uri, offset=0, size=-1, ctx=None):
        return b"" if offset else self.content

    async def read_file_bytes(self, _uri, ctx=None):
        return self.content


class _VLM:
    model = "media-vlm"

    def __init__(self):
        self.calls = 0

    def supports_media(self, **_kwargs):
        return True

    async def get_media_completion_async(self, prepare_media=None, **_kwargs):
        self.calls += 1
        if prepare_media is not None:
            await prepare_media()
        return "# Clip\n\nUseful summary."

    async def get_vision_completion_async(self, *, prompt, images):
        self.calls += 1
        return "image summary"


def _media_config(**sections):
    return SimpleNamespace(
        semantic=SimpleNamespace(overview_max_chars=4000, abstract_max_chars=256),
        output_language_override="en",
        **sections,
    )


@pytest.fixture
def media_env(monkeypatch):
    monkeypatch.setattr(media_utils, "render_prompt", lambda *_a, **_k: "prompt")
    monkeypatch.setattr(media_utils, "get_viking_fs", lambda: _FS(b"\x89PNG media bytes"))

    def use(config):
        monkeypatch.setattr(media_utils, "get_openviking_config", lambda: config)

    return use


async def test_image_enable_vlm_false_skips_image_understanding(media_env, monkeypatch):
    monkeypatch.setattr(media_utils, "prepare_image_bytes_for_model", lambda data, config: data)
    vlm = _VLM()
    media_env(_media_config(image=ImageConfig()))
    assert (await media_utils.generate_image_summary("u", "a.png", vlm=vlm))["summary"]
    assert vlm.calls == 1

    media_env(_media_config(image=ImageConfig(enable_vlm=False)))
    result = await media_utils.generate_image_summary("u", "a.png", vlm=vlm)
    assert result == {"name": "a.png", "summary": ""}
    assert vlm.calls == 1


async def test_image_vlm_model_selects_the_image_model(media_env, monkeypatch):
    monkeypatch.setattr(media_utils, "prepare_image_bytes_for_model", lambda data, config: data)
    used = []

    async def vision(self, *, prompt, images, **_kwargs):
        used.append(self.model)
        return "image summary"

    monkeypatch.setattr(VLMConfig, "get_vision_completion_async", vision)
    vlm = VLMConfig(provider="openai", api_key="test-key", model="text-model")

    media_env(_media_config(image=ImageConfig()))
    await media_utils.generate_image_summary("u", "a.png", vlm=vlm)
    media_env(_media_config(image=ImageConfig(vlm_model="vision-model")))
    await media_utils.generate_image_summary("u", "a.png", vlm=vlm)

    assert used == ["text-model", "vision-model"]


@pytest.mark.parametrize(
    ("section", "field", "summarize", "filename"),
    [
        ("audio", "enable_transcription", media_utils.generate_audio_summary, "a.mp3"),
        ("video", "enable_vlm_description", media_utils.generate_video_summary, "v.mp4"),
    ],
)
async def test_media_switch_false_skips_vlm_summary(media_env, section, field, summarize, filename):
    config_class = AudioConfig if section == "audio" else VideoConfig
    vlm = _VLM()
    media_env(_media_config(**{section: config_class()}))
    assert (await summarize("u", filename, vlm=vlm))["summary"]
    assert vlm.calls == 1

    media_env(_media_config(**{section: config_class(**{field: False})}))
    assert (await summarize("u", filename, vlm=vlm))["summary"] == ""
    assert vlm.calls == 1


# ---------------------------------------------------------------- hot reload


async def test_saved_parser_config_applies_to_running_registry(tmp_path, monkeypatch):
    raw = {"storage": {"workspace": str(tmp_path / "data")}}
    conf = tmp_path / "ov.conf"
    conf.write_text(json.dumps(raw))
    for name in ("_instance", "_config_file", "_config_file_revision", "_config_file_content"):
        monkeypatch.setattr(OpenVikingConfigSingleton, name, None)
    OpenVikingConfigSingleton.initialize(config_path=str(conf))
    monkeypatch.setattr(hot_reload, "_state", {})
    monkeypatch.setattr(parse_registry, "_default_registry", None)

    manager = manager_over_source(MemoryConfigSource(), base_config=get_openviking_config())
    await manager.initialize()
    parse_registry.register_config_consumer(manager)

    doc = tmp_path / "a.md"
    doc.write_text("# A\n\nbody")
    registry = parse_registry.get_registry()
    store = LocalParseOutputStore(local_root=str(tmp_path / "out"))
    await registry.parse(str(doc), parse_output_store=store)

    raw["markdown"] = {"enabled": False}
    save_config_file(json.dumps(raw), read_config_file()["revision"])
    result = await hot_reload.reload_config_file(manager=manager)

    assert "markdown.enabled" in result["applied"]
    assert result["failed_consumers"] == []
    assert parse_registry.get_registry() is registry
    with pytest.raises(RuntimeError, match="disabled"):
        await registry.parse(str(doc), parse_output_store=store)
