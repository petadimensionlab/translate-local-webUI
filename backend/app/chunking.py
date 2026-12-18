"""Lossless atom splitting and chunk helpers for long-text translation."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

FULL_STOPS = "。！？｡"
ASCII_STOPS = ".?!"
CLOSING_MARKS = "」』）】〉》〕”’\"'"
CJK_CLAUSE_PUNCT = "、，；："
ASCII_CLAUSE_PUNCT = ",;:"

TokenCounter = Callable[[str], Awaitable[int]]


@dataclass
class Atom:
    text: str
    sep_before: str = ""


@dataclass
class ParsedText:
    atoms: list[Atom]
    trailing: str = ""

    def chunk_text(self, start: int, end: int) -> str:
        """Text of atoms[start:end]; excludes sep_before of the first atom."""
        parts = [self.atoms[start].text]
        for index in range(start + 1, end):
            parts.append(self.atoms[index].sep_before)
            parts.append(self.atoms[index].text)
        return "".join(parts)


def _ends_sentence(text: str) -> bool:
    stripped = text.rstrip()
    while stripped and stripped[-1] in CLOSING_MARKS:
        stripped = stripped[:-1]
    if not stripped:
        return False
    last = stripped[-1]
    return last in FULL_STOPS or last in ASCII_STOPS


def parse_text(text: str) -> ParsedText:
    """Split text into sentence-like atoms and whitespace separators.

    Joining `sep_before + atom.text` for every atom, plus `trailing`, reproduces
    the original text exactly.
    """
    atoms: list[Atom] = []
    trailing = ""
    n = len(text)
    i = 0

    while i < n and text[i].isspace():
        i += 1
    pending_sep = text[:i]
    if i == n:
        return ParsedText(atoms=[], trailing=text)

    while i < n:
        buf: list[str] = []
        done = False
        while i < n:
            ch = text[i]
            if ch.isspace():
                j = i
                while j < n and text[j].isspace():
                    j += 1
                ws = text[i:j]
                current = "".join(buf)
                if j == n:
                    atoms.append(Atom(current, pending_sep))
                    trailing = ws
                    pending_sep = ""
                    i = n
                    done = True
                    break
                if "\n" in ws or "\r" in ws or _ends_sentence(current):
                    atoms.append(Atom(current, pending_sep))
                    pending_sep = ws
                    i = j
                    done = True
                    break
                buf.append(ws)
                i = j
                continue

            if ch in FULL_STOPS:
                buf.append(ch)
                i += 1
                while i < n and text[i] in CLOSING_MARKS:
                    buf.append(text[i])
                    i += 1
                if i < n and not text[i].isspace():
                    atoms.append(Atom("".join(buf), pending_sep))
                    pending_sep = ""
                    done = True
                    break
                continue

            buf.append(ch)
            i += 1

        if done:
            continue
        current = "".join(buf)
        if current:
            atoms.append(Atom(current, pending_sep))
        pending_sep = ""
        break

    return ParsedText(atoms=atoms, trailing=trailing)


def clause_split(text: str) -> list[tuple[str, str]]:
    """Split text at clause punctuation.

    Returns (piece_text, sep_before) pairs. Concatenating
    `sep_before + piece_text` for every piece reproduces `text` exactly.
    """
    pieces: list[tuple[str, str]] = []
    n = len(text)
    start = 0
    i = 0
    pending_sep = ""
    while i < n:
        ch = text[i]
        if ch in CJK_CLAUSE_PUNCT:
            i += 1
            while i < n and text[i] in CLOSING_MARKS:
                i += 1
            pieces.append((text[start:i], pending_sep))
            start = i
            pending_sep = ""
            continue
        if ch in ASCII_CLAUSE_PUNCT:
            j = i + 1
            while j < n and text[j] in " \t":
                j += 1
            if j > i + 1 and j < n:
                pieces.append((text[start : i + 1], pending_sep))
                start = j
                pending_sep = text[i + 1 : j]
                i = j
                continue
        i += 1
    if start < n:
        pieces.append((text[start:], pending_sep))
    elif not pieces:
        pieces.append((text, ""))
    if len(pieces) <= 1:
        return [(text, "")]
    return pieces


@dataclass
class Unit:
    text: str
    sep_before: str = ""


def _join_units(units: list[Unit]) -> str:
    parts = [units[0].text]
    for unit in units[1:]:
        parts.append(unit.sep_before)
        parts.append(unit.text)
    return "".join(parts)


def _is_whitespace(ch: str) -> bool:
    return ch.isspace()


async def _force_split(text: str, sep_before: str, budget: int, token_count: TokenCounter) -> list[Unit]:
    """Split a single atom at a token boundary without dropping any characters."""
    units: list[Unit] = []
    remaining = text
    pending_sep = sep_before
    while remaining:
        total = await token_count(remaining)
        if total <= budget:
            units.append(Unit(remaining, pending_sep))
            break
        # Binary search the largest prefix that fits in `budget` tokens.
        lo = 1
        hi = len(remaining)
        best = 0
        while lo <= hi:
            mid = (lo + hi) // 2
            count = await token_count(remaining[:mid])
            if count <= budget:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        if best <= 0:
            raise ValueError("token budget too small for even one character")
        # Prefer splitting before a whitespace run so the space becomes sep_before.
        whitespace_pos = -1
        for pos in range(best - 1, 0, -1):
            if _is_whitespace(remaining[pos]) and not _is_whitespace(remaining[pos - 1]):
                whitespace_pos = pos
                break
        if whitespace_pos > 0:
            ws_end = whitespace_pos
            while ws_end < len(remaining) and _is_whitespace(remaining[ws_end]):
                ws_end += 1
            prefix = remaining[:whitespace_pos]
            ws = remaining[whitespace_pos:ws_end]
            rest = remaining[ws_end:]
            if rest:
                units.append(Unit(prefix, pending_sep))
                pending_sep = ws
                remaining = rest
                continue
        prefix = remaining[:best]
        rest = remaining[best:]
        units.append(Unit(prefix, pending_sep))
        pending_sep = ""
        remaining = rest
    return units


async def expand_unit(text: str, sep_before: str, budget: int, token_count: TokenCounter) -> list[Unit]:
    """Split one atom into units that each fit `budget` tokens (losslessly)."""
    if await token_count(text) <= budget:
        return [Unit(text, sep_before)]
    pieces = clause_split(text)
    if len(pieces) > 1:
        units: list[Unit] = []
        for piece_text, piece_sep in pieces:
            piece_sep = sep_before if not units else piece_sep
            if await token_count(piece_text) <= budget:
                units.append(Unit(piece_text, piece_sep))
            else:
                units.extend(await _force_split(piece_text, piece_sep, budget, token_count))
        return units
    return await _force_split(text, sep_before, budget, token_count)


@dataclass
class SourceChunk:
    text: str
    sep_before: str


async def plan_chunks(
    parsed: ParsedText,
    budget: int,
    token_count: TokenCounter,
) -> list[SourceChunk]:
    """Group atoms into chunks under `budget` tokens, preserving every separator.

    Reassembling `sep_before + translated_text` for every chunk, then `parsed.trailing`,
    reproduces the original text's whitespace layout exactly.
    """
    units: list[Unit] = []
    for atom in parsed.atoms:
        if await token_count(atom.text) <= budget:
            units.append(Unit(atom.text, atom.sep_before))
        else:
            units.extend(await expand_unit(atom.text, atom.sep_before, budget, token_count))
    if not units:
        return []

    chunks: list[SourceChunk] = []
    current: list[Unit] = []
    current_tokens = 0
    for unit in units:
        count = await token_count(unit.text)
        if current and current_tokens + count > budget:
            chunks.append(SourceChunk(_join_units(current), current[0].sep_before))
            current = []
            current_tokens = 0
        current.append(unit)
        current_tokens += count
    if current:
        chunks.append(SourceChunk(_join_units(current), current[0].sep_before))
    return chunks


async def plan_text_chunks(
    text: str,
    budget: int,
    token_count: TokenCounter,
) -> tuple[list[SourceChunk], str]:
    """Return chunks and trailing whitespace for a full text."""
    parsed = parse_text(text)
    chunks = await plan_chunks(parsed, budget, token_count)
    return chunks, parsed.trailing
