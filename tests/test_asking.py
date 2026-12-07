"""Everyday ways of asking to see saved things must be answered from the notebook, not by the chat model."""
import pytest


@pytest.fixture
def filled(notebook):
    notebook.save_note("Pack a charger.", "Travel")
    notebook.add_items("shopping", ["milk"])
    notebook.planner.add_task("book a hotel")
    return notebook


@pytest.mark.parametrize("text", [
    "Can you bring out all my notes?",
    "Bring up my notes.",
    "Could you bring me all of my notes",
    "Pull out my notes",
    "Give me all my notes",
    "Display my notes",
    "Let me see my notes",
    "Can I see all my notes?",
    "I want to see my notes",
    "I'd like to hear my notes",
    "What are my notes?",
    "What notes have I saved?",
    "Do I have any notes?",
    "Show me all the notes",
])
def test_asking_for_notes(filled, text):
    assert "Pack a charger." in (filled.reply(text) or "")


@pytest.mark.parametrize("text, expected", [
    ("Bring up my shopping list", "milk"),
    ("Let me see my shopping list", "milk"),
    ("Pull out my lists", "shopping"),
    ("Bring up my tasks", "book a hotel"),
    ("Can I see my tasks?", "book a hotel"),
])
def test_asking_for_lists_and_tasks(filled, text, expected):
    assert expected in (filled.reply(text) or "")


@pytest.mark.parametrize("text", [
    "Give me a packing list",
    "Give me some notes on photosynthesis",
    "Bring me up to speed on the news",
    "What are musical notes?",
    "I want to hear a story",
    "Can I see a picture?",
])
def test_requests_for_the_chat_model_are_left_alone(filled, text):
    assert filled.reply(text) is None
