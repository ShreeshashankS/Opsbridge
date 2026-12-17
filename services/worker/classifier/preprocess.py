"""Text normalisation shared by training and inference.

This module exists because of one failure mode: **train/serve skew**. If the
training script cleans text one way and the predictor cleans it another, the
model silently sees a different distribution in production than it was fitted
on, and nothing raises an error — accuracy just quietly drops.

Both `ml/training/train.py` and `classifier/predictor.py` import `clean_text`
from here. The version string is recorded in the model metadata so a mismatch
between an artifact and the current code is detectable.
"""

from __future__ import annotations

import re
import unicodedata

# Bump when the cleaning behaviour changes. The value is written into
# model.json, and the predictor warns if it disagrees with the artifact.
PREPROCESSING_VERSION = "1"

_QUOTES = str.maketrans(
    {
        "‘": "'",
        "’": "'",
        "“": '"',
        "”": '"',
        "–": "-",
        "—": "-",
        "…": "...",
        " ": " ",
    }
)

# Long digit runs are almost always transaction amounts or card fragments. Two
# customers writing "I was charged 200" and "I was charged 45.00" are making the
# same complaint; the specific figure is noise for intent classification.
_NUMBER = re.compile(r"\b\d[\d,.]*\b")

# Order matters: currency symbols first, then anything that is not a word
# character, whitespace, or an apostrophe.
_CURRENCY = re.compile(r"[$£€¥]")
_PUNCTUATION = re.compile(r"[^\w\s']+")
_APOSTROPHES = re.compile(r"(?<!\w)'|'(?!\w)")
_WHITESPACE = re.compile(r"\s+")

# A handful of fillers that carry no intent signal in support messages.
_FILLERS = re.compile(
    r"\b(?:hi|hello|hey|dear|please|thanks|thank you|kind regards|regards|cheers)\b"
)


def clean_text(text: str) -> str:
    """Normalise a support message into the form TF-IDF was fitted on.

    Conservative by design: it removes formatting noise and masks numbers, but
    keeps negation, question words and every content word. Aggressive cleaning
    (stop-word removal, stemming) measurably hurts on short queries like these,
    where "not" and "can" carry the entire meaning.
    """
    if not text:
        return ""

    normalised = unicodedata.normalize("NFKC", text).translate(_QUOTES)
    normalised = normalised.lower()

    normalised = _CURRENCY.sub(" ", normalised)
    normalised = _NUMBER.sub(" <num> ", normalised)
    normalised = _PUNCTUATION.sub(" ", normalised)
    normalised = _APOSTROPHES.sub("", normalised)
    normalised = _FILLERS.sub(" ", normalised)
    normalised = _WHITESPACE.sub(" ", normalised)

    return normalised.strip()


def clean_many(texts: list[str]) -> list[str]:
    return [clean_text(text) for text in texts]
