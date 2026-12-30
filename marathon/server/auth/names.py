"""Name normalization and user-list sorting rules."""

# IMPORTS
import unicodedata

# CONFIG
app_name = "marathon-auth-names"
app_version = "2.0.0"
name_error = "Name: Vor- und Nachname, z. B. Alex Beispiel"


# FUNC
def normalize_name(value: object) -> str:
    """Normalize a two-part Unicode name or raise the shared validation error."""
    if not isinstance(value, str):
        raise ValueError(name_error)

    normalized = " ".join(unicodedata.normalize("NFC", value).split())
    parts = normalized.split(" ")
    if len(normalized) > 100 or len(parts) != 2:
        raise ValueError(name_error)

    for part in parts:
        if not part or not part[0].isalpha() or not part[-1].isalpha():
            raise ValueError(name_error)
        for index, character in enumerate(part):
            if character.isalpha():
                continue
            if (
                character not in "-'"
                or index == 0
                or index == len(part) - 1
                or not part[index - 1].isalpha()
                or not part[index + 1].isalpha()
            ):
                raise ValueError(name_error)

    return normalized


def user_sort_key(display_name: str, email: str) -> tuple[int, str, str]:
    """Sort named users by accent-folded name, then email; unnamed users last."""
    has_name = bool(display_name.strip())
    folded_name = "".join(
        character
        for character in unicodedata.normalize("NFKD", display_name)
        if not unicodedata.category(character).startswith("M")
    ).casefold()
    return (0 if has_name else 1, folded_name, email.casefold())
