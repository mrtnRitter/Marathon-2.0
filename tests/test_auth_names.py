"""Name normalization and user-list ordering tests."""

import pytest

from marathon.server.auth.names import name_error, normalize_name, user_sort_key


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Volker Schulze", "Volker Schulze"),
        ("  volker   schulze ", "volker schulze"),
        ("Hans-Peter Müller", "Hans-Peter Müller"),
        ("O'Neill Smith", "O'Neill Smith"),
        ("Jose\u0301 Garcia", "José Garcia"),
        (f"{'A' * 49} {'B' * 50}", f"{'A' * 49} {'B' * 50}"),
    ],
)
def test_normalize_name_accepts_and_normalizes_names(value, expected):
    assert normalize_name(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "Volker",
        "Volker von Schulze",
        "Volker Schulze2",
        "Volker -Schulze",
        "Volker Schulze-",
        f"{'A' * 50} {'B' * 50}",
        None,
    ],
)
def test_normalize_name_rejects_invalid_values(value):
    with pytest.raises(ValueError, match=f"^{name_error}$"):
        normalize_name(value)


def test_user_sort_key_uses_name_then_email_and_puts_empty_names_last():
    users = [
        ("Paul", "p@example.test"),
        ("", "blank@example.test"),
        ("Özil", "o@example.test"),
        ("Otto", "z@example.test"),
        ("Otto", "a@example.test"),
    ]

    assert sorted(users, key=lambda user: user_sort_key(*user)) == [
        ("Otto", "a@example.test"),
        ("Otto", "z@example.test"),
        ("Özil", "o@example.test"),
        ("Paul", "p@example.test"),
        ("", "blank@example.test"),
    ]
