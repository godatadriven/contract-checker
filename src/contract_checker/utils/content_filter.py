"""Select contracts by the values they contain (``include_custom`` / ``exclude_custom``).

Path filters (``include_paths`` / ``exclude_paths``) decide on a file's location before
it is read. Content filters decide on what is inside it, so they run on loaded contracts:

.. code-block:: yaml

    data_contracts_path:
      path: ./contracts/
      include_custom:
        - field: info.status
          value: [active, proposed]
      exclude_custom:
        - field: tags
          value: legacy
"""

from dataclasses import dataclass
from typing import Any, Iterable, Union

_Scalar = Union[str, int, float, bool]

CONTENT_FILTER_KEYS = ("include_custom", "exclude_custom")


@dataclass(frozen=True)
class ContentFilter:
    """One ``field`` / ``value`` condition.

    ``field`` is a dot-separated path in the same syntax as a check's ``attribute``,
    ``*`` included. ``values`` holds the accepted value(s): the condition matches when
    the contract holds any of them at ``field``.
    """

    field: str
    values: tuple[_Scalar, ...]

    def matches(self, contract_content: dict) -> bool:
        """Whether any value found at ``field`` equals one of ``values``.

        A list found at ``field`` matches when one of its items does, so
        ``{field: tags, value: legacy}`` matches ``tags: [legacy, finance]``.
        """
        found_values = _collect(contract_content, self.field.split("."))
        return any(_same_value(found, wanted) for found in found_values for wanted in self.values)


def _same_value(a: Any, b: Any) -> bool:  # noqa: ANN401
    """``a == b``, except that a bool never equals a number (``True == 1`` in Python)."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    return bool(a == b)


def _collect(data: Any, parts: list[str]) -> Iterable[Any]:  # noqa: ANN401
    """Yield every value at the path ``parts``, flattening lists found at the end of it.

    A ``*`` segment expands over a mapping's values or a list's items. Any other segment
    looks up a mapping key, and is applied to each item when it meets a list (so
    ``servers.type`` reaches the ``type`` of every server), as in the checks.
    """
    if not parts:
        if isinstance(data, list):
            yield from data
        else:
            yield data
        return

    head, rest = parts[0], parts[1:]
    if isinstance(data, list):
        # '*' consumes the segment; any other segment is passed on to each item.
        for item in data:
            yield from _collect(item, rest if head == "*" else parts)
    elif isinstance(data, dict):
        if head == "*":
            for value in data.values():
                yield from _collect(value, rest)
        elif head in data:
            yield from _collect(data[head], rest)


def parse_content_filters(raw: Any, key: str) -> list[ContentFilter]:  # noqa: ANN401
    """Turn the config value of ``include_custom`` or ``exclude_custom`` into filters.

    Args:
        raw: The value under ``key`` in ``data_contracts_path`` (None when absent).
        key: ``include_custom`` or ``exclude_custom``, used in error messages.

    Raises:
        ValueError: If the value is not a list of ``field`` / ``value`` mappings.
    """
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"'{key}' must be a list of 'field' / 'value' entries.")

    filters = []
    for index, entry in enumerate(raw, 1):
        where = f"'{key}' entry {index}"
        if not isinstance(entry, dict) or set(entry) != {"field", "value"}:
            raise ValueError(f"{where} must be a mapping with exactly the keys 'field' and 'value', got {entry!r}.")
        field = entry["field"]
        if not isinstance(field, str) or not field:
            raise ValueError(f"{where}: 'field' must be a non-empty string, got {field!r}.")
        value = entry["value"]
        values = tuple(value) if isinstance(value, list) else (value,)
        if not values or not all(isinstance(v, (str, int, float, bool)) for v in values):
            raise ValueError(
                f"{where} ('{field}'): 'value' must be a string, number or boolean, or a non-empty list of them, "
                f"got {value!r}."
            )
        filters.append(ContentFilter(field=field, values=values))
    return filters


def is_selected(contract_content: dict, include: list[ContentFilter], exclude: list[ContentFilter]) -> bool:
    """Whether a contract passes the content filters.

    With ``include`` filters, a contract must match at least one of them. A contract
    that matches any ``exclude`` filter is dropped, even if it was included.
    """
    if include and not any(f.matches(contract_content) for f in include):
        return False
    return not any(f.matches(contract_content) for f in exclude)
