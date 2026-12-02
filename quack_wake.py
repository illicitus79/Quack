import re


WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)


def words(text):
    return tuple(match.group().casefold().replace("’", "'") for match in WORD.finditer(text))


class WakeGate:
    def __init__(self, wake_phrase, sleep_phrase):
        self.wake = words(wake_phrase)
        self.sleep = words(sleep_phrase)
        if not self.wake or not self.sleep or self.wake == self.sleep:
            raise ValueError("Enter two different phrases for Wake and Sleep.")
        self.awake = False

    def hear(self, text):
        """Return a state change and the part of the utterance to forward, if any."""
        tokens = words(text)
        if tokens == self.sleep:
            change = "sleep" if self.awake else None
            self.awake = False
            return change, ""
        woken = tokens[:len(self.wake)] == self.wake
        if not self.awake and not woken:
            return None, ""
        if woken:
            matches = list(WORD.finditer(text))
            text = text[matches[len(self.wake) - 1].end():].lstrip(" ,:;.!?–—-\t\n")
            tokens = tokens[len(self.wake):]
        command = tokens[1:] if tokens[:1] == ("quack",) else tokens
        if command[:1] == ("please",):
            command = command[1:]
        if command[-1:] == ("please",):
            command = command[:-1]
        if command == self.sleep:
            self.awake = False
            return "sleep", ""
        if not self.awake:
            self.awake = True
            return "wake", "" if tokens == ("wake", "up") else text
        return None, text
