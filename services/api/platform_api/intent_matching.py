"""Conservative local intent matching: no embeddings, model calls or substring triggers."""

import re
import unicodedata

WORDS = re.compile(r"[^\W_]+", re.UNICODE)
PREFIXES = (
    ("i", "would", "like", "to"),
    ("i", "would", "like"),
    ("i", "want", "to"),
    ("i", "want"),
    ("i", "need", "to"),
    ("i", "need"),
    ("could", "you"),
    ("can", "you"),
    ("would", "you"),
    ("help", "me"),
    ("show", "me"),
    ("please",),
    ("get",),
)
NEGATION = {"no", "not", "never", "dont", "don't", "cannot", "cant", "can't"}


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def intent_key(text):
    # Strip only common request wrappers, not words from the middle. Preserve
    # negation, additional context, and compound requests rather than guessing.
    if len(text) > 200:
        return ()
    words = tuple(WORDS.findall(normalized(text).replace("’", "'").replace("'", "")))
    if not words or NEGATION.intersection(words):
        return ()
    for _ in range(4):
        prefix = next((p for p in PREFIXES if words[: len(p)] == p and len(words) > len(p)), None)
        if not prefix:
            break
        words = words[len(prefix) :]
    if len(words) > 1 and words[-1] in {"please", "thanks"}:
        words = words[:-1]
    return words


def match_trigger(triggers, text):
    command = normalized(text)
    if not command or command == "/cancel":
        return None
    literal = []
    for trigger in triggers:
        phrases = [trigger["phrase"], *trigger.get("aliases", [])]
        if any(normalized(phrase) == command for phrase in phrases):
            literal.append(trigger)
    if literal:
        return literal[0] if len(literal) == 1 else None
    incoming = intent_key(text)
    if not incoming:
        return None
    matches = [
        trigger
        for trigger in triggers
        if trigger.get("matching", "exact") == "intent"
        and any(
            intent_key(phrase) == incoming
            for phrase in [trigger["phrase"], *trigger.get("aliases", [])]
        )
    ]
    return matches[0] if len(matches) == 1 else None
