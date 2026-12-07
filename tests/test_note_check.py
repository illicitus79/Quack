import pytest

from quack_note_check import is_faithful


# Outputs observed from granite3.1-moe:3b and hermes3:8b, plus a lost negation.
@pytest.mark.parametrize("original, cleaned", [
    ("um so the the bins go out on tuesday at 7:15", "The bins go out on Tuesday at 7:15."),
    ("i need to uh call the dentist about about the crown before friday", "I need to call the dentist about the crown before Friday."),
    ("remember that mum dont like cilantro", "Remember that mum doesn't like cilantro."),
    ("we was going to paint the fence but it rain so maybe next weekend", "We were going to paint the fence, but it rained, so maybe next weekend."),
    ("ask Priya whether the invoice for 450 dollars was paid", "Ask Priya whether the invoice for $450 was paid."),
    ("do not water the orchid more than once a week", "Do not water the orchid more than once a week."),
])
def test_accepts_grammar_fixes(original, cleaned):
    assert is_faithful(original, cleaned)


@pytest.mark.parametrize("original, cleaned", [
    ("um so the the bins go out on tuesday at 7:15", "The bins will be emptied on Tuesday at 7:15."),
    ("ask Priya whether the invoice for 450 dollars was paid", "Inquire Priya about the payment status of the invoice for 450 dollars."),
    ("idea for the garden put tomatoes along the south wall and basil in between",
     "idea for the garden: tomatoes along the south wall, basil in between. Existing topics: Home, Travel."),
    ("the wifi password for the cabin is on the fridge i think", "the wifi password for the cabin is on the fridge, I believe."),
    ("do not water the orchid more than once a week", "Water the orchid more than once a week."),
    ("call mum", ""),
])
def test_rejects_rewrites(original, cleaned):
    assert not is_faithful(original, cleaned)
