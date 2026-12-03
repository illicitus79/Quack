import re

from quack_wake import words


_CONCERN = re.compile(
    r"^(?:i(?:'m| am) (?:really |so )?sorry (?:to hear|you|that)|"
    r"that sounds (?:really |very |incredibly )?(?:hard|tough|painful|stressful|overwhelming|scary)|"
    r"my condolences|i can (?:hear|see) how (?:hard|upsetting|painful))\b", re.IGNORECASE,
)
_TONE_CUES = tuple((tone, re.compile(pattern, re.IGNORECASE)) for tone, pattern in (
    ("Cheerful", r"^(?:congratulations|congrats|well done|nice work|happy birthday|"
                 r"that(?:'s| is) (?:such )?(?:great|wonderful|fantastic|excellent|exciting) news)\b"),
    ("Excited", r"^(?:wow[,! ]|you did it\s*!|that(?:'s| is) (?:amazing|incredible|fantastic)\s*!)"),
    ("Warm", r"\b(?:i(?:'m| am) (?:really |so )?(?:glad|happy) (?:for you|you(?:'re| are) here)|"
             r"i(?:'m| am) here (?:for|with) you|you (?:worked hard for this|can be proud|earned this)|"
             r"thank you for (?:sharing|telling me)|i(?:'m| am) proud of you)\b"),
    ("Calm", r"\b(?:take (?:a (?:slow|deep) breath|your time)|one step at a time|"
             r"there(?:'s| is) no rush|when you(?:'re| are) ready|let(?:'s| us) slow down)\b"),
))
_SUPPORT_QUESTION = re.compile(r"^(?:what would help|would it help|do you want to talk|would you like to talk)\b", re.IGNORECASE)
_DISTRESS = re.compile(r"\b(?:had a (?:rough|hard|bad) day|i(?:'m| am| feel) (?:really |so )?(?:upset|overwhelmed|scared|worried)|"
                       r"i(?:'m| am) having a (?:rough|hard) time)\b", re.IGNORECASE)


def sentence_tone(sentence, *, context="", previous=""):
    text = sentence.replace("’", "'").lstrip(" \t\n#*_\"“")
    if _CONCERN.search(text):
        return "Concerned"
    for tone, cue in _TONE_CUES:
        if cue.search(text):
            return tone
    if _SUPPORT_QUESTION.search(text):
        if _CONCERN.search(previous.replace("’", "'")) or _DISTRESS.search(context.replace("’", "'")):
            return "Warm"
    return "Neutral"


def wants_slower_repeat(text):
    tokens = words(text)
    if tokens[:1] == ("quack",):
        tokens = tokens[1:]
    if tokens[:2] in {("can", "you"), ("could", "you"), ("would", "you")}:
        tokens = tokens[2:]
    if tokens[:1] == ("please",):
        tokens = tokens[1:]
    if tokens[-1:] == ("please",):
        tokens = tokens[:-1]
    if tokens[-1:] not in {("slower",), ("slowly",)}:
        return False
    request = tokens[:-1]
    if request[-1:] == ("more",):
        request = request[:-1]
    return request in {
        ("say", "that", "again"), ("say", "it", "again"), ("repeat", "that"),
        ("repeat", "it"), ("repeat", "your", "last", "reply"),
    }
