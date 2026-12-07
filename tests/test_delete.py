def say(notebook, text):
    return notebook.reply(text)


def test_delete_note_needs_a_yes(notebook):
    say(notebook, "Take a note: the bins go out on Tuesday.")
    assert say(notebook, "Delete my note about the bins.").startswith("Delete this note? The bins go out on Tuesday.")
    assert notebook.notes() == ["The bins go out on Tuesday."]
    assert say(notebook, "Yes.") == "Deleted the note."
    assert notebook.notes() == []


def test_no_and_unrelated_replies_keep_the_note(notebook):
    say(notebook, "Take a note: pack a charger")
    say(notebook, "Delete my latest note")
    assert say(notebook, "No thanks") == "Okay, I left it as it was."
    say(notebook, "Delete my latest note")
    assert say(notebook, "Show my lists") == "You haven’t saved any lists yet."
    assert say(notebook, "Yes") is None  # The question was dropped.
    assert notebook.notes() == ["Pack a charger"]


def test_edit_note(notebook):
    say(notebook, "Save a note under Home: the bins go out on Tuesday.")
    assert "It will say: The bins go out on Monday." in say(
        notebook, "Change my note about the bins to say the bins go out on Monday.")
    assert say(notebook, "Yes please") == "Updated the note."
    assert notebook.notes_by_topic() == {"Home": ["The bins go out on Monday."]}


def test_ambiguous_note_is_not_touched(notebook):
    say(notebook, "Take a note: the blue bins")
    say(notebook, "Take a note: the green bins")
    assert say(notebook, "Delete my note about bins").startswith("I found more than one note")
    assert say(notebook, "Yes") is None
    assert len(notebook.notes()) == 2


def test_delete_task_and_reminder(notebook):
    say(notebook, "Add a task to book a hotel")
    assert say(notebook, "Delete task 1").startswith("Delete task 1, book a hotel?")
    assert say(notebook, "yes") == "Deleted task 1."
    assert notebook.planner.tasks() == []
    say(notebook, "Remind me in 20 minutes to check the laundry")
    assert say(notebook, "Delete reminder 1") == "Cancelled reminder 1. check the laundry."
    assert say(notebook, "Delete task 9").startswith("I couldn’t find that task")


def test_list_commands_still_work(notebook):
    notebook.add_items("shopping", ["note paper"])
    assert say(notebook, "Remove note paper from my shopping list").startswith("Removed note paper")
    notebook.add_items("apps", ["task manager"])  # "Add task …" by voice makes a task.
    assert say(notebook, "Remove task manager from my apps list").startswith("Removed task manager")


def test_clear_checked_items(notebook):
    notebook.add_items("shopping", ["milk", "eggs", "tea"])
    assert say(notebook, "Clear checked items from my shopping list") == "Nothing is checked off on your shopping list."
    notebook.set_list_item_completed("shopping", "milk", True)
    notebook.set_list_item_completed("shopping", "tea", True)
    assert say(notebook, "Remove completed items from my shopping list").startswith("Remove 2 checked items")
    assert say(notebook, "Yes") == "Cleared your shopping list."
    assert notebook.read_list("shopping")[1] == ["eggs"]
