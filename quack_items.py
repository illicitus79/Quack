"""Split a spoken or typed phrase into separate list items."""
import re

from quack_wake import WORD, words


# Phrases with "and" that are one thing on a shopping list.
PAIRS = tuple(words(pair) for pair in (
    "salt and pepper", "fish and chips", "mac and cheese", "macaroni and cheese", "bread and butter",
    "peanut butter and jelly", "ham and cheese", "cookies and cream", "oil and vinegar",
    "sweet and sour", "half and half", "gin and tonic", "arts and crafts", "nuts and bolts",
    "pots and pans",
))
SKIPPABLE = frozenset(("and", "a", "an", "some", "the", "also", "plus"))


def _contains(tokens, part):
    return any(tokens[index:index + len(part)] == part for index in range(len(tokens)))


def _has_pair(text):
    tokens = words(text)
    return any(_contains(tokens, pair) for pair in PAIRS)


def split_items(phrase):
    """Split on commas. A list with commas may also end in 'and' instead of a last comma."""
    parts = [part.strip() for part in re.split(r",\s*(?:and\s+)?", phrase, flags=re.IGNORECASE) if part.strip()]
    if len(parts) > 1 and not re.search(r",\s*and\s+[^,]*$", phrase, re.IGNORECASE) and not _has_pair(parts[-1]):
        parts[-1:] = [part for part in re.split(r"\s+and\s+", parts[-1], flags=re.IGNORECASE) if part]
    return parts


def may_hold_several(phrase):
    """True when only a model could tell whether a phrase without commas is more than one item."""
    tokens = words(phrase)
    return "," not in phrase and "and" in tokens and tokens not in PAIRS


def checked_split(phrase, suggestion):
    """Return the suggested items as written in the phrase, or None if any word was changed or lost."""
    found = list(WORD.finditer(phrase))
    tokens = tuple(match.group().casefold().replace("’", "'") for match in found)
    items, spans, position = [], [], 0
    for item in suggestion:
        wanted = words(item) if isinstance(item, str) else ()
        if wanted in ((), ("and",)):
            continue
        while position < len(tokens) and tokens[position] in SKIPPABLE and tokens[position] != wanted[0]:
            position += 1
        end = position + len(wanted)
        if tokens[position:end] != wanted:
            return None
        items.append(phrase[found[position].start():found[end - 1].end()])
        spans.append((position, end))
        position = end
    if len(items) < 2 or any(token not in SKIPPABLE for token in tokens[position:]):
        return None
    for pair in PAIRS:
        for start in range(len(tokens)):
            if tokens[start:start + len(pair)] == pair and not any(
                    first <= start and start + len(pair) <= last for first, last in spans):
                return None
    return items
