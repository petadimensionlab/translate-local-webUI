from __future__ import annotations

import pytest

from app.chunking import clause_split, expand_unit, parse_text, plan_text_chunks


def _reassemble(parsed) -> str:
    parts = []
    for atom in parsed.atoms:
        parts.append(atom.sep_before)
        parts.append(atom.text)
    parts.append(parsed.trailing)
    return "".join(parts)


SAMPLES = [
    "",
    "   \n\t  ",
    "Hello world.",
    "Hello. World! Is this right? Yes.",
    "First line\nSecond line\n\nThird.",
    "日本語の文章です。これはテストです！",
    "「引用。」と続きます。次。",
    "句読点なしの長い文章がここにあります",
    "Mixed 日本語 and English. 次は？はい！",
    "A.B.C",
    "a,b; c: d. e",
    "  leading and trailing  \n",
    "改行\nなしの、区切り：テスト、です",
    "Mr. Smith went home. He slept.",
    "末尾。",
    "括弧（注）付き、テスト。終了）",
]


@pytest.mark.parametrize("text", SAMPLES)
def test_parse_text_is_lossless(text: str) -> None:
    parsed = parse_text(text)
    assert _reassemble(parsed) == text


@pytest.mark.parametrize("text", SAMPLES)
def test_clause_split_is_lossless(text: str) -> None:
    pieces = clause_split(text)
    assert "".join(sep + piece for piece, sep in pieces) == text
    assert pieces[0][1] == ""


@pytest.mark.asyncio
async def test_expand_unit_is_lossless() -> None:
    async def count(s: str) -> int:
        return max(1, len(s) // 3) if s else 0

    text = "これは長い文章で、途中で区切られます。しかし省略されません。"
    units = await expand_unit(text, "  ", 2, count)
    joined = "".join(u.sep_before + u.text for u in units)
    assert joined == "  " + text
    for unit in units:
        assert await count(unit.text) <= 2


@pytest.mark.asyncio
@pytest.mark.parametrize("text", SAMPLES)
async def test_plan_text_chunks_is_lossless(text: str) -> None:
    async def count(s: str) -> int:
        return max(1, len(s) // 4) if s else 0

    chunks, trailing = await plan_text_chunks(text, 3, count)
    rebuilt = "".join(ch.sep_before + ch.text for ch in chunks) + trailing
    assert rebuilt == text


@pytest.mark.asyncio
async def test_plan_chunks_groups_sentences() -> None:
    async def count(s: str) -> int:
        return 1 if s else 0

    text = "One. Two. Three."
    chunks, trailing = await plan_text_chunks(text, 1, count)
    assert trailing == ""
    assert [ch.sep_before + ch.text for ch in chunks] == ["One.", " Two.", " Three."]
