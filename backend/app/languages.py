"""Languages supported by PLaMo 3 Translate (from the official README)."""

from __future__ import annotations

# code -> (Japanese display name, English display name)
SUPPORTED_LANGUAGES: dict[str, tuple[str, str]] = {
    "ja": ("日本語", "Japanese"),
    "en": ("英語", "English"),
    "zh-hans": ("中国語（簡体）", "Chinese (Simplified)"),
    "zh-hant": ("中国語（繁体）", "Chinese (Traditional)"),
    "ko": ("韓国語", "Korean"),
    "ar": ("アラビア語", "Arabic"),
    "az": ("アゼルバイジャン語", "Azerbaijani"),
    "be": ("ベラルーシ語", "Belarusian"),
    "bg": ("ブルガリア語", "Bulgarian"),
    "bn": ("ベンガル語", "Bengali"),
    "ca": ("カタルーニャ語", "Catalan"),
    "ceb": ("セブアノ語", "Cebuano"),
    "de": ("ドイツ語", "German"),
    "es": ("スペイン語", "Spanish"),
    "et": ("エストニア語", "Estonian"),
    "eu": ("バスク語", "Basque"),
    "fa": ("ペルシャ語", "Persian"),
    "fr": ("フランス語", "French"),
    "gu": ("グジャラート語", "Gujarati"),
    "he": ("ヘブライ語", "Hebrew"),
    "hi": ("ヒンディー語", "Hindi"),
    "hr": ("クロアチア語", "Croatian"),
    "hu": ("ハンガリー語", "Hungarian"),
    "hy": ("アルメニア語", "Armenian"),
    "id": ("インドネシア語", "Indonesian"),
    "it": ("イタリア語", "Italian"),
    "jv": ("ジャワ語", "Javanese"),
    "ka": ("ジョージア語", "Georgian"),
    "kk": ("カザフ語", "Kazakh"),
    "km": ("クメール語", "Khmer"),
    "lt": ("リトアニア語", "Lithuanian"),
    "lv": ("ラトビア語", "Latvian"),
    "ml": ("マラヤーラム語", "Malayalam"),
    "mr": ("マラーティー語", "Marathi"),
    "ms": ("マレー語", "Malay"),
    "my": ("ミャンマー語", "Burmese"),
    "ne": ("ネパール語", "Nepali"),
    "nl": ("オランダ語", "Dutch"),
    "pa": ("パンジャーブ語", "Punjabi"),
    "pl": ("ポーランド語", "Polish"),
    "ru": ("ロシア語", "Russian"),
    "si": ("シンハラ語", "Sinhala"),
    "sk": ("スロバキア語", "Slovak"),
    "sl": ("スロベニア語", "Slovenian"),
    "sr": ("セルビア語", "Serbian"),
    "sw": ("スワヒリ語", "Swahili"),
    "ta": ("タミル語", "Tamil"),
    "te": ("テルグ語", "Telugu"),
    "th": ("タイ語", "Thai"),
    "tl": ("タガログ語", "Tagalog"),
    "ur": ("ウルドゥー語", "Urdu"),
    "uz": ("ウズベク語", "Uzbek"),
    "vi": ("ベトナム語", "Vietnamese"),
}

LANGUAGE_CODES = tuple(SUPPORTED_LANGUAGES)

# Language codes accepted by the chat template but not advertised as supported
# languages in the README. Kept out of the API contract for now.
EXTRA_TEMPLATE_CODES = ("ja-easy",)


def is_supported_language(code: str) -> bool:
    return code in SUPPORTED_LANGUAGES


def language_list() -> list[dict]:
    return [
        {"code": code, "name_ja": ja, "name_en": en}
        for code, (ja, en) in SUPPORTED_LANGUAGES.items()
    ]
