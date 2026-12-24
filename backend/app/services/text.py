"""Clean patient text so that different spellings compare as equal, and detect its language."""

import re
import unicodedata

from app.models import Language

# Arabic letters that people swap freely, plus the Persian forms some keyboards produce.
LETTERS = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ة": "ه",
        "ى": "ي",
        "ئ": "ي",
        "ؤ": "و",
        "ء": None,
        "ـ": None,  # tatweel, the stretching line
        "ک": "ك",
        "گ": "ك",
        "ی": "ي",
        "پ": "ب",
        "ڤ": "ف",
        "'": None,
        "’": None,
        "‘": None,
        "`": None,
    }
)
ARABIC_LETTER = re.compile(r"[\u0621-\u064a\u066e-\u06d3]")
LATIN_LETTER = re.compile(r"[A-Za-z]")
BOOKING_REFERENCE = re.compile(r"\bCC-?[A-Z0-9]{8}\b", re.IGNORECASE)
# Arabic typed in Latin letters uses digits for sounds English lacks, such as y3awrni.
ARABIZI_WORD = re.compile(r"[a-z][2357][a-z]", re.IGNORECASE)


def ascii_digits(text: str) -> str:
    """Turn Arabic and Persian digits into 0-9. The length never changes."""
    return "".join(
        str(unicodedata.decimal(char)) if unicodedata.decimal(char, None) is not None else char
        for char in text
    )


def normalize(text: str) -> str:
    """Return lower-case words separated by single spaces, without accents or punctuation."""
    text = unicodedata.normalize("NFKC", text).casefold().translate(LETTERS)
    # Mn: Arabic vowel marks. Cf: invisible direction marks and joiners.
    text = "".join(char for char in text if unicodedata.category(char) not in ("Mn", "Cf"))
    text = re.sub(r"[\W_]+", " ", ascii_digits(text))
    text = re.sub(r"([\u0621-\u064a])\1{2,}", r"\1", text)  # stretched words: المممم
    return text.strip()


def detect_language(text: str) -> Language | None:
    """Return the main language of a message, or None if it has no letters (such as "2")."""
    # Its random letters and digits can look like Arabizi, and they say nothing about a language.
    text = BOOKING_REFERENCE.sub(" ", text)
    arabic = len(ARABIC_LETTER.findall(text))
    latin = len(LATIN_LETTER.findall(text))
    if not arabic and not latin:
        return None
    if arabic >= latin or ARABIZI_WORD.search(text):
        return Language.ARABIC
    return Language.ENGLISH
