"""Read the parts of a message that must not be left to a model: a yes or a no to a preview, a
request to cancel, and limits such as "no peanuts" or "under 300".

English and Hinglish. When unsure, these functions say no or find nothing, which is the safe side:
an order is not placed, and the profile's own limits still apply.
"""

import re
from dataclasses import dataclass, field

from app.domain.profile import normalise_allergens

_YES = {
    "yes", "y", "yeah", "yep", "yup", "ya", "sure", "ok", "okay", "confirm", "confirmed", "proceed",
    "haan", "haa", "han", "ji", "theek", "thik", "chalega", "kardo", "हाँ", "हां", "जी", "ठीक",
}  # fmt: skip
_YES_PHRASES = (
    "go ahead", "place it", "place order", "place the order", "order it", "do it", "kar do",
    "kar de", "mangwa do", "book it", "looks good", "sounds good",
)  # fmt: skip
_POLITE = {
    "please", "pls", "plz", "the", "it", "this", "that", "is", "order", "place", "now", "go",
    "ahead", "do", "kar", "karo", "de", "hai", "bhai", "fine", "good", "great", "perfect", "looks",
    "sounds", "thanks", "thank", "you", "correct", "right", "all", "mangwa", "book", "है", "कर",
    "दो", "for", "me", "my", "i", "and", "again", "both",
}  # fmt: skip
_NO = {
    "no", "nope", "nah", "nahi", "nahin", "mat", "dont", "don't", "cancel", "stop", "not", "नहीं",
}  # fmt: skip
_NO_EXTRA = _POLITE | {"leave", "want", "karo", "rehne", "never", "mind", "anymore"}

_CANCEL = re.compile(r"\b(cancel|cancle|radd|rad|abort|call (?:it )?off)\b|रद्द", re.IGNORECASE)

# "No paneer" is a taste, not a dairy allergy, so foods like that count only after "allergic to".
_AVOIDABLE = {
    "dairy", "milk", "lactose", "gluten", "wheat", "soy", "soya", "peanut", "groundnut",
    "moongphali", "mungfali", "nut", "treenut", "cashew", "kaju", "almond", "badam", "egg", "anda",
    "shellfish", "seafood",
}  # fmt: skip
_ALLERGIC_TO = _AVOIDABLE | {
    "paneer", "cheese", "butter", "ghee", "cream", "curd", "prawn", "shrimp", "crab", "walnut",
    "pistachio", "pista", "fish", "sesame", "mustard",
}  # fmt: skip
_JOINERS = {"and", "or", "aur", "ya", "any", "no", "to", "is", "hai", "the", "se", "mujhe", "i"}


def _tokens(text: str) -> list[str]:
    # \w leaves out Devanagari vowel signs, so that whole block is added.
    return re.findall(r"[\w\u0900-\u097F]+(?:'[a-z]+)?", text.lower().replace("’", "'"))


def is_yes(text: str) -> bool:
    """True only for a plain yes. "Yes, but make it two" is not one, nor is "ok?"."""
    words = _tokens(text)
    if not words or "?" in text or words[0] == "is" or not set(words) <= _YES | _POLITE:
        return False
    sentence = f" {' '.join(words)} "
    return bool(set(words) & _YES) or any(f" {phrase} " in sentence for phrase in _YES_PHRASES)


def is_no(text: str) -> bool:
    words = set(_tokens(text))
    return bool(words & _NO) and words <= _NO | _NO_EXTRA


def wants_cancel(text: str) -> bool:
    return bool(_CANCEL.search(text))


@dataclass
class Stated:
    diet: str | None = None
    allergens: list[str] = field(default_factory=list)
    max_total: int | None = None


def _singular(word: str) -> str:
    return word.removesuffix("s") if len(word) > 3 else word


def _run(words: list[str], known: set[str]) -> list[str]:
    """The known words at the start of a list like "peanuts, milk or eggs please"."""
    found = []
    for word in words:
        if (single := _singular(word)) in known:
            found.append(single)
        elif word not in _JOINERS:
            break
    return found


def _allergens(text: str) -> list[str]:
    text = re.sub(r"\btree[\s-]*nuts?\b", "treenut", text.lower())
    found: list[str] = []
    for match in re.finditer(r"\b(?:no|without|avoid|bina|minus|skip)\s+(?=\w)", text):
        found += _run(_tokens(text[match.end() :])[:8], _AVOIDABLE)
    for match in re.finditer(r"\ballerg(?:y|ic|ies)\b", text):
        found += _run(_tokens(text[match.end() :])[:8], _ALLERGIC_TO)
        found += _run(_tokens(text[: match.start()])[::-1][:6], _ALLERGIC_TO)
    for match in re.finditer(r"\b(\w+)[\s-]free\b", text):
        found += _run([match[1]], _AVOIDABLE)
    for match in re.finditer(r"\b(\w+)\s+(?:nahi|nahin|mat)\b", text):
        found += _run([match[1]], _AVOIDABLE)
    return normalise_allergens(found)


def _diet(text: str) -> str | None:
    text = re.sub(r"\bnon[\s-]*veg(?:etarian)?\b", " ", text.lower().replace("’", "'"))
    text = re.sub(r"\b(?:not|no)\s+(?:a\s+)?(?:jain|vegetarian|veg)\b", " ", text)
    if re.search(r"\bjain\b", text):
        return "jain"
    if re.search(
        r"\bvegetarian\b|\b(?:i\s*am|i'm|im|main|mai|hum)\s+(?:a\s+)?(?:pure\s+)?veg\b"
        r"|\bpure\s+veg\b|\b(?:only|sirf)\s+veg\b|\bveg\s+only\b",
        text,
    ):
        return "veg"
    return "eggetarian" if re.search(r"\begg[ei]tarian\b", text) else None


_AMOUNT = r"(?:₹|rs\.?|inr)?\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(k)?\b"
_NOT_MONEY = r"(?!\s*(?:min|hour|hr|km|m\b|cal|kcal|g\b|people|dish|item|star))"
_NOT_EACH = r"(?!\s*(?:rs\.?|rupees)?\s*(?:each|per|a\s+(?:dish|plate|piece)))"
_LIMIT_BEFORE = re.compile(
    rf"\b(?:under|below|less than|within|max(?:imum)?|up\s*to|at most|not more than)\s+(?:of\s+)?"
    rf"{_AMOUNT}{_NOT_MONEY}{_NOT_EACH}"
)
_LIMIT_AFTER = re.compile(
    rf"{_AMOUNT}\s*(?:rs\.?|rupees|rupaye|rupay)?\s*(?:ke\s+andar|se\s+kam|tak\b|or\s+less|max\b)"
)


def _max_total(text: str) -> int | None:
    match = _LIMIT_BEFORE.search(text.lower()) or _LIMIT_AFTER.search(text.lower())
    if not match:
        return None
    amount = int(float(match[1].replace(",", "")) * (1000 if match[2] else 1))
    return amount if amount >= 20 else None


def stated_limits(text: str) -> Stated:
    return Stated(_diet(text), _allergens(text), _max_total(text))


def numbers_in(text: str) -> set[int]:
    return {
        int(float(n.replace(",", "")) * (1000 if k else 1))
        for n, k in re.findall(r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*(k\b)?", text.lower())
    }
