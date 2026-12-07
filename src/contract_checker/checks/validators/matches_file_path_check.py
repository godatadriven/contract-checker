"""matches_file_path validation check."""

import re
from pathlib import PurePath
from typing import Any, ClassVar, List

from ..base import Check
from ..models import ValidationResult

_KEYS = {"file_pattern", "value_pattern", "path_separator"}


class MatchesFilePathCheck(Check):
    """Check that an attribute value agrees with the contract's file path.

    Both patterns use named groups. ``file_pattern`` is searched in the
    contract's path (with ``/`` separators, as given on the command line or in
    ``data_contracts_path``); ``value_pattern`` is matched from the start of
    the value, like ``pattern``. Each group must capture the same text on both
    sides. Before comparing, a ``/`` in a group captured from the path is
    replaced by ``path_separator`` (default ``/``), so folders can be compared
    with an identifier such as a URN.

    The check fails when the path does not match ``file_pattern``, when the
    value does not match ``value_pattern``, or when a group differs.

    Example configuration:

    ```yaml
    data_contract_checks:
      # orders_v2.yaml must hold a 2.x.y contract
      - attribute: info.version
        checks:
          - matches_file_path:
              file_pattern: _v(?P<major>\\d+)\\.ya?ml$
              value_pattern: ^(?P<major>\\d+)\\.

      # domain/sales/orders_v1.yaml must have id urn:acme:domain:sales:orders
      - attribute: id
        checks:
          - matches_file_path:
              file_pattern: (?P<name>(domain|system)/.+)_v\\d+\\.ya?ml$
              value_pattern: ^urn:acme:(?P<name>.+)$
              path_separator: ":"
    ```
    """

    #: The validator passes this check the contract's file path.
    uses_contract_path: ClassVar[bool] = True

    @property
    def check_type(self) -> str:
        return "matches_file_path"

    def validate_config(self, check_value: Any) -> None:  # noqa: ANN401
        """Accept a mapping with two compiling patterns that share their named groups.

        :raises ValueError: If the mapping, a pattern or the groups are malformed.
        """
        name = self.check_type
        if not isinstance(check_value, dict) or not {"file_pattern", "value_pattern"} <= set(check_value):
            raise ValueError(f"'{name}' expects a mapping with 'file_pattern' and 'value_pattern'")
        unknown = set(check_value) - _KEYS
        if unknown:
            raise ValueError(f"'{name}' got unknown key(s) {sorted(unknown)}; allowed: {sorted(_KEYS)}")

        groups = {}
        for key in ("file_pattern", "value_pattern"):
            pattern = check_value[key]
            if not isinstance(pattern, str):
                raise ValueError(f"'{name}' {key} must be a regular expression string, got {type(pattern).__name__}")
            try:
                groups[key] = set(re.compile(pattern).groupindex)
            except re.error as e:
                raise ValueError(f"'{name}' {key} is not a valid regular expression ({pattern!r}): {e}") from e

        if not groups["file_pattern"]:
            raise ValueError(f"'{name}' patterns need at least one named group, such as (?P<major>\\d+)")
        if groups["file_pattern"] != groups["value_pattern"]:
            raise ValueError(
                f"'{name}' file_pattern and value_pattern must have the same named groups, "
                f"got {sorted(groups['file_pattern'])} and {sorted(groups['value_pattern'])}"
            )

        separator = check_value.get("path_separator", "/")
        if not isinstance(separator, str):
            raise ValueError(f"'{name}' path_separator must be a string, got {type(separator).__name__}")

    def execute(
        self,
        attribute_path: str,
        values: List[Any],
        check_value: Any,  # noqa: ANN401
        contract_path: str = "",
    ) -> List[ValidationResult]:
        """Compare each value with the contract's file path.

        :param attribute_path: The dot-notation path to the attribute being checked.
        :param values: Values found at the attribute path; a list value is
            checked item by item, like ``pattern``.
        :param check_value: The ``file_pattern`` / ``value_pattern`` /
            ``path_separator`` mapping.
        :param contract_path: The contract's file path, passed by the validator.
        :return: One result per value. An absent attribute produces no results.
        """
        file_path = PurePath(contract_path).as_posix()
        separator = check_value.get("path_separator", "/")

        results: List[ValidationResult] = []
        items: List[Any] = []
        for value in values:
            if isinstance(value, list):
                null_count = sum(1 for item in value if item is None)
                if null_count:
                    results.append(self.null_elements_result(attribute_path, null_count))
                items.extend(item for item in value if item is not None)
            else:
                items.append(value)

        file_match = re.search(check_value["file_pattern"], file_path)
        for item in items:
            value_str = str(item)
            value_match = re.match(check_value["value_pattern"], value_str)
            if file_match is None:
                passed = False
                message = f"File path '{file_path}' does not match file_pattern '{check_value['file_pattern']}'"
            elif value_match is None:
                passed = False
                message = (
                    f"Attribute '{attribute_path}' value '{value_str}' does not match "
                    f"value_pattern '{check_value['value_pattern']}'"
                )
            else:
                mismatches = []
                for group in sorted(re.compile(check_value["file_pattern"]).groupindex):
                    from_path = (file_match.group(group) or "").replace("/", separator)
                    from_value = value_match.group(group) or ""
                    if from_path != from_value:
                        mismatches.append(f"{group} '{from_value}' (value) != '{from_path}' (file path)")
                passed = not mismatches
                if passed:
                    message = f"Attribute '{attribute_path}' value '{value_str}' matches file path '{file_path}'"
                else:
                    message = (
                        f"Attribute '{attribute_path}' value '{value_str}' does not match file path "
                        f"'{file_path}': {'; '.join(mismatches)}"
                    )
            results.append(ValidationResult("", attribute_path, self.check_type, passed, message))
        return results
