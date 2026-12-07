import pytest

from quack_items import checked_split, may_hold_several, split_items


@pytest.mark.parametrize("phrase, items", [
    ("milk, eggs and bread", ["milk", "eggs", "bread"]),
    ("milk, eggs, and bread", ["milk", "eggs", "bread"]),
    ("milk, salt and pepper", ["milk", "salt and pepper"]),
    ("milk, eggs, and salt and pepper", ["milk", "eggs", "salt and pepper"]),
    ("fish and chips", ["fish and chips"]),
    ("milk eggs and bread", ["milk eggs and bread"]),
    ("stamps", ["stamps"]),
])
def test_split_items(phrase, items):
    assert split_items(phrase) == items


def test_may_hold_several():
    assert may_hold_several("milk eggs and bread")
    assert not may_hold_several("salt and pepper")
    assert not may_hold_several("a charger")


# Suggestions observed from granite3.1-moe:3b and hermes3:8b.
@pytest.mark.parametrize("phrase, suggestion, items", [
    ("milk eggs and bread", ["milk", "eggs", "and", "bread"], ["milk", "eggs", "bread"]),
    ("apples bananas and some yogurt", ["apples", "bananas", "yogurt"], ["apples", "bananas", "yogurt"]),
    ("fish and chips and a lemon", ["fish and chips", "a lemon"], ["fish and chips", "a lemon"]),
    ("fish and chips and a lemon", ["fish", "chips", "lemon"], None),
    ("peanut butter and jelly", ["Peanut Butter", "Jelly"], None),
    ("milk eggs and bread", ["milk", "bread"], None),
    ("milk eggs and bread", ["milk", "eggs", "bread", "butter"], None),
    ("milk and eggs", ["milk and eggs"], None),
])
def test_checked_split(phrase, suggestion, items):
    assert checked_split(phrase, suggestion) == items


def test_notebook_uses_the_model_only_without_commas(notebook):
    asked = []

    def suggest(phrase):
        asked.append(phrase)
        return ["milk", "eggs", "bread"]

    assert notebook.reply("Add milk eggs and bread to my shopping list", split_items=suggest) == (
        "Added milk, eggs, bread to your shopping list.")
    notebook.reply("Add tea, jam and rice to my shopping list", split_items=suggest)
    assert asked == ["milk eggs and bread"]
    assert notebook.read_list("shopping")[1] == ["milk", "eggs", "bread", "tea", "jam", "rice"]


def test_notebook_keeps_one_item_without_the_model(notebook):
    notebook.reply("Add milk eggs and bread to my shopping list")
    notebook.reply("Add tea and jam to my shopping list", split_items=lambda phrase: None)
    assert notebook.read_list("shopping")[1] == ["milk eggs and bread", "tea and jam"]
