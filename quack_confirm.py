"""Hold a change that needs a spoken or typed yes before it happens."""
import time

from quack_wake import words


YES = frozenset((
    "yes", "yes please", "yeah", "yep", "sure", "confirm", "do it", "go ahead",
    "yes delete it", "delete it", "yes do it", "yes save it",
))
NO = frozenset(("no", "no thanks", "nope", "cancel", "never mind", "keep it", "don't", "stop"))
WAIT_SECONDS = 90  # The question may take a while to be read aloud.


class Confirmation:
    def __init__(self):
        self.pending = None

    def ask(self, question, action):
        self.pending = (action, time.monotonic() + WAIT_SECONDS)
        return question

    def answer(self, text):
        """Handle a yes or no to the last question. Anything else drops it and returns None."""
        if self.pending is None:
            return None
        (action, expires), self.pending = self.pending, None
        reply = " ".join(words(text))
        reply = reply.removeprefix("quack ")
        if time.monotonic() > expires:
            return None
        if reply in YES:
            return action()
        if reply in NO:
            return "Okay, I left it as it was."
        return None

    def forget(self):
        self.pending = None
