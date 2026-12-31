"""Wake phrase matching on transcribed speech.

No ready-made wake-word model knows the name SUZARIS, so short utterances are
transcribed on this computer and compared by sound-alike spelling.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

NAME = "suzaris"
_GREETINGS = {"hey", "hay", "hi", "hello", "ok", "okay", "yo", "a", "hey,"}


def _sound(word: str) -> str:
    word = re.sub(r"[^a-z]", "", word.lower())
    word = word.replace("z", "s").replace("ph", "f").replace("ou", "u").replace("oo", "u").replace("ue", "u")
    word = word.replace("y", "i").replace("x", "s")
    return re.sub(r"(.)\1+", r"\1", word)


_TARGET = _sound(NAME)


def _likeness(words: list[str]) -> float:
    heard = _sound("".join(words))
    return SequenceMatcher(None, heard, _TARGET).ratio() if len(heard) >= 5 else 0.0


def match_wake(text: str) -> tuple[bool, str]:
    """Return whether the text starts with the wake phrase, and what follows it."""
    words = text.split()
    for start in range(min(3, len(words))):
        greeted = start > 0 and re.sub(r"\W", "", words[start - 1].lower()) in _GREETINGS
        if start > 0 and not greeted:
            continue
        best = max(((_likeness(words[start:start + n]), n) for n in (1, 2, 3) if start + n <= len(words)),
                   default=(0, 0))
        if best[0] >= (0.76 if greeted else 0.86):
            return True, " ".join(words[start + best[1]:]).strip(" ,.!?-")
    return False, ""
