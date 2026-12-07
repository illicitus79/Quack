def say(notebook, text):
    return notebook.reply(text)


def test_save_and_find_note(notebook):
    assert say(notebook, "Save a note under Travel: Pack a charger.") == "Saved your note under Travel. Pack a charger."
    assert "Pack a charger." in say(notebook, "Is there any note related to charger?")
    assert say(notebook, "Show my note topics.") == "Here are your note topics.\n1. Travel"
    assert "Pack a charger." in say(notebook, "Show my notes under Travel.")
    assert say(notebook, "Read my latest note.") == "Your latest note says: Pack a charger."


def test_file_note(notebook):
    say(notebook, "Take a note: the bins go out on Tuesday.")
    assert say(notebook, "File my note about the bins under Home.") == "Filed your note under Home."


def test_lists(notebook):
    assert say(notebook, "Create a list called weekend errands.") == "Created your weekend errands list."
    assert say(notebook, "Add stamps to my weekend errands list.") == "Added stamps to your weekend errands list."
    assert say(notebook, "Check off stamps on my weekend errands list.").startswith("Checked off stamps")
    assert say(notebook, "What's left on my weekend errands list?").startswith("Everything")
    assert say(notebook, "Uncheck stamps on my weekend errands list.").startswith("Unchecked stamps")
    assert say(notebook, "Rename stamps to postage on my weekend errands list.").startswith("Changed stamps")
    assert say(notebook, "What's on my weekend errands list?").endswith("1. postage")
    assert say(notebook, "Remove postage from my weekend errands list.").startswith("Removed postage")
    assert say(notebook, "Rename my weekend errands list to Saturday.").endswith("to Saturday.")
    assert say(notebook, "Show my lists.") == "Here are your lists.\n1. Saturday"


def test_tasks_and_reminders(notebook):
    assert say(notebook, "Add a task to book a hotel.") == "Added task 1. book a hotel."
    assert say(notebook, "Mark task 1 done.") == "Completed task 1. book a hotel."
    assert say(notebook, "Reopen task 1.") == "Reopened task 1. book a hotel."
    assert "book a hotel" in say(notebook, "Show open tasks.")
    assert say(notebook, "Remind me in 20 minutes to check the laundry.").startswith("Reminder 1 set for")
    assert "check the laundry" in say(notebook, "Show my reminders.")
    assert say(notebook, "Cancel reminder 1.") == "Cancelled reminder 1. check the laundry."


def test_ordinary_chat_is_not_a_command(notebook):
    for text in ("Why is the sky blue?", "Tell me a joke.", "Can you help me plan a trip?"):
        assert say(notebook, text) is None


def test_notes_start_with_a_capital_but_keep_names(notebook):
    assert say(notebook, "Take a note that the bins go out on Tuesday.") == "Saved your note. The bins go out on Tuesday."
    assert say(notebook, "Take a note: iPhone charger is in the drawer") == "Saved your note. iPhone charger is in the drawer"
