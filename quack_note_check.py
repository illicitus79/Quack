"""Check that a model's tidied note still says what was dictated."""
from collections import Counter

from quack_wake import words


FILLERS = frozenset("um uh er erm ah hmm like so well okay ok just actually basically".split())
# Words a grammar fix can reasonably add, drop or swap.
GRAMMAR = frozenset((
    "a an the and or but to of in on at for with from by as that this these those it its "
    "is are am was were be been being do does did don't doesn't didn't dont doesnt didnt "
    "has have had will would should could can may might i i'm i've i'll we we're you he she they them "
    "there their then than if when which who also".split()
))
NEGATIONS = frozenset("not no never nor none nothing nobody without cannot dont cant wont isnt arent".split())


def _negations(tokens):
    return sum(token in NEGATIONS or token.endswith("n't") or token in {"doesnt", "didnt"} for token in tokens)


def _variant(word, others):
    """Match plurals and tense changes such as rain and rained."""
    size = max(3, min(len(word), 5) - 1)
    return any(other[:size] == word[:size] and abs(len(other) - len(word)) <= 3 for other in others)


def is_faithful(original, cleaned):
    before, after = words(original), words(cleaned)
    if not after or _negations(before) != _negations(after):
        return False
    ignored = FILLERS | GRAMMAR
    added = [word for word in (Counter(after) - Counter(before)) if word not in ignored]
    if any(not _variant(word, before) for word in added):
        return False
    # Repeated words are stutters, so compare which words survive rather than how often.
    dropped = [word for word in set(before) - set(after) if word not in ignored]
    return sum(not _variant(word, after) for word in dropped) <= 1
