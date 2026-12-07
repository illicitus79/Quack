import uuid

from quack_windows import SingleInstance


def test_second_launch_asks_the_first_to_show():
    name = f"Local\\QuackTest-{uuid.uuid4()}"
    first, second = SingleInstance(name), SingleInstance(name)
    try:
        assert first.first and not second.first
        assert not first.show_requested()
        second.ask_to_show()
        assert first.show_requested()
        assert not first.show_requested()
    finally:
        second.close()
        first.close()
    again = SingleInstance(name)
    assert again.first
    again.close()
