from __future__ import annotations

import pytest

from app.formats import (
    detect_format,
    mask_inline,
    parse_format,
    parse_markdown,
    parse_txt,
    restore_inline,
    translate_segment,
)


def _joined(doc) -> str:
    return "".join(seg.text for seg in doc.segments)


def _translatable_texts(doc) -> list[str]:
    return [seg.text for seg in doc.segments if seg.kind == "translate"]


TXT = "  First paragraph line one\nline two.\n\nSecond paragraph.\n\n"
MD = (
    "---\ntitle: Test\nlang: en\n---\n"
    "# Heading #\n\n"
    "Some *text* with [a link](https://example.com/x) and `inline code`.\n\n"
    "- [x] Task item\n"
    "> Quoted **text**\n\n"
    "```python\nprint('do not translate')\n```\n\n"
    "| Name | Value |\n"
    "| --- | --- |\n"
    "| Alpha | 1 |\n\n"
    "<!-- comment -->\n"
    "Setext\n------\n"
)
SRT = (
    "1\n"
    "00:00:01,000 --> 00:00:04,000\n"
    "Hello <i>world</i>\n"
    "second line\n\n"
    "2\n"
    "00:00:05,000 --> 00:00:06,000\n"
    "Bye\n"
)
VTT = (
    "WEBVTT\n\n"
    "NOTE ignored block\n\n"
    "00:00:00.000 --> 00:00:01.500 align:start position:0%\n"
    "<v Speaker>Hello <00:00:01.000>world</v>\n"
)


@pytest.mark.parametrize(
    ("fmt", "text"),
    [("txt", TXT), ("md", MD), ("srt", SRT), ("vtt", VTT), ("txt", ""), ("md", "")],
)
def test_parse_format_is_lossless(fmt: str, text: str) -> None:
    doc = parse_format(text, fmt)
    assert _joined(doc) == text


def test_txt_splits_paragraphs_and_preserves_edges() -> None:
    doc = parse_txt(TXT)
    assert _translatable_texts(doc) == [
        "First paragraph line one\nline two.",
        "Second paragraph.",
    ]
    assert doc.segments[0].kind == "raw"
    assert doc.segments[-1].kind == "raw"


def test_markdown_skips_front_matter_fences_and_html() -> None:
    doc = parse_markdown(MD)
    texts = _translatable_texts(doc)
    assert "Heading" in texts
    assert "Task item" in texts
    assert "Quoted **text**" in texts
    assert "Name" in texts and "Value" in texts and "Alpha" in texts and "1" in texts
    assert all("print(" not in t for t in texts)
    assert all("title: Test" not in t for t in texts)
    assert all("comment" not in t for t in texts)
    # Link text is translatable while brackets/URL are masked.
    link_seg = next(seg for seg in doc.segments if seg.kind == "translate" and "a link" in seg.text)
    assert link_seg.masked is not None
    assert "https://example.com/x" not in link_seg.masked


def test_markdown_unclosed_frontmatter_is_not_swallowed() -> None:
    text = "---\nBody line\n"
    doc = parse_markdown(text)
    assert _joined(doc) == text
    assert "Body line" in _translatable_texts(doc)


def test_srt_keeps_ids_and_timings_raw() -> None:
    doc = parse_format(SRT, "srt")
    assert _joined(doc) == SRT
    texts = _translatable_texts(doc)
    assert texts == ["Hello <i>world</i>", "second line", "Bye"]
    raw = [seg.text for seg in doc.segments if seg.kind == "raw"]
    assert any("00:00:01,000 --> 00:00:04,000" in r for r in raw)
    assert "1\n" in raw


def test_vtt_masks_tags_and_inline_timestamps() -> None:
    doc = parse_format(VTT, "vtt")
    texts = _translatable_texts(doc)
    assert len(texts) == 1
    seg = next(s for s in doc.segments if s.kind == "translate")
    assert seg.masked is not None
    assert "Speaker" not in seg.masked
    assert "00:00:01.000" not in seg.masked
    restored = restore_inline(
        seg.masked.replace("Hello", "こんにちは"), seg.spans, seg.marker_open, seg.marker_close
    )
    assert restored is not None
    assert restored.startswith("<v Speaker>")
    assert "<00:00:01.000>" in restored


def test_mask_inline_protects_urls_entities_math_and_comments() -> None:
    text = "See https://example.com/a?b=1. Use &amp; and $x+y$ <!-- hi -->."
    mask = mask_inline(text)
    assert "https://example.com" not in mask.masked
    assert "&amp;" not in mask.masked
    assert "$x+y$" not in mask.masked
    assert "<!-- hi -->" not in mask.masked
    assert "See " in mask.masked and "Use " in mask.masked


def test_restore_inline_rejects_damaged_markers() -> None:
    mask = mask_inline("A `code` B [x](y)")
    assert mask.spans
    assert restore_inline(mask.masked, mask.spans, mask.marker_open, mask.marker_close) == "A `code` B [x](y)"
    assert restore_inline(mask.masked + mask.marker_open, mask.spans, mask.marker_open, mask.marker_close) is None
    assert restore_inline(mask.masked.replace(f"{mask.marker_open}P0{mask.marker_close}", "", 1), mask.spans, mask.marker_open, mask.marker_close) is None
    # Duplicate placeholder index fails even when marker counts match.
    dup = f"{mask.marker_open}P0{mask.marker_close} {mask.marker_open}P0{mask.marker_close}"
    assert restore_inline(dup, mask.spans, mask.marker_open, mask.marker_close) is None


def test_restore_inline_tolerates_whitespace_inside_marker() -> None:
    mask = mask_inline("`x` and `y`")
    spaced = mask.masked.replace(f"{mask.marker_open}P0{mask.marker_close}", f"{mask.marker_open} P0 {mask.marker_close}")
    assert restore_inline(spaced, mask.spans, mask.marker_open, mask.marker_close) == "`x` and `y`"


def test_translate_segment_without_spans_has_no_mask() -> None:
    seg = translate_segment("plain text")
    assert seg.kind == "translate"
    assert seg.masked is None
    assert seg.spans == []


def test_detect_format() -> None:
    assert detect_format("a.TXT") == "txt"
    assert detect_format("b.markdown") == "md"
    assert detect_format("c.srt") == "srt"
    assert detect_format("d.vtt") == "vtt"
    assert detect_format("e.pdf") is None
