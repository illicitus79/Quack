import pytest

from quack_context import relevant_entries


@pytest.fixture
def filled(notebook):
    notebook.save_note("The bins go out on Tuesday.", "Home")
    notebook.save_note("The cabin wifi password is on the fridge.")
    notebook.save_note("Dentist appointment is next Friday.")
    notebook.add_items("shopping", ["milk"])
    notebook.planner.add_task("send the tax form")
    return notebook


@pytest.mark.parametrize("question, found", [
    ("When do the bins go out?", "Note: The bins go out on Tuesday."),
    ("where's the wifi password", "Note: The cabin wifi password is on the fridge."),
    ("Is milk on my shopping list?", "On the shopping list: milk"),
    ("Did I send the tax form?", "Task, open: send the tax form"),
])
def test_finds_the_matching_entry(filled, question, found):
    assert relevant_entries(filled, question) == [found]


@pytest.mark.parametrize("question", [
    "When is my car service appointment?",  # Shares one word with the dentist note.
    "Why is the sky blue?",
    "Tell the dentist I said hello.",  # Not a question.
    "What are my notes?",
])
def test_adds_nothing_when_unsure(filled, question):
    assert relevant_entries(filled, question) == []
