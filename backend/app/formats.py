"""File format parsing and inline markup protection for batch translation."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


SUPPORTED_EXTENSIONS: dict[str, str] = {
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
    ".srt": "srt",
    ".vtt": "vtt",
}


def detect_format(filename: str) -> str | None:
    lower = filename.lower()
    for ext in sorted(SUPPORTED_EXTENSIONS, key=len, reverse=True):
        if lower.endswith(ext):
            return SUPPORTED_EXTENSIONS[ext]
    return None


def extension_for_format(fmt: str) -> str:
    return ".md" if fmt == "md" else "." + fmt


@dataclass
class Segment:
    kind: str  # "raw" | "translate"
    text: str
    masked: str | None = None
    spans: list[str] = field(default_factory=list)
    marker_open: str = ""
    marker_close: str = ""
    parts: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class FormatDocument:
    format: str
    segments: list[Segment]

    @property
    def unit_count(self) -> int:
        return sum(1 for seg in self.segments if seg.kind == "translate")


@dataclass
class InlineMask:
    masked: str
    spans: list[str]
    parts: list[tuple[str, str]]
    marker_open: str
    marker_close: str


_MARKER_PAIRS = (
    ("\u27e6", "\u27e7"),
    ("\u27ea", "\u27eb"),
    ("\u2987", "\u2988"),
    ("\u301a", "\u301b"),
)


def _choose_markers(text: str) -> tuple[str, str]:
    for open_ch, close_ch in _MARKER_PAIRS:
        if open_ch not in text and close_ch not in text:
            return open_ch, close_ch
    open_ch, close_ch = "\u27e6", "\u27e7"
    while open_ch in text or close_ch in text:
        open_ch += "\u27e6"
        close_ch += "\u27e7"
    return open_ch, close_ch


_TAG_LIKE_RE = re.compile(r"^/?[A-Za-z][A-Za-z0-9:._-]*(?:\s[^<>]*)?/?$")
_TIME_LIKE_RE = re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?$")
_EMAIL_IN_ANGLE_RE = re.compile(r"^[^<>@\s]+@[^<>@\s]+$")
_ENTITY_RE = re.compile(r"&(?:[A-Za-z][A-Za-z0-9]{1,31}|#\d{1,7}|#x[0-9A-Fa-f]{1,6});")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_IMAGE_RE = re.compile(r"!\[[^\]\n]*\]\([^)\n]*\)|!\[[^\]\n]*\]\[[^\]\n]*\]")


def _is_tag_like(inner: str) -> bool:
    if not inner:
        return False
    if inner.startswith(("http://", "https://", "mailto:")):
        return True
    if _TAG_LIKE_RE.match(inner):
        return True
    if _TIME_LIKE_RE.match(inner):
        return True
    if _EMAIL_IN_ANGLE_RE.match(inner):
        return True
    return False


def _is_url_start(text: str, i: int) -> bool:
    for scheme in ("http://", "https://", "ftp://", "www."):
        if text.startswith(scheme, i):
            prev = text[i - 1] if i > 0 else ""
            if prev.isalnum() or prev in "_/":
                return False
            return True
    return False


def mask_inline(text: str) -> InlineMask:
    """Protect inline markup (code, tags, URLs, math, entities) with markers.

    `parts` holds prose runs ("text") and raw spans ("raw") in original order so
    callers can fall back to translating prose runs separately when marker
    restoration fails.
    """
    marker_open, marker_close = _choose_markers(text)
    masked_parts: list[str] = []
    spans: list[str] = []
    parts: list[tuple[str, str]] = []
    prose: list[str] = []

    def flush_prose() -> None:
        if prose:
            run = "".join(prose)
            parts.append(("text", run))
            masked_parts.append(run)
            prose.clear()

    def emit_raw(span: str) -> None:
        flush_prose()
        index = len(spans)
        spans.append(span)
        masked_parts.append(f"{marker_open}P{index}{marker_close}")
        parts.append(("raw", span))

    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            emit_raw(text[i : i + 2])
            i += 2
            continue
        if ch == "`":
            run_end = i
            while run_end < n and text[run_end] == "`":
                run_end += 1
            ticks = run_end - i
            close = text.find("`" * ticks, run_end)
            if close != -1:
                emit_raw(text[i : close + ticks])
                i = close + ticks
                continue
        if text.startswith("![", i):
            match = _IMAGE_RE.match(text, i)
            if match:
                emit_raw(match.group(0))
                i = match.end()
                continue
        if text.startswith("](", i) or text.startswith("][", i):
            closer = ")" if text[i + 1] == "(" else "]"
            close = text.find(closer, i + 2)
            if close != -1:
                emit_raw(text[i : close + 1])
                i = close + 1
                continue
        if ch in "[]":
            emit_raw(ch)
            i += 1
            continue
        if text.startswith("<!--", i):
            close = text.find("-->", i + 4)
            if close != -1:
                emit_raw(text[i : close + 3])
                i = close + 3
                continue
        if ch == "<":
            close = text.find(">", i + 1)
            if close != -1 and _is_tag_like(text[i + 1 : close]):
                emit_raw(text[i : close + 1])
                i = close + 1
                continue
        if _is_url_start(text, i):
            j = i
            while j < n and not text[j].isspace() and text[j] not in '<>"\'`':
                j += 1
            while j > i and text[j - 1] in ".,;:!?)]":
                j -= 1
            if j > i:
                emit_raw(text[i:j])
                i = j
                continue
        if ch == "{" and i + 1 < n and text[i + 1] == "\\":
            close = text.find("}", i + 2)
            if close != -1 and "\n" not in text[i:close]:
                emit_raw(text[i : close + 1])
                i = close + 1
                continue
        if text.startswith("$$", i):
            close = text.find("$$", i + 2)
            if close != -1:
                emit_raw(text[i : close + 2])
                i = close + 2
                continue
        if ch == "$":
            close = text.find("$", i + 1)
            if close != -1 and close > i + 1:
                inner = text[i + 1 : close]
                if "\n" not in inner and " " not in inner and "\t" not in inner and len(inner) <= 120:
                    emit_raw(text[i : close + 1])
                    i = close + 1
                    continue
        match = _ENTITY_RE.match(text, i)
        if match:
            emit_raw(match.group(0))
            i = match.end()
            continue
        match = _EMAIL_RE.match(text, i)
        if match and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "._%+-")):
            emit_raw(match.group(0))
            i = match.end()
            continue
        prose.append(ch)
        i += 1
    flush_prose()
    return InlineMask(
        masked="".join(masked_parts),
        spans=spans,
        parts=parts,
        marker_open=marker_open,
        marker_close=marker_close,
    )


def restore_inline(
    translated: str,
    spans: list[str],
    marker_open: str,
    marker_close: str,
) -> str | None:
    """Put original spans back in place of markers; None if markers were damaged."""
    if not spans:
        return translated
    if not marker_open or not marker_close:
        return None
    if translated.count(marker_open) != len(spans) or translated.count(marker_close) != len(spans):
        return None
    pattern = re.compile(
        re.escape(marker_open) + r"\s*P\s*(\d+)\s*" + re.escape(marker_close)
    )
    matches = list(pattern.finditer(translated))
    if len(matches) != len(spans):
        return None
    seen: set[int] = set()
    pieces: list[str] = []
    pos = 0
    for match in matches:
        index = int(match.group(1))
        if index < 0 or index >= len(spans) or index in seen:
            return None
        seen.add(index)
        pieces.append(translated[pos : match.start()])
        pieces.append(spans[index])
        pos = match.end()
    pieces.append(translated[pos:])
    if len(seen) != len(spans):
        return None
    return "".join(pieces)


def translate_segment(text: str) -> Segment:
    mask = mask_inline(text)
    if not mask.spans:
        return Segment(kind="translate", text=text)
    return Segment(
        kind="translate",
        text=text,
        masked=mask.masked,
        spans=mask.spans,
        marker_open=mask.marker_open,
        marker_close=mask.marker_close,
        parts=mask.parts,
    )


def _raw(segments: list[Segment], text: str) -> None:
    if text:
        segments.append(Segment(kind="raw", text=text))


def _add_line_content(segments: list[Segment], content: str) -> None:
    """Translate trimmed line content and keep edge whitespace raw."""
    stripped = content.strip()
    if not stripped:
        _raw(segments, content)
        return
    lead_len = len(content) - len(content.lstrip())
    trail_start = len(content.rstrip())
    if lead_len:
        _raw(segments, content[:lead_len])
    segments.append(translate_segment(content[lead_len:trail_start]))
    if trail_start < len(content):
        _raw(segments, content[trail_start:])


# ---------------------------------------------------------------------------
# .txt
# ---------------------------------------------------------------------------


def parse_txt(text: str) -> FormatDocument:
    """Split a text file into blank-line separated paragraphs."""
    if not text:
        return FormatDocument("txt", [])
    if not text.strip():
        return FormatDocument("txt", [Segment(kind="raw", text=text)])
    segments: list[Segment] = []
    lines = text.splitlines(keepends=True)
    i = 0
    count = len(lines)
    while i < count:
        if lines[i].strip() == "":
            j = i
            while j < count and lines[j].strip() == "":
                j += 1
            _raw(segments, "".join(lines[i:j]))
            i = j
            continue
        j = i
        while j < count and lines[j].strip() != "":
            j += 1
        block = "".join(lines[i:j])
        stripped = block.strip()
        if stripped:
            lead_len = len(block) - len(block.lstrip())
            trail_start = len(block.rstrip())
            if lead_len:
                _raw(segments, block[:lead_len])
            segments.append(translate_segment(stripped))
            if trail_start < len(block):
                _raw(segments, block[trail_start:])
        else:
            _raw(segments, block)
        i = j
    return FormatDocument("txt", segments)


# ---------------------------------------------------------------------------
# .md
# ---------------------------------------------------------------------------

_MD_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_MD_HEADING_RE = re.compile(r"^(\s{0,3}#{1,6})(\s+)")
_MD_HEADING_SUFFIX_RE = re.compile(r"(\s+#+\s*)$")
_MD_LIST_RE = re.compile(r"^(\s*(?:[-*+]|\d{1,9}[.)])\s+)")
_MD_QUOTE_RE = re.compile(r"^(\s*(?:>\s*)+)")
_MD_HR_RE = re.compile(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$")
_MD_SETEXT_RE = re.compile(r"^\s*(=+|-+)\s*$")
_MD_REFDEF_RE = re.compile(r"^\s*\[[^\]]+\]:\s*")
_MD_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")
_MD_HTML_BLOCK_RE = re.compile(r"^\s*<(script|style|pre|code|textarea)\b", re.IGNORECASE)
_MD_HTML_RAW_RE = re.compile(r"^\s*(<!--|<!DOCTYPE|<script|<style|<pre)", re.IGNORECASE)
_MD_TASK_RE = re.compile(r"^\[[ xX]\]\s+")


def _parse_markdown_table_line(segments: list[Segment], body: str) -> None:
    pieces = body.split("|")
    for index, piece in enumerate(pieces):
        if index > 0:
            _raw(segments, "|")
        _add_line_content(segments, piece)


def _parse_markdown_line(segments: list[Segment], body: str) -> None:
    if not body.strip():
        _raw(segments, body)
        return
    if _MD_HR_RE.match(body) or _MD_SETEXT_RE.match(body) or _MD_REFDEF_RE.match(body):
        _raw(segments, body)
        return
    if _MD_HTML_RAW_RE.match(body):
        _raw(segments, body)
        return
    if body.startswith("    ") or body.startswith("\t"):
        _raw(segments, body)
        return

    match = _MD_HEADING_RE.match(body)
    if match:
        _raw(segments, match.group(1) + match.group(2))
        rest = body[match.end() :]
        suffix = _MD_HEADING_SUFFIX_RE.search(rest)
        suffix_text = ""
        if suffix:
            suffix_text = rest[suffix.start() :]
            rest = rest[: suffix.start()]
        _add_line_content(segments, rest)
        _raw(segments, suffix_text)
        return

    quote = _MD_QUOTE_RE.match(body)
    if quote:
        _raw(segments, quote.group(1))
        body = body[quote.end() :]
        if not body.strip():
            return
        match = _MD_HEADING_RE.match(body)
        if match:
            _raw(segments, match.group(1) + match.group(2))
            rest = body[match.end() :]
            suffix = _MD_HEADING_SUFFIX_RE.search(rest)
            suffix_text = ""
            if suffix:
                suffix_text = rest[suffix.start() :]
                rest = rest[: suffix.start()]
            _add_line_content(segments, rest)
            _raw(segments, suffix_text)
            return
        if body.startswith("    ") or body.startswith("\t"):
            _raw(segments, body)
            return

    while True:
        match = _MD_LIST_RE.match(body)
        if not match:
            break
        _raw(segments, match.group(1))
        body = body[match.end() :]
        task = _MD_TASK_RE.match(body)
        if task:
            _raw(segments, task.group(0))
            body = body[task.end() :]

    stripped = body.strip()
    if _MD_TABLE_SEP_RE.match(body):
        _raw(segments, body)
        return
    if stripped.startswith("|"):
        _parse_markdown_table_line(segments, body)
        return
    _add_line_content(segments, body)


def parse_markdown(text: str) -> FormatDocument:
    segments: list[Segment] = []
    lines = text.splitlines(keepends=True)
    index = 0
    line_count = len(lines)

    # YAML front matter at the very start (only if a closing line exists nearby).
    if lines and lines[0].strip() == "---":
        close_index: int | None = None
        for probe in range(1, min(line_count, 500)):
            if lines[probe].strip() in ("---", "..."):
                close_index = probe
                break
        if close_index is not None:
            for k in range(close_index + 1):
                _raw(segments, lines[k])
            index = close_index + 1

    fence_char: str | None = None
    fence_len = 0
    html_block_end: str | None = None

    while index < line_count:
        line = lines[index]
        body = line.rstrip("\r\n")
        ending = line[len(body) :]

        if html_block_end is not None:
            _raw(segments, body)
            if html_block_end.lower() in body.lower():
                html_block_end = None
            _raw(segments, ending)
            index += 1
            continue

        if fence_char is not None:
            _raw(segments, body)
            _raw(segments, ending)
            if re.match(r"^\s*" + re.escape(fence_char) + r"{" + str(fence_len) + r",}\s*$", body):
                fence_char = None
            index += 1
            continue

        fence_match = _MD_FENCE_RE.match(body)
        if fence_match:
            run = fence_match.group(1)
            fence_char = run[0]
            fence_len = len(run)
            _raw(segments, body)
            _raw(segments, ending)
            index += 1
            continue

        html_match = _MD_HTML_BLOCK_RE.match(body)
        if html_match:
            tag = html_match.group(1).lower()
            _raw(segments, body)
            if not re.search(r"</" + tag + r">", body, re.IGNORECASE):
                html_block_end = "</" + tag + ">"
            _raw(segments, ending)
            index += 1
            continue

        if body.lstrip().startswith("<!--") and "-->" not in body:
            _raw(segments, body)
            _raw(segments, ending)
            html_block_end = "-->"
            index += 1
            continue

        _parse_markdown_line(segments, body)
        _raw(segments, ending)
        index += 1

    return FormatDocument("md", segments)


# ---------------------------------------------------------------------------
# .srt / .vtt
# ---------------------------------------------------------------------------


def _parse_subtitle(text: str, fmt: str) -> FormatDocument:
    """Keep cue identifiers, timestamps and settings raw; translate cue text.

    Each cue payload line is translated separately so multi-line cues keep their
    line structure. VTT tags (e.g. `<v Speaker>`, `<c.yellow>`, `<00:00:01.500>`)
    are masked inline by `translate_segment`.
    """
    segments: list[Segment] = []
    lines = text.splitlines(keepends=True)
    count = len(lines)
    i = 0
    while i < count:
        if lines[i].strip() == "":
            _raw(segments, lines[i])
            i += 1
            continue
        j = i
        while j < count and lines[j].strip() != "":
            j += 1
        block = lines[i:j]
        timing_index: int | None = None
        for k, line in enumerate(block):
            if "-->" in line:
                timing_index = k
                break
        if timing_index is None:
            for line in block:
                _raw(segments, line)
        else:
            for k in range(timing_index + 1):
                _raw(segments, block[k])
            for line in block[timing_index + 1 :]:
                body = line.rstrip("\r\n")
                ending = line[len(body) :]
                _add_line_content(segments, body)
                _raw(segments, ending)
        i = j
    return FormatDocument(fmt, segments)


def parse_format(text: str, fmt: str) -> FormatDocument:
    if fmt == "txt":
        return parse_txt(text)
    if fmt == "md":
        return parse_markdown(text)
    if fmt in ("srt", "vtt"):
        return _parse_subtitle(text, fmt)
    raise ValueError(f"unsupported format: {fmt}")
