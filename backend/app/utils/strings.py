"""String utility functions."""

import re
import unicodedata


def slugify(value: str, separator: str = "-") -> str:
    """Convert a string to a URL-safe slug.

    Normalises Unicode, lowercases, strips non-alphanumeric characters,
    and collapses whitespace/hyphens into the chosen separator.

    Args:
        value:     Input string, e.g. ``"Hello World!"``.
        separator: Character used to join words. Defaults to ``"-"``.

    Returns:
        A slug string, e.g. ``"hello-world"``.

    Examples::

        slugify("Hello World!")        # "hello-world"
        slugify("Café au lait")        # "cafe-au-lait"
        slugify("AI Employee #1", "_") # "ai-employee-1"
    """
    value = unicodedata.normalize("NFKD", value)
    value = value.encode("ascii", "ignore").decode("ascii")
    value = value.lower()
    value = re.sub(r"[^\w\s-]", "", value)
    value = re.sub(r"[\s_-]+", separator, value)
    return value.strip(separator)


def truncate(value: str, max_length: int, suffix: str = "…") -> str:
    """Truncate a string to at most ``max_length`` characters.

    If the string is already shorter than ``max_length``, it is returned
    unchanged.  Otherwise, it is cut and ``suffix`` is appended so the
    total length does not exceed ``max_length``.

    Args:
        value:      The string to truncate.
        max_length: Maximum allowed character count (inclusive of suffix).
        suffix:     String appended when truncation occurs. Defaults to ``"…"``.

    Returns:
        Possibly truncated string.
    """
    if len(value) <= max_length:
        return value
    cut = max_length - len(suffix)
    return value[:cut] + suffix
