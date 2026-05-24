from aimux.tui.app import _is_duplicate_inline_state_change


def test_duplicate_inline_state_change_within_window_is_ignored() -> None:
    assert _is_duplicate_inline_state_change("/mode auto", "/mode auto", 10.0, 10.5)


def test_duplicate_inline_state_change_after_window_is_allowed() -> None:
    assert not _is_duplicate_inline_state_change("/mode auto", "/mode auto", 10.0, 11.0)


def test_regular_tasks_are_not_deduplicated() -> None:
    assert not _is_duplicate_inline_state_change("implement tests", "implement tests", 10.0, 10.1)
