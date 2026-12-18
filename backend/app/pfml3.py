"""PFML3 prompt construction for PLaMo 3 Translate."""

from __future__ import annotations

from dataclasses import dataclass, field


class PromptValidationError(ValueError):
    """Raised when user text would corrupt the PFML3 prompt."""


RESERVED_MARKER = "<|plamo:"


@dataclass
class PromptOptions:
    source_lang: str | None = None
    target_lang: str = "ja"
    form: str | None = None  # plain / polite (only for target_lang == "ja")
    context: str | None = None
    glossary: list[tuple[str, str]] = field(default_factory=list)


def check_text(value: str, name: str, *, allow_empty: bool = False) -> None:
    """Reject reserved PFML tokens in user text (same rule as the chat template)."""
    if not isinstance(value, str):
        raise PromptValidationError(f"{name} must be a string")
    if not allow_empty and not value.strip():
        raise PromptValidationError(f"{name} must not be empty")
    if RESERVED_MARKER in value:
        raise PromptValidationError(f"{name} must not contain reserved PFML tokens (<|plamo:...)")


def _input_element(text: str, source_lang: str | None) -> str:
    parts = ["<|plamo:tag|>input"]
    if source_lang:
        parts.append("<|plamo:key|>lang<|plamo:val|>" + source_lang)
    parts.append("<|plamo:msg|>" + text)
    return "".join(parts)


def _output_element(target_lang: str, form: str | None, body: str = "") -> str:
    parts = [
        "<|plamo:tag|>output",
        "<|plamo:key|>lang<|plamo:val|>" + target_lang,
    ]
    if form:
        parts.append("<|plamo:key|>form<|plamo:val|>" + form)
    parts.append("<|plamo:msg|>" + body)
    return "".join(parts)


def build_prompt(
    text: str,
    options: PromptOptions,
    history: list[tuple[str, str]] | None = None,
) -> str:
    """Build a raw PFML3 prompt (without <|plamo:bos|>, which llama.cpp adds).

    Layout (official README):
      dataset translation
      [context]
      [history input/output pairs]
      [glossary]
      input (current source)
      output (empty body)

    When history is used, context comes right after dataset and glossary is placed
    immediately before the current input.
    """
    check_text(options.target_lang, "target_lang")
    if options.source_lang is not None:
        check_text(options.source_lang, "source_lang")
    if options.context:
        check_text(options.context, "context", allow_empty=True)
    if options.form is not None:
        if options.form not in ("plain", "polite"):
            raise PromptValidationError("form must be 'plain' or 'polite'")
        if options.target_lang != "ja":
            raise PromptValidationError('form is only valid when target_lang is "ja"')
    for index, (source_term, target_term) in enumerate(options.glossary):
        check_text(source_term, f"glossary[{index}].source")
        check_text(target_term, f"glossary[{index}].target")
    check_text(text, "text", allow_empty=True)

    parts = ["<|plamo:tag|>dataset<|plamo:msg|>translation"]

    if options.context:
        parts.append("<|plamo:tag|>context<|plamo:msg|>" + options.context)

    for source_text, target_text in history or []:
        check_text(source_text, "history.source", allow_empty=True)
        check_text(target_text, "history.target", allow_empty=True)
        parts.append(_input_element(source_text, options.source_lang))
        parts.append(_output_element(options.target_lang, options.form, target_text))

    if options.glossary:
        parts.append("<|plamo:tag|>glossary")
        for source_term, target_term in options.glossary:
            parts.append("<|plamo:index|>" + source_term + "<|plamo:item|>" + target_term)

    parts.append(_input_element(text, options.source_lang))
    parts.append(_output_element(options.target_lang, options.form))
    return "".join(parts)


def clean_completion(text: str) -> str:
    """Remove stray trailing PFML control tokens from a completion body."""
    cleaned = text
    while True:
        stripped = cleaned.rstrip()
        for suffix in ("<|plamo:tag|>", "<|plamo:bos|>"):
            if stripped.endswith(suffix):
                stripped = stripped[: -len(suffix)]
                cleaned = stripped
                break
        else:
            return cleaned


def completion_is_valid(text: str) -> bool:
    """A usable translation must be non-empty and contain no PFML control tokens."""
    if not text.strip():
        return False
    if RESERVED_MARKER in text:
        return False
    return True
